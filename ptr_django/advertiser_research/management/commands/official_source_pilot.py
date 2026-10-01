import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from advertiser_research.models import OfficialSourceCandidate
from advertiser_research.official_sources import (
    fingerprint,
    hold_reasons,
    identity,
    require_manager,
    save_candidate,
    validate_payload,
)


class Command(BaseCommand):
    help = "공식 자료 후보 JSONL의 미확인 항목만 보고합니다. --import-held로만 후보 저장하며 승인·등록·공개하지 않습니다."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--import-held", action="store_true")
        parser.add_argument("--actor-id", type=int)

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
            identities = [identity(row) for row in rows]
            report = []
            actor = get_user_model().objects.get(pk=options["actor_id"]) if options["import_held"] else None
            if actor:
                require_manager(actor)
            for row, resolved in zip(rows, identities, strict=True):
                holds = hold_reasons(row)
                if identities.count(resolved) > 1:
                    holds.append("identity.duplicate_in_bundle")
                if actor:
                    # Explicit append-only import. Updating an existing candidate requires its
                    # observed revision in Admin, so a batch can never replace human research.
                    existing = OfficialSourceCandidate.objects.filter(pk=row["candidate_id"]).first()
                    if not existing or existing.digest != fingerprint(row, existing.logo):
                        save_candidate(actor, row, expected_revision=0)
                report.append({"candidate_id": row["candidate_id"], "brand": row["brand"], "decision": "HELD" if holds else "NEEDS_REVIEW", "research_only": holds, "effort": row.get("effort", {})})
        except (OSError, UnicodeError, ValueError, KeyError, TypeError, ValidationError, get_user_model().DoesNotExist) as exc:
            raise CommandError("공식 자료 파일·검수 버전·운영자 권한을 확인해 주세요.") from exc
        self.stdout.write(json.dumps({"written": bool(actor), "count": len(report), "rows": report}, ensure_ascii=False, indent=2))
