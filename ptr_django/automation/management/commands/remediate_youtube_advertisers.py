"""기존 YOUTUBE 광고주 근거의 공개 품질 정리.

기본 실행은 계획만 계산하고 아무것도 저장하지 않는다. --apply와 --actor-email이 함께 있을 때만 저장한다.
계획은 읽기 쿼리 네 개와 메모리 계산으로 만들고, 적용은 같은 계획을 저장 경로(save·숨김 전환)로 수행한다.
"""

from collections import Counter, defaultdict

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from automation.automatic_services import lock_youtube_names, youtube_brand_key
from automation.models import AutomaticBrand, AutomaticEvidence
from automation.youtube_advertiser_contract import (
    invalid_brand_name,
    names_overlap,
    same_channel_name,
)
from matching.directory_services import require_directory_manager, transition_entries
from matching.models import CompanyAdvertisingEvidence, CompanyDirectoryEntry

MERGE_REASON = "동일 광고주명 YOUTUBE 기업 통합"
ZOMBIE_REASON = "활성 근거 없는 YOUTUBE 기업 비공개"


class Command(BaseCommand):
    help = (
        "기존 YOUTUBE 광고주의 자체 채널·무효 이름 근거를 보류하고, 같은 광고주명 기업을 하나로 모은다. "
        "기본은 계획만 출력한다. --apply --actor-email <관리자>로만 저장하며, 수집기를 정지한 뒤 실행한다."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="계획을 실제로 저장한다.")
        parser.add_argument(
            "--actor-email", default="", help="숨김 전환을 기록할 기업 관리자 이메일."
        )
        parser.add_argument("--top", type=int, default=20, help="출력할 통합 광고주명 상위 개수.")

    def handle(self, *args, **options):
        actor = self._actor(options["actor_email"]) if options["apply"] else None
        plan = build_plan()
        self._report(plan, options["top"], applied=actor is not None)
        if actor is not None:
            apply_plan(plan, actor)
            self.stdout.write("저장 완료.")

    def _actor(self, email):
        if not email:
            raise CommandError("--apply에는 --actor-email이 필요합니다.")
        user = get_user_model().objects.filter(email__iexact=email).first()
        if user is None:
            raise CommandError("관리자 계정을 찾을 수 없습니다.")
        # 저장을 시작하기 전에 권한을 확인해 중간 실패로 일부만 바뀌는 일을 막는다.
        require_directory_manager(user)
        return user

    def _report(self, plan, top, *, applied):
        self.stdout.write(f"[{'저장' if applied else '계획(저장 안 함)'}]")
        self.stdout.write("근거 보류 사유별:")
        for reason, count in sorted(plan.deactivate_reasons.items()):
            self.stdout.write(f"  {reason}: {count}")
        self.stdout.write("기업 통합:")
        self.stdout.write(f"  같은 광고주명 집단: {plan.groups}")
        self.stdout.write(f"  숨길 중복 기업: {len(plan.dupes)}")
        self.stdout.write(
            f"  옮길 근거: {plan.moved_total}, 중복 영상으로 보류: {plan.retired_total}"
        )
        for reason, count in sorted(plan.skipped.items()):
            self.stdout.write(f"  건너뜀 - {reason}: {count}")
        self.stdout.write(f"모델 재판정 대상(채널명·광고주명 포함 관계): {plan.review_candidates}")
        self.stdout.write("활성 근거 없는 공개 기업:")
        self.stdout.write(f"  비공개 전환: {len(plan.zombies)}")
        self.stdout.write(f"  활성 근거 있는 공개 기업: {plan.public_before} → {plan.public_after}")
        self.stdout.write(f"통합 광고주명 상위 {top}:")
        for name, companies in plan.merged_names.most_common(top):
            self.stdout.write(f"  {name}: {companies}개 기업 → 1개")


class Plan:
    def __init__(self):
        self.deactivate = {}  # evidence pk -> reason (저장 시 active=False)
        self.deactivate_reasons = Counter()
        self.groups = 0
        self.groupsets = []  # 기준 기업 하나당 한 묶음. 묶음 단위로 원자적으로 적용한다.
        self.skipped = Counter()
        self.merged_names = Counter()
        self.zombies = []
        self.public_before = 0
        self.public_after = 0
        self.review_candidates = 0

    @property
    def dupes(self):
        return [dupe for group in self.groupsets for dupe in group["dupes"]]

    @property
    def moved_total(self):
        return sum(len(d["moves"]) for d in self.dupes)

    @property
    def retired_total(self):
        return sum(len(d["retires"]) for d in self.dupes)


