from django.core.management.base import BaseCommand
from django.utils import timezone

from creative_agent.models import CreativeAsset
from creative_agent.services.deletion import process_next_deletion, schedule_asset_deletion


class Command(BaseCommand):
    help = "만료된 AI 광고 자산을 비공개 저장소에서 삭제합니다."

    def handle(self, *args, **options):
        for asset in CreativeAsset.objects.filter(status="ready", expires_at__lte=timezone.now()):
            schedule_asset_deletion(asset)
            asset.status = CreativeAsset.Status.DELETING
            asset.save(update_fields=["status"])
        count = 0
        while process_next_deletion():
            count += 1
        self.stdout.write(f"삭제 작업 {count}건을 처리했습니다.")
