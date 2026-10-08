import hashlib
import io
import json
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import timedelta
from importlib import import_module
from threading import Event
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import close_old_connections, connection, transaction
from django.db.models.query import QuerySet
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.operator_roles import OPERATIONS_MANAGER, OPERATIONS_VIEWER, sync_operator_roles
from config.admin_test_utils import force_admin_login
from matching.advertisers import advertiser_data
from matching.models import (
    AdvertisingCandidate,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    CompanyDirectoryLogo,
    OperationLog,
)

from .admin import ReviewForm
from .bundles import import_bundle, read_bundle
from .models import BrandSuggestion, EvidenceContext, VideoSnapshot
from .services import review_brand

VIDEO_ID = "ABCDEFGHIJK"
URL = "https://www.youtube.com/watch?v=" + VIDEO_ID
FIRST = str(uuid.uuid5(uuid.NAMESPACE_URL, VIDEO_ID + ":brand-a"))
SECOND = str(uuid.uuid5(uuid.NAMESPACE_URL, VIDEO_ID + ":brand-b"))


def legacy_research_job(actor):
    """자동 경로 전환 전에 발급된 업종 키워드 수동 작업. 이미 발급된 작업은 수집기가 끝까지 처리한다."""
    from .models import CollectionJob
    from .ppl_policy import POLICY_VERSION

    return CollectionJob.objects.create(
        requested_by=actor,
        kind="research",
        options={"days": 30, "terms": ["식품"], "policy_version": POLICY_VERSION},
    )


