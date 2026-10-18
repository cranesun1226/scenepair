"""매칭 알림과 인증자료 보관 기간을 관리한다."""

import logging
import time

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import BaseCommand

from accounts.admin_alerts import dispatch_security_alerts
from billing.services import reconcile
from config.worker_progress import completed_cycle
from matching.discovery_summary import refresh_summaries
from matching.services import (
    dispatch_notifications,
    housekeeping,
    refresh_publications,
)
from matching.slack import dispatch_slack_alerts
from video_reviews.worker import start as start_video_reviews


def expire_research_records():
    if cache.add("advertiser-research-expiration", True, timeout=3600):
        try:
            call_command("expire_advertiser_research", verbosity=0)
        except Exception:
            cache.delete("advertiser-research-expiration")
            raise


class Command(BaseCommand):
    help = "매칭 알림 발송·제안 만료·인증자료 보관 기간·공개 성과 집계를 처리한다"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        review_thread = None if options["once"] else start_video_reviews()
        while True:
            if review_thread and not review_thread.is_alive():
                review_thread = start_video_reviews()
            try:
                refresh_summaries()
            except Exception:
                logging.getLogger(__name__).exception("Discovery summary refresh failed")
            housekeeping()
            expire_research_records()
            dispatch_notifications()
            dispatch_slack_alerts()
            dispatch_security_alerts()
            refresh_publications()
            reconcile()
            completed_cycle()
            if options["once"]:
                return
            time.sleep(30)
