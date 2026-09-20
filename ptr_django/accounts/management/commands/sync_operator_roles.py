from django.core.management.base import BaseCommand

from accounts.operator_roles import sync_operator_roles


class Command(BaseCommand):
    help = "포투런 운영 관리자·조회자 그룹의 권한을 현재 모델에 맞게 동기화합니다."

    def handle(self, *args, **options):
        sync_operator_roles(using="default")
        self.stdout.write(self.style.SUCCESS("운영 역할 권한을 동기화했습니다."))

