"""매칭 알림과 인증자료 보관 기간을 관리한다."""

import logging
import signal
import threading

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
from video_reviews.worker import reset as reset_video_reviews
from video_reviews.worker import start as start_video_reviews
from video_reviews.worker import stop as stop_video_reviews
from video_reviews.worker import wait_released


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
        done = threading.Event()
        previous = None
        if not options["once"]:
            reset_video_reviews()

            # docker stop sends SIGTERM. A deploy must not leave a review leased until its
            # lease runs out, so stop claiming and fail the one in flight before exiting.
            def terminate(*_):
                done.set()
                stop_video_reviews()

            previous = signal.signal(signal.SIGTERM, terminate)
        review_thread = None if options["once"] else start_video_reviews()
        try:
            while not done.is_set():
                if review_thread and not review_thread.is_alive() and not done.is_set():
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
                done.wait(30)
        finally:
            if not options["once"]:
                wait_released()
                signal.signal(signal.SIGTERM, previous or signal.SIG_DFL)