def build_plan():
    plan = Plan()
    companies = {
        row["pk"]: row
        for row in CompanyDirectoryEntry.objects.filter(
            origin="YOUTUBE", observed_identity_key__isnull=False
        )
        .order_by("pk")
        .annotate(brand_key=youtube_brand_key())
        .values(
            "pk",
            "name",
            "brand_key",
            "status",
            "created_at",
            "linked_business_id",
            "observed_identity_key",
        )
    }
    brands = list(
        AutomaticBrand.objects.filter(company_id__in=list(companies)).values(
            "pk", "company_id", "identity_key", "expires_at", "verified_at"
        )
    )
    brands_by_company = defaultdict(list)
    canonical_brand = {}
    for brand in brands:
        brands_by_company[brand["company_id"]].append(brand)
        company = companies[brand["company_id"]]
        if brand["identity_key"] == company["observed_identity_key"]:
            canonical_brand[brand["company_id"]] = brand
    rows = list(
        AutomaticEvidence.objects.filter(active=True, brand__company__origin="YOUTUBE")
        .order_by("pk")
        .values_list(
            "pk",
            "brand_id",
            "brand__brand",
            "brand__company_id",
            "candidate_id",
            "candidate__channel_name",
            "excerpt",
            "evidence__research_context__pk",
        )
    )
    owner = {}
    active_by_company = defaultdict(list)
    for pk, brand_id, brand_name, company_id, candidate_id, channel_name, excerpt, review in rows:
        owner[pk] = company_id
        reason = None
        if invalid_brand_name(brand_name):
            reason = "invalid_name"
        elif same_channel_name(brand_name, channel_name):
            reason = "self_channel"
        elif names_overlap(brand_name, channel_name):
            # 자체 채널 여부는 모델이 판정해야 한다. 여기서는 재판정 대상만 센다.
            plan.review_candidates += 1
        if reason and review is None:
            plan.deactivate[pk] = reason
            plan.deactivate_reasons[reason] += 1
        else:
            active_by_company[company_id].append((pk, candidate_id))

    manual_entries = set(
        CompanyAdvertisingEvidence.objects.filter(
            Q(automatic_context__isnull=True) | Q(research_context__isnull=False),
            entry__origin="YOUTUBE",
        ).values_list("entry_id", flat=True)
    )
    # 비활성 근거도 (candidate, brand) 고유 제약과 기존 영상 범위에 참여한다.
    candidates_by_company = defaultdict(list)
    for company_id, candidate_id in AutomaticEvidence.objects.filter(
        brand__company_id__in=companies
    ).values_list("brand__company_id", "candidate_id"):
        candidates_by_company[company_id].append(candidate_id)
    by_key = defaultdict(list)
    for pk, row in companies.items():
        by_key[row["brand_key"]].append(pk)

    moved_to = {}  # evidence pk -> 기준 기업 pk
    for members in by_key.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda pk: (companies[pk]["created_at"], pk))
        canonical, dupes = members[0], members[1:]
        plan.groups += 1
        if companies[canonical]["status"] == "HIDDEN":
            plan.skipped["기준 기업이 숨김 상태"] += len(dupes)
            continue
        base = canonical_brand.get(canonical)
        if base is None:
            plan.skipped["기준 기업에 대표 브랜드 없음"] += len(dupes)
            continue
        seen = set(candidates_by_company[canonical])
        group = {"canonical": canonical, "brand": base["pk"], "dupes": [], "expiry": None}
        expires, verified = base["expires_at"], base["verified_at"]
        for dupe in dupes:
            # 이미 숨긴 기업은 이전 통합의 결과이거나 관리자가 숨긴 기업이므로 다시 옮기지 않는다.
            if companies[dupe]["status"] == "HIDDEN":
                continue
            if companies[dupe]["linked_business_id"] is not None:
                plan.skipped["가입 연결된 중복 기업"] += 1
                continue
            if dupe in manual_entries:
                plan.skipped["수동 근거가 있는 중복 기업"] += 1
                continue
            candidate_ids = candidates_by_company[dupe]
            if seen.intersection(candidate_ids) or len(candidate_ids) != len(set(candidate_ids)):
                plan.skipped["같은 영상의 별도 광고주 범위"] += 1
                continue
            seen.update(candidate_ids)
            moves, retires = [], []
            for pk, candidate_id in active_by_company[dupe]:
                moves.append(pk)
                moved_to[pk] = canonical
            for brand in brands_by_company[dupe]:
                expires = max(expires, brand["expires_at"])
                verified = max(verified, brand["verified_at"])
            group["dupes"].append({"id": dupe, "moves": moves, "retires": retires})
        group["expiry"] = (expires, verified)
        if group["dupes"]:
            plan.groupsets.append(group)
            plan.merged_names[companies[canonical]["name"]] += len(group["dupes"])

    # 저장 후 기업별 활성 근거 수. 옮겨진 근거는 기준 기업으로, 중복으로 보류된 근거는 제외한다.
    retired_rows = {pk for group in plan.groupsets for d in group["dupes"] for pk in d["retires"]}
    merged_dupes = {d["id"] for group in plan.groupsets for d in group["dupes"]}
    after = Counter()
    for pk, company_id in owner.items():
        if pk in plan.deactivate or pk in retired_rows:
            continue
        after[moved_to.get(pk, company_id)] += 1
    before = set(owner.values())
    plan.public_before = sum(
        1 for pk, row in companies.items() if row["status"] == "PUBLISHED" and pk in before
    )
    plan.zombies = [
        pk
        for pk, row in companies.items()
        if row["status"] == "PUBLISHED"
        and pk not in merged_dupes
        and pk not in manual_entries
        and row["linked_business_id"] is None
        and after[pk] == 0
    ]
    plan.public_after = sum(
        1
        for pk, row in companies.items()
        if row["status"] == "PUBLISHED" and pk not in merged_dupes and after[pk] > 0
    )
    return plan


