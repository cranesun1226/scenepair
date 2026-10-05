import hashlib
import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from automation.models import OfficialSourceCandidate
from automation.official_sources import (
    duplicate_holds,
    fingerprint,
    hold_reasons,
    identity,
    lock_pipeline,
    register_draft,
    require_manager,
    review_candidate,
    save_candidate,
    text_only,
    validate_payload,
)
from matching.directory_services import transition_entries, validate_publication
from matching.models import CompanyDirectoryEntry, OperationLog


class Command(BaseCommand):
    help = "공식 자료 후보 JSONL의 미확인 항목만 보고합니다. --import-held로만 후보 저장하며 승인·등록·공개하지 않습니다."

    def add_arguments(self, parser):
        parser.add_argument("path")
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--import-held", action="store_true")
        mode.add_argument("--publish-reviewed-text", action="store_true")
        parser.add_argument("--actor-id", type=int)
        parser.add_argument("--review-reason")

    @transaction.atomic
    def handle(self, *args, **options):
        try:
            content = Path(options["path"]).read_bytes()
            if len(content) > 500000:
                raise ValueError
            rows = [json.loads(line) for line in content.decode().splitlines() if line.strip()]
            if not 1 <= len(rows) <= 10 or len({row["candidate_id"] for row in rows}) != len(rows):
                raise ValueError
            for row in rows:
                validate_payload(row)
            publishing = options["publish_reviewed_text"]
            reason = (options.get("review_reason") or "").strip()
            if publishing and (
                not reason or len(reason) > 2000 or not all(text_only(row) for row in rows)
            ):
                raise ValueError
            identities = [identity(row) for row in rows]
            report = []
            actor = (
                get_user_model().objects.get(pk=options["actor_id"])
                if options["import_held"] or publishing
                else None
            )
            if actor:
                require_manager(actor)
                lock_pipeline()
            candidates = {}
            for row, resolved in zip(rows, identities, strict=True):
                holds = hold_reasons(row)
                if identities.count(resolved) > 1:
                    holds.append("identity.duplicate_in_bundle")
                if actor:
                    # Explicit append-only import. Updating an existing candidate requires its
                    # observed revision in Admin, so a batch can never replace human research.
                    existing = OfficialSourceCandidate.objects.filter(
                        pk=row["candidate_id"]
                    ).first()
                    key = (
                        hashlib.sha256(f"{resolved[0]}\n{resolved[1]}".encode()).hexdigest()
                        if resolved[1]
                        else None
                    )
                    conflicting = (
                        key
                        and OfficialSourceCandidate.objects.filter(identity_key=key)
                        .exclude(pk=row["candidate_id"])
                        .exists()
                    )
                    if publishing and (
                        identities.count(resolved) > 1 or not existing and conflicting
                    ):
                        if conflicting:
                            holds.append("identity.existing_brand_candidate")
                        OperationLog.objects.get_or_create(
                            action="공식 자료 중복 접수 보류",
                            reason=f"{row['candidate_id']} · {fingerprint(row)} · {','.join(sorted(set(holds)))}",
                            defaults={"actor": actor},
                        )
                        candidates[row["candidate_id"]] = None
                        report.append(
                            {
                                "candidate_id": row["candidate_id"],
                                "brand": row["brand"],
                                "decision": "HELD",
                                "saved": False,
                                "research_only": sorted(set(holds)),
                                "effort": row.get("effort", {}),
                            }
                        )
                        continue
                    if not existing or existing.digest != fingerprint(row, existing.logo):
                        existing, _ = save_candidate(
                            actor,
                            row,
                            expected_revision=0,
                            reason=reason if publishing else "공식 자료 수동 접수",
                        )
                    candidates[row["candidate_id"]] = existing
                report.append(
                    {
                        "candidate_id": row["candidate_id"],
                        "brand": row["brand"],
                        "decision": "HELD" if holds else "NEEDS_REVIEW",
                        "research_only": holds,
                        "effort": row.get("effort", {}),
                    }
                )
            if publishing:
                for row, result in zip(rows, report, strict=True):
                    candidate = candidates[row["candidate_id"]]
                    if candidate is None:
                        continue
                    from automation.official_sources import registration_holds

                    persistent_holds = (
                        hold_reasons(candidate.payload, logo=candidate.logo)
                        + duplicate_holds(candidate.payload, candidate.pk)
                        + registration_holds(candidate)
                    )
                    holds = result["research_only"] + persistent_holds
                    if holds:
                        result.update(decision="HELD", research_only=sorted(set(holds)))
                        last_review = candidate.reviews.first()
                        if (
                            candidate.status != "HELD"
                            or not last_review
                            or sorted(set(last_review.holds)) != sorted(set(persistent_holds))
                        ):
                            review_candidate(
                                actor,
                                candidate.pk,
                                expected_revision=candidate.revision,
                                approve=False,
                                reason=reason,
                                for_registration=True,
                            )
                        continue
                    if candidate.status == "HELD":
                        candidate = review_candidate(
                            actor,
                            candidate.pk,
                            expected_revision=candidate.revision,
                            approve=True,
                            reason=reason,
                        )
                    entry, _ = register_draft(
                        actor, candidate.pk, expected_revision=candidate.revision
                    )
                    # Even an idempotent already-public row must satisfy current freshness,
                    # evidence, image-absence and purpose guards before reporting success.
                    validate_publication(entry)
                    transition_entries(
                        actor,
                        CompanyDirectoryEntry.objects.filter(pk=entry.pk),
                        "publish",
                        reason=reason[:1000],
                    )
                    result.update(decision="PUBLISHED", company_id=str(entry.pk))
        except (
            OSError,
            UnicodeError,
            ValueError,
            KeyError,
            TypeError,
            ValidationError,
            get_user_model().DoesNotExist,
        ) as exc:
            raise CommandError("공식 자료 파일·검수 버전·운영자 권한을 확인해 주세요.") from exc
        self.stdout.write(
            json.dumps(
                {"written": bool(actor), "count": len(report), "rows": report},
                ensure_ascii=False,
                indent=2,
            )
        )
