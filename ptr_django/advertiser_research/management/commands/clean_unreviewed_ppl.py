import json

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from advertiser_research.cleanup import clean_candidates


class Command(BaseCommand):
    help = "미검수 자동 후보의 유료 PPL 기준 사전 점검. --apply와 점검 지문으로만 적용합니다."

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True)
        parser.add_argument("--legacy-job")
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--expected-digest")

    def handle(self, *args, **options):
        try:
            actor = get_user_model().objects.get(username=options["actor"])
            result = clean_candidates(
                actor,
                legacy_job=options["legacy_job"],
                apply=options["apply"],
                expected_digest=options["expected_digest"],
            )
        except (ValidationError, get_user_model().DoesNotExist) as exc:
            raise CommandError(
                " ".join(exc.messages)
                if isinstance(exc, ValidationError)
                else "운영자 계정을 확인해 주세요."
            ) from None
        self.stdout.write(json.dumps(result, ensure_ascii=False, sort_keys=True))