@transaction.atomic
def apply_plan(plan, actor):
    require_directory_manager(actor)
    companies = CompanyDirectoryEntry.objects.filter(
        origin="YOUTUBE", observed_identity_key__isnull=False
    )
    lock_youtube_names(companies.values_list("name", flat=True))
    list(companies.select_for_update().order_by("pk").values_list("pk", flat=True))
    # 보고한 계획 뒤 원문·검수·공개 상태가 바뀌었으면 일부만 적용하지 않고 새 검토를 요구한다.
    current = build_plan()
    if (
        current.deactivate != plan.deactivate
        or current.groupsets != plan.groupsets
        or current.zombies != plan.zombies
    ):
        raise CommandError(
            "검토 뒤 광고주 상태가 바뀌었습니다. 수집기를 정지하고 계획을 다시 확인하세요."
        )
    for pk in plan.deactivate:
        _deactivate(pk)
    for group in plan.groupsets:
        with transaction.atomic():
            brand = AutomaticBrand.objects.get(pk=group["brand"])
            for dupe in group["dupes"]:
                for pk in dupe["moves"]:
                    evidence = AutomaticEvidence.objects.select_related("evidence").get(pk=pk)
                    evidence.brand_id = group["brand"]
                    evidence.save(update_fields=["brand"])
                    record = evidence.evidence
                    record.entry_id = group["canonical"]
                    record.save(update_fields=["entry"])
                for pk in dupe["retires"]:
                    _deactivate(pk)
            brand.expires_at, brand.verified_at = group["expiry"]
            brand.save()
            for dupe in group["dupes"]:
                transition_entries(
                    actor,
                    CompanyDirectoryEntry.objects.filter(pk=dupe["id"]),
                    "hide",
                    reason=f"{MERGE_REASON} · 기준 {group['canonical']}",
                )
    for pk in plan.zombies:
        transition_entries(
            actor,
            CompanyDirectoryEntry.objects.filter(pk=pk),
            "hide",
            reason=ZOMBIE_REASON,
        )


def _deactivate(pk):
    evidence = AutomaticEvidence.objects.get(pk=pk)
    evidence.active = False
    evidence.save(update_fields=["active"])
