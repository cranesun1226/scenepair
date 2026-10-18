"""The matching worker supervises this independent queue thread; web requests never run AI."""

import logging
import threading
import time

from django.db import close_old_connections

from .pipeline import expire, run_one


def loop():
    while True:
        close_old_connections()
        try:
            expire()
            if run_one():
                continue
        except Exception as exc:
            logging.getLogger(__name__).error(
                "Video review queue cycle failed: %s", type(exc).__name__
            )
        time.sleep(5)


def start():
    thread = threading.Thread(target=loop, name="video-review-queue", daemon=True)
    thread.start()
    return thread
