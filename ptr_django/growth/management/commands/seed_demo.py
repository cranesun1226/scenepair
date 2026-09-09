from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from growth.models import Experiment, Product


class Command(BaseCommand):
    help = "Create explicitly labeled example data for local review. No fake traffic or spend."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo data is only available with DEBUG=True.")
        for slug, name, category, tagline, need in [
            (
                "demo-focus",
                "Example · Focus",
                "생산성",
                "작은 팀을 위한 간단한 협업 도구입니다.",
                "productivity",
            ),
            (
                "demo-story",
                "Example · Story",
                "마케팅",
                "더 나은 콘텐츠 제작을 위한 도구입니다.",
                "marketing",
            ),
        ]:
            product, _ = Product.objects.get_or_create(
                url=f"https://example.com/{slug}",
                defaults={
                    "name": name,
                    "category": category,
                    "tagline": tagline,
                    "status": "selected",
                    "target_roles": ["founder", "team", "freelancer"],
                    "needs": [need],
                    "public_note": "화면 검증을 위한 예시 제품입니다. 실제 Growth Grant 선정 제품이 아닙니다.",
                },
            )
            Experiment.objects.get_or_create(
                slug=slug,
                defaults={
                    "product": product,
                    "name": name + " 데모 실험",
                    "status": "running",
                    "hypothesis": "로컬 화면 검증용. 실제 광고 집행 금지.",
                },
            )
        self.stdout.write(
            self.style.SUCCESS("예시 제품 2개 생성. 실제 성과 데이터는 생성하지 않았습니다.")
        )
