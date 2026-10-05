"""수집 ZIP을 메모리에서 검증한다. 추정 후보는 기업이나 공개 상태가 아니다."""

import hashlib
import io
import ipaddress
import json
import re
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone

from compliance.advertiser_policy import advertiser_write, require_advertiser_derivation
from matching.directory_services import require_directory_manager
from matching.directory_validation import checked_url
from matching.logos import normalize_logo
from matching.models import AdvertisingCandidate, OperationLog

from .models import BrandSuggestion, EvidenceContext, VideoSnapshot
from .ppl_policy import POLICY_VERSION, classify


def invalid():
    return ValidationError("조사 묶음의 형식·기한·해시·파일 크기를 확인해 주세요.")


def parsed_time(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timezone.is_naive(result) or result > timezone.now() + timedelta(minutes=5):
        raise invalid()
    return result


def research_url(value):
    value = checked_url(value)
    parsed = urlsplit(value)
    host = (parsed.hostname or "").lower().rstrip(".")
    if (
        not host
        or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal"))
        or parsed.port not in {None, 80, 443}
    ):
        raise invalid()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address and not address.is_global:
        raise invalid()
    return value


def read_bundle(content):
    if len(content) > 10 * 1024 * 1024:
        raise invalid()
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if (
                len(names) != len(set(names))
                or len(names) > 5003
                or sum(info.file_size for info in infos) > 20 * 1024 * 1024
            ):
                raise invalid()
            for info in infos:
                path = PurePosixPath(info.filename)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in info.filename
                    or (info.external_attr >> 16) & 0o170000 == 0o120000
                ):
                    raise invalid()
                if info.filename not in {
                    "manifest.json",
                    "candidates.jsonl",
                    "suggestions.jsonl",
                } and not re.fullmatch(r"logos/[0-9a-f-]{36}\.webp", info.filename):
                    raise invalid()
                if info.file_size > 8 * 1024 * 1024:
                    raise invalid()
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("version") != 1 or not isinstance(manifest.get("complete"), bool):
                raise invalid()
            uuid.UUID(manifest["run_id"])
            expires = datetime.fromisoformat(manifest["expires_at"])
            if (
                timezone.is_naive(expires)
                or expires <= timezone.now()
                or expires > timezone.now() + timedelta(days=30, minutes=5)
            ):
                raise invalid()
            if set(manifest["files"]) != set(names) - {"manifest.json"} or not {
                "candidates.jsonl",
                "suggestions.jsonl",
            } <= set(manifest["files"]):
                raise invalid()
            raw = {name: archive.read(name) for name in manifest["files"]}
            if any(
                hashlib.sha256(body).hexdigest() != manifest["files"][name]
                for name, body in raw.items()
            ):
                raise invalid()
        candidates = [
            json.loads(line)
            for line in raw["candidates.jsonl"].decode().splitlines()
            if line.strip()
        ]
        suggestions = [
            json.loads(line)
            for line in raw["suggestions.jsonl"].decode().splitlines()
            if line.strip()
        ]
        if len(candidates) > 5000 or len(suggestions) > 10000:
            raise invalid()
        ids = set()
        for row in candidates:
            key = row["video_id"]
            if key in ids or not re.fullmatch(r"[A-Za-z0-9_-]{11}", key):
                raise invalid()
            ids.add(key)
            if row.get("url") != "https://www.youtube.com/watch?v=" + key:
                raise invalid()
            fetched = parsed_time(row["fetched_at"])
            if fetched <= timezone.now() - timedelta(days=30) or expires > fetched + timedelta(
                days=30
            ):
                raise invalid()
            if row.get("paid_promotion") is not None and not isinstance(
                row["paid_promotion"], bool
            ):
                raise invalid()
            if not isinstance(row.get("available"), bool):
                raise invalid()
            for field, size in [
                ("title", 300),
                ("channel_name", 200),
                ("channel_id", 64),
                ("description", 10000),
            ]:
                if not isinstance(row.get(field, ""), str) or len(row.get(field, "")) > size:
                    raise invalid()
            if row.get("published_on"):
                from datetime import date

                date.fromisoformat(row["published_on"])
        suggestion_ids = set()
        for row in suggestions:
            uuid.UUID(row["id"])
            if row["id"] in suggestion_ids or row["video_id"] not in ids:
                raise invalid()
            suggestion_ids.add(row["id"])
            if (
                row.get("status") not in {"NEW", "NEEDS_VIDEO", "NEEDS_COMPANY"}
                or row.get("kind") not in BrandSuggestion.Kind.values
            ):
                raise invalid()
            if not isinstance(row.get("brand"), str) or len(row["brand"]) > 120:
                raise invalid()
            if not isinstance(row.get("company"), dict) or not isinstance(row.get("sources"), list):
                raise invalid()
            evidence = row.get("evidence", {})
            if evidence.get("url") != "https://www.youtube.com/watch?v=" + row["video_id"]:
                raise invalid()
            if (
                not isinstance(evidence.get("excerpt", ""), str)
                or len(evidence.get("excerpt", "")) > 10000
            ):
                raise invalid()
            for proof in row["sources"]:
                research_url(proof["url"])
                parsed_time(proof["checked_at"])
            if row["company"].get("website"):
                research_url(row["company"]["website"])
            for url in row.get("website_candidates", []):
                research_url(url)
            logo = row.get("logo", {})
            for key in ["url", "source_url"]:
                if logo.get(key):
                    research_url(logo[key])
            if logo.get("file") and logo["file"] not in raw:
                raise invalid()
        logos = {}
        for name, body in raw.items():
            if name.startswith("logos/"):
                from PIL import Image

                with Image.open(io.BytesIO(body)) as image:
                    declared = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}.get(
                        image.format, "application/octet-stream"
                    )
                logos[name] = normalize_logo(SimpleUploadedFile(name, body, content_type=declared))
        return {
            "manifest": manifest,
            "candidates": candidates,
            "suggestions": suggestions,
            "logos": logos,
        }
    except ValidationError:
        raise
    except (
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        UnicodeError,
        zipfile.BadZipFile,
        RuntimeError,
        RecursionError,
        OSError,
    ):
        raise invalid() from None


