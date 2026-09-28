"""Record completed worker cycles, never a background timer or job/customer data."""

import json
import math
import os
import tempfile
import time
from pathlib import Path

PROGRESS_FILE = Path("/tmp/porturun-worker-progress.json")


def completed_cycle():
    # Each worker has its own container filesystem. Keep the previous completion on
    # restart: a crash loop must not make an old completion look fresh.
    descriptor, temporary = tempfile.mkstemp(prefix="worker-progress-", dir=PROGRESS_FILE.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump({"completed_at": int(time.time())}, stream)
        os.replace(temporary, PROGRESS_FILE)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_progress():
    with PROGRESS_FILE.open() as stream:
        value = json.loads(stream.read(512))
    stamp = value.get("completed_at")
    if type(stamp) not in (int, float) or not math.isfinite(stamp) or stamp <= 0:
        raise ValueError("Invalid completion time")
    return {"completed_at": stamp}


if __name__ == "__main__":
    try:
        print(json.dumps(read_progress()))
    except (OSError, ValueError, AttributeError):
        raise SystemExit(1) from None
