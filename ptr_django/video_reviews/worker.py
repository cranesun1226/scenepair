"""The matching worker supervises this independent queue thread; web requests never run AI."""

import logging
import threading

from django.db import close_old_connections, connections

from . import followups, pipeline
from .pipeline import expire, run_one

RELEASE_WAIT_SECONDS = 20
releaser = None


def loop():
    while not pipeline.stopping.is_set():
        close_old_connections()
        try:
            expire()
            if run_one() or followups.run_pending():
                continue
        except Exception as exc:
            logging.getLogger(__name__).error(
                "Video review queue cycle failed: %s", type(exc).__name__
            )
        pipeline.stopping.wait(5)


def reset():
    global releaser
    pipeline.stopping.clear()
    releaser = None


def start():
    thread = threading.Thread(target=loop, name="video-review-queue", daemon=True)
    thread.start()
    return thread


def release():
    try:
        pipeline.release_held()
    finally:
        connections.close_all()


def stop(*_):
    """SIGTERM handler: claim nothing more and fail the review in flight right now.

    The release runs on its own thread and database connection because the signal interrupts
    the main thread wherever it is, possibly in the middle of a query.
    """
    global releaser
    pipeline.stopping.set()
    if releaser is None:
        releaser = threading.Thread(target=release, name="video-review-release", daemon=True)
        releaser.start()


def wait_released(timeout=RELEASE_WAIT_SECONDS):
    if releaser is not None:
        releaser.join(timeout)
