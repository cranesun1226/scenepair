import json
import uuid

from django.core.management.base import BaseCommand, CommandError

from seed_preparation.legacy import migrate_seed_workflow, verify_seed_migration


class Command(BaseCommand):
    help = "기존 제품과 AI 제작 이력을 통합 Seed 작업 공간에 안전하게 연결합니다."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--verify", action="store_true")
        parser.add_argument("--batch-size", type=int, default=100)
        parser.add_argument("--resume-after")

    def handle(self, *args, **options):
        if options["apply"] and options["verify"]:
            raise CommandError("apply와 verify는 함께 사용할 수 없습니다.")
        if options["verify"]:
            self.stdout.write(
                json.dumps(
                    {"mode": "verify", **verify_seed_migration()},
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
            return
        batch_size = options["batch_size"]
        if not 1 <= batch_size <= 1000:
            raise CommandError("batch-size는 1~1000이어야 합니다.")
        cursor = None
        if options["resume_after"]:
            try:
                cursor = uuid.UUID(options["resume_after"])
            except ValueError as exc:
                raise CommandError("resume-after는 UUID여야 합니다.") from exc
        summary = migrate_seed_workflow(
            apply=options["apply"],
            batch_size=batch_size,
            resume_after=cursor,
        )
        mode = "apply" if options["apply"] else "dry-run"
        self.stdout.write(json.dumps({"mode": mode, **summary}, ensure_ascii=False, sort_keys=True))