def bundle_bytes(
    description="유료광고 포함", brands=2, fetched=None, available=True, logo=False, strict=False
):
    fetched = fetched or timezone.now()
    if strict and description == "유료광고 포함":
        description = "\n".join(
            brand + "의 유료광고 포함" for brand in ["브랜드A", "브랜드B"][:brands]
        )
    candidate = {
        "video_id": VIDEO_ID,
        "url": URL,
        "title": "게임 리뷰" if available else "",
        "description": description if available else "",
        "channel_id": "UC-test",
        "channel_name": "크리에이터",
        "paid_promotion": True if available else None,
        "available": available,
        "fetched_at": fetched.isoformat(),
        "published_on": "2026-09-01",
    }
    rows = [
        {
            "id": key,
            "video_id": VIDEO_ID,
            "brand": brand,
            "kind": "PAID",
            "status": "NEW",
            "company": {"website": "https://brand.example"},
            "sources": [
                {
                    "url": "https://brand.example/about",
                    "checked_at": fetched.isoformat(),
                    "field": "legal_name",
                    "value": "법인 B",
                }
            ],
            "evidence": {
                "url": URL,
                "excerpt": description,
                "offset": 0,
                "checked_at": fetched.isoformat(),
            },
        }
        for key, brand in [(FIRST, "브랜드A"), (SECOND, "브랜드B")][:brands]
    ]
    if strict:
        from .ppl_policy import POLICY_VERSION, classify

        for row in rows:
            proof = next(
                (p for p in classify(candidate)["disclosures"] if p["brand"] == row["brand"]), None
            )
            row["evidence"].update(policy_version=POLICY_VERSION, source_field="description")
            if proof:
                row["evidence"].update(
                    {key: proof[key] for key in ("excerpt", "offset", "source_field")}
                )
    content = {"candidates.jsonl": (json.dumps(candidate) + "\n").encode()}
    if logo:
        picture = io.BytesIO()
        Image.new("RGB", (30, 30), "blue").save(picture, "WEBP")
        name = f"logos/{FIRST}.webp"
        content[name] = picture.getvalue()
        rows[0]["logo"] = {
            "file": name,
            "url": "https://brand.example/logo.webp",
            "source_url": "https://brand.example/",
            "usage_confirmed": False,
        }
    content["suggestions.jsonl"] = "".join(json.dumps(row) + "\n" for row in rows).encode()
    manifest = {
        "version": 1,
        "run_id": str(uuid.uuid4()),
        "complete": True,
        "expires_at": (fetched + timedelta(days=30)).isoformat(),
        "files": {name: hashlib.sha256(body).hexdigest() for name, body in content.items()},
    }
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name, body in content.items():
            archive.writestr(name, body)
    return result.getvalue()


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class ResearchTests(TestCase):
    def setUp(self):

        sync_operator_roles()
        self.operator = get_user_model().objects.create_user(
            username="research-operator", is_staff=True
        )
        self.operator.groups.add(Group.objects.get(name=OPERATIONS_MANAGER))
        self.viewer = get_user_model().objects.create_user(
            username="research-viewer", is_staff=True
        )
        self.viewer.groups.add(Group.objects.get(name=OPERATIONS_VIEWER))
        self.entry = CompanyDirectoryEntry.objects.create(
            name="주식회사 B", website="https://brand.example"
        )

    def load(self, **kwargs):
        return import_bundle(self.operator, read_bundle(bundle_bytes(**kwargs)))

    def confirm(self, key=FIRST, **kwargs):
        return review_brand(
            self.operator,
            key,
            {
                "status": "CONFIRMED",
                "kind": "PAID",
                "company_verified_source": "https://brand.example/about",
                "company_verified_excerpt": "공식 회사 정보에서 운영 기업을 확인",
                "company": self.entry,
                "brand": "운영자 확인 브랜드",
                "evidence_excerpt": "영상 09:36 GGPAY 배너를 정상 재생으로 확인",
                "timestamp_seconds": 576,
                **kwargs,
            },
        )

    def test_multiple_brands_review_and_no_automatic_publication(self):
        self.load()
        self.assertEqual(AdvertisingCandidate.objects.count(), 1)
        self.assertEqual(BrandSuggestion.objects.count(), 2)
        self.confirm()
        candidate = AdvertisingCandidate.objects.get()
        self.assertEqual(candidate.status, "NEW")
        review_brand(self.operator, SECOND, {"status": "IGNORED", "review_note": "자체 구매 제품"})
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, "REVIEWED")
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, "DRAFT")
        self.assertTrue(
            OperationLog.objects.filter(action="브랜드 조사 검수", actor=self.operator).exists()
        )
        result = advertiser_data(self.entry)["evidence"][0]
        self.assertEqual(result["url"], URL + "&t=576s")
        self.assertEqual(
            set(result),
            {
                "source",
                "source_label",
                "url",
                "title",
                "channel_name",
                "published_on",
                "checked_on",
            },
        )
        self.assertNotIn("GGPAY 배너", str(result))

    def test_reimport_preserves_operator_values_and_flags_changed_raw(self):
        self.load(logo=True)
        self.confirm(logo_usage_confirmed=True, legal_name="검수된 법인")
        before = BrandSuggestion.objects.get(pk=FIRST)
        before_logo = bytes(before.logo)
        self.load(description="광고 고지가 변경되었습니다")
        suggestion = BrandSuggestion.objects.get(pk=FIRST)
        self.assertEqual(suggestion.status, "CONFIRMED")
        self.assertEqual(suggestion.brand, "운영자 확인 브랜드")
        self.assertEqual(suggestion.legal_name, "검수된 법인")
        self.assertEqual(suggestion.timestamp_seconds, 576)
        self.assertTrue(suggestion.recheck_required)
        self.assertEqual(bytes(suggestion.logo), before_logo)
        self.assertTrue(suggestion.logo_usage_confirmed)
        self.assertEqual(CompanyDirectoryLogo.objects.count(), 1)
        self.assertEqual(CompanyAdvertisingEvidence.objects.count(), 1)

    def test_older_import_does_not_create_or_replace_suggestions(self):
        fetched = timezone.now()
        self.load(brands=1, fetched=fetched)
        self.load(brands=2, fetched=fetched - timedelta(hours=1))
        self.assertEqual(BrandSuggestion.objects.count(), 1)

    def test_shared_company_evidence_and_reversal(self):
        self.load()
        self.confirm()
        self.confirm(SECOND)
        self.assertEqual(EvidenceContext.objects.count(), 1)
        self.assertEqual(CompanyAdvertisingEvidence.objects.count(), 1)
        review_brand(
            self.operator, FIRST, {"status": "IGNORED", "review_note": "브랜드 A는 광고 아님"}
        )
        self.assertEqual(CompanyAdvertisingEvidence.objects.count(), 1)
        review_brand(
            self.operator, SECOND, {"status": "IGNORED", "review_note": "브랜드 B도 광고 아님"}
        )
        self.assertFalse(CompanyAdvertisingEvidence.objects.exists())

    def test_new_logo_after_confirmation_requires_explicit_adoption(self):
        self.load(brands=1)
        self.confirm()
        self.load(brands=1, logo=True)
        row = BrandSuggestion.objects.get()
        self.assertIsNone(row.logo)
        self.assertTrue(row.incoming_logo)
        self.assertFalse(CompanyDirectoryLogo.objects.exists())
        self.confirm(adopt_logo_candidate=True, logo_usage_confirmed=True)
        self.assertEqual(CompanyDirectoryLogo.objects.count(), 1)

    def test_unchanged_refresh_renews_api_metadata_only(self):
        self.load(brands=1, fetched=timezone.now() - timedelta(days=29))
        self.confirm()
        old_context = EvidenceContext.objects.get()
        self.load(brands=1)
        context = EvidenceContext.objects.get()
        self.assertGreater(context.api_metadata_expires_at, old_context.api_metadata_expires_at)
        self.assertEqual(context.reviewed_at, old_context.reviewed_at)
        self.assertEqual(advertiser_data(self.entry)["evidence"][0]["title"], "게임 리뷰")

    def test_manual_pending_brand_is_preserved(self):
        self.load()
        review_brand(
            self.operator,
            FIRST,
            {
                "brand": "수동 확인",
                "status": "NEEDS_COMPANY",
                "research_website": "https://manual.example",
            },
        )
        self.load()
        row = BrandSuggestion.objects.get(pk=FIRST)
        self.assertEqual(row.brand, "수동 확인")
        self.assertEqual(row.research_website, "https://manual.example")

    def test_draft_company_and_explicit_information_transfer(self):
        self.load(brands=1)
        draft = CompanyDirectoryEntry(name="새 기업", website="https://new.example")
        reviewed = review_brand(
            self.operator,
            FIRST,
            {
                "status": "CONFIRMED",
                "brand": "새 브랜드",
                "company_verified_source": "https://new.example/about",
                "company_verified_excerpt": "공식 사업자 정보를 확인",
                "evidence_excerpt": "직접 확인한 협찬",
                "business_contact": "https://new.example/partnership",
                "company_products": "검수한 제품",
                "apply_company_details": True,
            },
            draft,
        )
        self.assertEqual(reviewed.company.status, "DRAFT")
        self.assertEqual(reviewed.company.products, "검수한 제품")
        self.assertEqual(reviewed.company.contact, "https://new.example/partnership")

    def test_permission_and_invalid_confirmation(self):
        with self.assertRaises(PermissionDenied):
            import_bundle(self.viewer, read_bundle(bundle_bytes()))
        self.load()
        with self.assertRaises(PermissionDenied):
            review_brand(self.viewer, FIRST, {"status": "IGNORED", "review_note": "제외"})
        with self.assertRaises(ValidationError):
            review_brand(self.operator, FIRST, {"status": "CONFIRMED", "company": self.entry})
        with self.assertRaises(ValidationError):
            review_brand(self.operator, FIRST, {"status": "IGNORED", "review_note": ""})
        self.assertFalse(CompanyAdvertisingEvidence.objects.exists())

    def test_expiration_clears_api_only_and_hides_stale_public_metadata(self):
        self.load(brands=1)
        self.confirm(legal_name="독립 확인 법인")
        old = timezone.now() - timedelta(days=31)
        VideoSnapshot.objects.update(expires_at=old)
        AdvertisingCandidate.objects.update(collected_at=old)
        EvidenceContext.objects.update(api_metadata_expires_at=old)
        self.assertEqual(advertiser_data(self.entry)["evidence"][0]["title"], "")
        with patch("requests.get", side_effect=AssertionError("no network")):
            call_command("expire_advertiser_research", stdout=io.StringIO())
        self.assertEqual(VideoSnapshot.objects.get().payload, {})
        row = BrandSuggestion.objects.get()
        self.assertEqual(row.evidence_excerpt, "영상 09:36 GGPAY 배너를 정상 재생으로 확인")
        self.assertEqual(row.legal_name, "독립 확인 법인")
        self.assertNotIn("evidence", row.proposed)
        self.assertTrue(row.proposed["sources"])
        self.assertEqual(CompanyAdvertisingEvidence.objects.get().title, "")

    def test_deleted_video_clears_metadata_and_requires_recheck(self):
        self.load(brands=1)
        self.confirm()
        self.load(available=False, brands=0)
        self.assertTrue(BrandSuggestion.objects.get().recheck_required)
        self.assertFalse(VideoSnapshot.objects.get().available)
        self.assertEqual(AdvertisingCandidate.objects.get().title, "")
        self.assertEqual(CompanyAdvertisingEvidence.objects.get().title, "")

    def test_malicious_zip_hash_svg_and_expired_bundle(self):
        good = bundle_bytes()
        for name, body in [
            ("../escape", b"x"),
            ("logos/test.svg", b"<svg/>"),
            ("candidates.jsonl", b"changed"),
        ]:
            modified = io.BytesIO(good)
            with zipfile.ZipFile(modified, "a") as archive:
                archive.writestr(name, body)
            with self.subTest(name=name), self.assertRaises(ValidationError):
                read_bundle(modified.getvalue())
        with self.assertRaises(ValidationError):
            read_bundle(bundle_bytes(fetched=timezone.now() - timedelta(days=31)))
        data = read_bundle(good)
        data["manifest"]["expires_at"] = (timezone.now() - timedelta(seconds=1)).isoformat()
        with self.assertRaises(ValidationError):
            import_bundle(self.operator, data)

    def test_url_validation_and_form_protection(self):
        self.load(brands=1)
        row = BrandSuggestion.objects.get()
        for url in ["http://localhost/", "http://127.0.0.1/", "https://user:password@example.com/"]:
            form = ReviewForm(
                instance=row,
                data={
                    "brand": "A",
                    "status": "NEEDS_COMPANY",
                    "kind": "UNKNOWN",
                    "candidate": str(row.candidate_id),
                    "research_website": url,
                },
            )
            self.assertFalse(form.is_valid())

    def test_old_mfa_session_reviews_and_registers_company_draft_without_stepup(self):
        self.load(brands=1)
        row = BrandSuggestion.objects.get(pk=FIRST)
        browser = Client()
        force_admin_login(browser, self.operator)
        store = import_module(settings.SESSION_ENGINE).SessionStore(
            browser.cookies[settings.ADMIN_SESSION_COOKIE_NAME].value
        )
        store["admin_auth"]["reauth"] = time.time() - (5 * 60) - 1
        store.save()
        url = reverse("admin:advertiser_discovery") + "?candidate=" + str(row.pk)
        data = {
            "action": "confirm",
            "expected_revision": row.revision,
            "brand": "격리 검수 기업",
            "kind": "PAID",
            "new_name": "격리 검수 기업",
            "new_website": "https://brand.example",
            "company_verified_source": "https://brand.example/about",
            "company_verified_excerpt": "격리 테스트 공식 기업 근거",
            "evidence_excerpt": "격리 테스트 영상 검수 근거",
            "timestamp_seconds": 0,
        }
        preview = browser.get(url)
        self.assertNotContains(preview, "현재 비밀번호")
        self.assertNotContains(preview, "인증 코드")
        response = browser.post(url, data)
        self.assertEqual(response.status_code, 302, response.content)
        row.refresh_from_db()
        self.assertEqual(row.status, "CONFIRMED")
        self.assertEqual(row.company.name, "격리 검수 기업")
        self.assertEqual(row.company.status, "DRAFT")
        self.assertTrue(
            OperationLog.objects.filter(action="브랜드 조사 검수", actor=self.operator).exists()
        )

    def test_admin_preview_confirmation_csrf_and_viewer(self):
        client = Client()
        force_admin_login(client, self.operator)
        url = reverse("admin:advertiser_research_import")
        response = client.post(url, {"file": SimpleUploadedFile("research.zip", bundle_bytes())})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(AdvertisingCandidate.objects.exists())
        token = response.context["preview"]
        response = client.post(url, {"preview": token, "confirm": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(AdvertisingCandidate.objects.count(), 1)
        self.assertEqual(
            client.get(
                reverse("admin:advertiser_research_brandsuggestion_change", args=[FIRST])
            ).status_code,
            200,
        )
        csrf = Client(enforce_csrf_checks=True)
        force_admin_login(csrf, self.operator)
        self.assertEqual(csrf.post(url, {"confirm": "1", "preview": token}).status_code, 403)
        force_admin_login(client, self.viewer)
        self.assertEqual(client.post(url, {"confirm": "1", "preview": token}).status_code, 403)

    def test_enrichment_export_uses_operator_site_without_review_values(self):
        self.load(brands=1)
        row = BrandSuggestion.objects.get()
        row.research_website = "https://manual.example"
        row.evidence_excerpt = "비공개 operator proof"
        row.save()
        from django.contrib import admin
        from django.test import RequestFactory

        request = RequestFactory().post("/")
        request.user = self.operator
        response = admin.site._registry[BrandSuggestion].export_enrichment(
            request, BrandSuggestion.objects.all()
        )
        data = json.loads(response.content)
        self.assertEqual(data["suggestions"][0]["website"], "https://manual.example")
        self.assertNotIn("operator proof", response.content.decode())


class ConcurrentImportTests(TransactionTestCase):
    def test_expiration_waiting_for_import_does_not_erase_refreshed_metadata(self):
        if connection.vendor != "postgresql":
            self.skipTest("행 잠금은 PostgreSQL 통합 검사에서 검증합니다.")
        operator = get_user_model().objects.create_superuser(username="expiration-research")
        import_bundle(operator, read_bundle(bundle_bytes()))
        candidate = AdvertisingCandidate.objects.get(video_id=VIDEO_ID)
        old = timezone.now() - timedelta(days=31)
        AdvertisingCandidate.objects.filter(pk=candidate.pk).update(collected_at=old)
        VideoSnapshot.objects.filter(candidate=candidate).update(expires_at=old)
        waiting = Event()
        lock_rows = QuerySet.select_for_update

        def notify_lock(queryset, *args, **kwargs):
            if queryset.model is AdvertisingCandidate:
                waiting.set()
            return lock_rows(queryset, *args, **kwargs)

        def expire():
            close_old_connections()
            try:
                call_command("expire_advertiser_research", stdout=io.StringIO())
            finally:
                close_old_connections()

        with (
            ThreadPoolExecutor(max_workers=1) as executor,
            patch.object(QuerySet, "select_for_update", notify_lock),
        ):
            with transaction.atomic():
                AdvertisingCandidate.objects.select_for_update().get(pk=candidate.pk)
                waiting.clear()
                future = executor.submit(expire)
                self.assertTrue(waiting.wait(timeout=5))
                with self.assertRaises(FutureTimeout):
                    future.result(timeout=0.2)
                import_bundle(
                    operator, read_bundle(bundle_bytes(description="갱신한 유료광고 근거"))
                )
            future.result(timeout=10)
        candidate.refresh_from_db()
        self.assertEqual(candidate.title, "게임 리뷰")
        self.assertTrue(VideoSnapshot.objects.get(candidate=candidate).available)
        self.assertIn(
            "갱신한 유료광고 근거",
            BrandSuggestion.objects.get(pk=FIRST).proposed["evidence"]["excerpt"],
        )

    def test_same_bundle_concurrent_import_is_idempotent(self):
        if connection.vendor != "postgresql":
            self.skipTest("행 잠금은 PostgreSQL 통합 검사에서 검증합니다.")
        operator = get_user_model().objects.create_superuser(username="concurrent-research")
        data = read_bundle(bundle_bytes())

        def load():
            close_old_connections()
            try:
                actor = get_user_model().objects.get(pk=operator.pk)
                return import_bundle(actor, data)
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(lambda _: load(), range(2)))
        self.assertEqual(AdvertisingCandidate.objects.count(), 1)
        self.assertEqual(BrandSuggestion.objects.count(), 2)
