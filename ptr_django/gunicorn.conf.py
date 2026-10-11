"""환경별 CPU 여유에 맞춰 웹 프로세스 수를 조절한다."""

import os

workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
if workers < 1:
    raise ValueError("WEB_CONCURRENCY must be a positive integer")
