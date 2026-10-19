import json

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from automation.cleanup import clean_candidates


class Command(BaseCommand):
    help = "미검수 자동 후보의 유료 PPL 기준 사전 점검. --apply와 점검 지문으로만 적용합니다."

    def add_arguments(self, parser):
        parser.add_argument("--actor", required=True)
        parser.add_argument("--legacy-job")
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--expected-digest")

    def handle(self, *args, **options):
        # 판정 근거가 정규식 목록(ppl_policy)이라 삭제·보존 결정을 자동 적용하지 않는다. 검토 결과만 출력한다.
        if options["apply"]:
            raise CommandError(
                "정규식 기준 정리는 자동 적용하지 않습니다. 검토 출력만 사용하고 LLM 재판정 절차를 따르세요."
            )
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