@transaction.atomic
@advertiser_write()
def import_bundle(actor, data, *, automatic=False, collection_job=None):
    require_directory_manager(actor)
    if (
        not actor.has_perm("matching.add_advertisingcandidate")
        or not actor.has_perm("advertiser_research.add_brandsuggestion")
        or not actor.has_perm("advertiser_research.change_brandsuggestion")
    ):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied
    require_advertiser_derivation()
    if datetime.fromisoformat(data["manifest"]["expires_at"]) <= timezone.now():
        raise invalid()
    if automatic:
        if not collection_job:
            raise invalid()
        if collection_job.kind == "research":
            if collection_job.options.get("policy_version") != POLICY_VERSION:
                raise invalid()
            for row in data["candidates"]:
                decision = classify(row)
                proofs = decision["disclosures"]
                related = [
                    item for item in data["suggestions"] if item["video_id"] == row["video_id"]
                ]
                if not decision["allowed"]:
                    if row.get("refresh_only") is not True or related:
                        raise invalid()
                    continue
                if not related:
                    raise invalid()
                for item in related:
                    evidence = item.get("evidence", {})
                    if (
                        item["kind"] != "PAID"
                        or evidence.get("policy_version") != POLICY_VERSION
                        or not any(
                            item["brand"] == proof["brand"]
                            and all(
                                evidence.get(key) == proof[key]
                                for key in ("excerpt", "offset", "source_field")
                            )
                            for proof in proofs
                        )
                    ):
                        raise invalid()
        else:
            selected = BrandSuggestion.objects.get(pk=collection_job.options["suggestion_id"])
            if any(
                row["video_id"] != selected.candidate.video_id for row in data["candidates"]
            ) or any(row["id"] != str(selected.pk) for row in data["suggestions"]):
                raise invalid()
    counts = {"created": 0, "updated": 0, "preserved": 0}
    candidates = {}
    skipped = set()
    fetched_by_id = {row["video_id"]: parsed_time(row["fetched_at"]) for row in data["candidates"]}
    for row in sorted(data["candidates"], key=lambda row: row["video_id"]):
        if automatic and collection_job.kind == "research" and not classify(row)["allowed"]:
            from .cleanup import candidate_protected

            existing = (
                AdvertisingCandidate.objects.select_for_update()
                .filter(video_id=row["video_id"])
                .first()
            )
            if existing:
                snapshot = getattr(existing, "research_snapshot", None)
                if snapshot and snapshot.fetched_at > parsed_time(row["fetched_at"]):
                    skipped.add(row["video_id"])
                    counts["preserved"] += 1
                    continue
            if not existing or not candidate_protected(existing):
                if (
                    existing
                    and getattr(existing, "research_snapshot", None)
                    and existing.research_snapshot.automatic_created
                ):
                    existing.delete()
                skipped.add(row["video_id"])
                counts["preserved"] += 1
                continue
        candidate, created = AdvertisingCandidate.objects.get_or_create(
            video_id=row["video_id"], defaults={"url": row["url"], "imported_by": actor}
        )
        candidate = AdvertisingCandidate.objects.select_for_update().get(pk=candidate.pk)
        candidates[row["video_id"]] = candidate
        prior = VideoSnapshot.objects.filter(candidate=candidate).first()
        fetched = parsed_time(row["fetched_at"])
        if prior and prior.fetched_at > fetched:
            counts["preserved"] += 1
            skipped.add(row["video_id"])
            continue
        changed = bool(
            prior
            and any(
                prior.payload.get(key) != row.get(key)
                for key in ["title", "description", "paid_promotion", "available"]
            )
        )
        expires = min(
            datetime.fromisoformat(data["manifest"]["expires_at"]), fetched + timedelta(days=30)
        )
        VideoSnapshot.objects.update_or_create(
            candidate=candidate,
            defaults={
                "channel_id": row.get("channel_id", ""),
                "paid_promotion": row.get("paid_promotion"),
                "fetched_at": fetched,
                "expires_at": expires,
                "available": row["available"],
                "payload": row,
                "changed": changed or bool(prior and prior.changed),
                "automatic_created": (created and automatic)
                or bool(automatic and prior and prior.automatic_created),
                "collection_job": collection_job if automatic else None,
            },
        )
        for field in ("title", "channel_name", "published_on"):
            actual = getattr(candidate, field)
            actual = actual.isoformat() if field == "published_on" and actual else actual or ""
            prior_value = (prior.payload.get(field) or "") if prior else ""
            if automatic and not created and actual != prior_value:
                continue
            setattr(candidate, field, row.get(field) or (None if field == "published_on" else ""))
        candidate.collected_at = fetched
        candidate.full_clean()
        candidate.save()
        if changed or not row["available"]:
            from django.db.models import F

            candidate.brand_suggestions.update(revision=F("revision") + 1)
            candidate.brand_suggestions.exclude(status="IGNORED").filter(
                reviewed_at__isnull=False
            ).update(recheck_required=True)
            candidate.evidence.update(title="", channel_name="", published_on=None)
            if not row["available"]:
                candidate.title, candidate.channel_name, candidate.published_on = "", "", None
                candidate.save(update_fields=["title", "channel_name", "published_on"])
        else:
            confirmed = candidate.brand_suggestions.filter(
                status="CONFIRMED", recheck_required=False
            ).values("company_id")
            evidence = candidate.evidence.filter(entry_id__in=confirmed)
            evidence.update(
                title=candidate.title,
                channel_name=candidate.channel_name,
                published_on=candidate.published_on,
            )
            EvidenceContext.objects.filter(evidence__in=evidence).update(
                api_metadata_expires_at=expires
            )
        counts["created" if created else "updated"] += 1
    for row in data["suggestions"]:
        if row["video_id"] in skipped:
            continue
        candidate = candidates[row["video_id"]]
        fetched = candidate.research_snapshot.fetched_at
        existing = BrandSuggestion.objects.filter(pk=row["id"]).first()
        if not existing:
            existing = (
                BrandSuggestion.objects.filter(candidate=candidate, brand__iexact=row["brand"])
                .order_by("pk")
                .first()
            )
        if existing and existing.candidate_id != candidate.pk:
            raise invalid()
        if existing and existing.fetched_at > fetched_by_id[row["video_id"]]:
            continue
        logo_name = row.get("logo", {}).get("file")
        values = {
            "candidate": candidate,
            "proposed": row,
            "fetched_at": fetched,
            "incoming_logo": data["logos"].get(logo_name),
            "incoming_logo_source": row.get("logo", {}),
        }
        if not existing or not existing.reviewed_at:
            values.update(logo=data["logos"].get(logo_name), logo_source=row.get("logo", {}))
            values.update(brand=row["brand"], status=row["status"], kind=row["kind"])
        suggestion, created = BrandSuggestion.objects.update_or_create(
            pk=existing.pk if existing else row["id"], defaults=values
        )
        if created:
            candidate.status = "NEW"
            candidate.save(update_fields=["status"])
    OperationLog.objects.create(
        actor=actor,
        action=("광고주 수집 결과 자동 등록" if automatic else "광고주 조사 묶음 가져오기")
        + f": {counts['created']}건",
    )
    return counts
