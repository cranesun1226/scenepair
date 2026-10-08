"""자격 증명 없는 제한 시간 브라우저 하위 프로세스."""

import base64
import json
import os
import signal
import sys
import time
from threading import Thread

from automation.collector.research_http import FetchError, PublicHTTP


def main():
    http = PublicHTTP()
    try:
        request = json.loads(sys.stdin.buffer.read(16384))
        http.deadline = time.monotonic() + min(90, max(1, float(request["seconds"])))
        parent = int(request.get("parent_pid", os.getppid()))

        def watch_parent():
            while True:
                time.sleep(1)
                if os.getppid() != parent or time.monotonic() > http.deadline + 2:
                    if os.getpgrp() == os.getpid():
                        os.killpg(os.getpid(), signal.SIGKILL)
                    os._exit(1)

        Thread(target=watch_parent, daemon=True).start()
        if request.get("mode") == "youtube_comments":
            from automation.collector.youtube_browser import render

            result = render(request["video_id"], http.deadline)
        else:
            url, html, images = http._rendered_assets(request["url"])
            result = {
                "url": url,
                "html": html,
                "images": [base64.b64encode(x).decode() for x in images],
            }
    except FetchError as exc:
        result = {"error": str(exc), "diagnostics": getattr(exc, "diagnostics", {})}
    except Exception:
        result = {"error": "browser_failed"}
    finally:
        http.client.close()
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
