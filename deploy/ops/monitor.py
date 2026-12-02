"""External, bounded probes with state-change alerts. No URL queries or response bodies in logs."""

import json
import os
import time
import urllib.request

import boto3
from botocore.config import Config

SDK_CONFIG = Config(connect_timeout=3, read_timeout=5, retries={"max_attempts": 2, "mode": "standard"})
PUBLIC_URL = "https://porturun.com/"
PUBLIC_ENDPOINT_ISSUE = "public_endpoint_1"


def probe(url):
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Porturun-Healthcheck/1.0"})
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status == 200
    except Exception:
        return False


def read_json(client, bucket, key):
    try:
        response = client.get_object(Bucket=bucket, Key=key)
    except client.exceptions.NoSuchKey:
        return {}
    with response["Body"] as stream:
        return json.loads(stream.read(32768))


def transition(previous, current, now):
    """Require two samples for failure, immediate recovery, then remind every 12 hours."""
    # Count each issue independently. A flapping endpoint must not keep resetting
    # confirmation of a persistently stalled worker. Read old state on first rollout.
    prior_counts = previous.get("counts", {code: previous.get("count", 0)
                                          for code in previous.get("pending", [])})
    counts = {code: min(prior_counts.get(code, 0) + 1, 3) for code in current}
    prior_active = previous.get("active", [])
    active = sorted(code for code in current if counts[code] >= 2 or code in prior_active)
    notified_at = previous.get("notified_at", 0)
    notify = active != prior_active or bool(active and now - notified_at >= 12 * 3600)
    return {"pending": current, "counts": counts, "active": active,
            "notified_at": now if notify else notified_at}, notify


def handler(event, context):
    now = int(time.time())
    s3 = boto3.client("s3", config=SDK_CONFIG)
    bucket = os.environ["BACKUP_BUCKET"]
    previous = read_json(s3, bucket, "monitor/state.json")
    # Discard retired issues without sending a recovery alert for them.
    previous["active"] = [code for code in previous.get("active", []) if code == PUBLIC_ENDPOINT_ISSUE]
    current = [] if probe(PUBLIC_URL) else [PUBLIC_ENDPOINT_ISSUE]
    updated, notify = transition(previous, current, now)
    if notify:
        sns = boto3.client("sns", config=SDK_CONFIG)
        sns.publish(TopicArn=os.environ["ALERT_TOPIC"], Subject="Porturun 운영 경보" if updated["active"] else "Porturun 정상 복구",
                    Message=json.dumps({"service": "porturun", "issues": updated["active"], "at": now,
                                        "cpu": {}}, ensure_ascii=False))
    s3.put_object(Bucket=bucket, Key="monitor/state.json", Body=json.dumps(updated).encode(),
                  ContentType="application/json", ServerSideEncryption="AES256")
    print(json.dumps({"issue_count": len(current), "notified": notify}))
    return {"issue_count": len(current), "notified": notify}
