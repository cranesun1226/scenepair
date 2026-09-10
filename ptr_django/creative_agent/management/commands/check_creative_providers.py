from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from creative_agent.services.openai_client import OpenAICreativeProvider, ProviderError


class Command(BaseCommand):
    help = "명시적으로 요청할 때만 OpenAI 모델 접근을 최소 유료 호출로 확인합니다."

    def add_arguments(self, parser):
        parser.add_argument(
            "--include-image",
            action="store_true",
            help="설정된 이미지 모델도 최소 생성 호출로 확인합니다.",
        )

    def handle(self, *args, **options):
        try:
            provider = OpenAICreativeProvider()
            response = provider.client.responses.create(
                model=settings.OPENAI_CREATIVE_TEXT_MODEL,
                input="한국어로 확인이라고만 답하세요.",
                max_output_tokens=16,
            )
        except ProviderError as exc:
            raise CommandError(exc.code) from exc
        except Exception as exc:
            raise CommandError("AI_PROVIDER_CHECK_FAILED") from exc
        self.stdout.write(self.style.SUCCESS(f"텍스트 모델 확인 완료: {response.id}"))
        if options["include_image"]:
            try:
                image = provider.generate_background(
                    {
                        "visual": {
                            "background_prompt": (
                                "깨끗한 짙은 초록색 종이 질감의 추상 광고 배경, "
                                "사람과 제품 없이 단순한 면 구성"
                            )
                        }
                    }
                )
            except ProviderError as exc:
                raise CommandError(exc.code) from exc
            self.stdout.write(self.style.SUCCESS(f"이미지 모델 확인 완료: {len(image)} bytes"))
