"""External, bounded probes with state-change alerts. No URL queries or response bodies in logs."""

import json
import math
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.config import Config

SDK_CONFIG = Config(connect_timeout=3, read_timeout=5, retries={"max_attempts": 2, "mode": "standard"})
URLS = (
    "https://porturun.com/",
    "https://influencer.porturun.com/",
    "https://advertiser.porturun.com/",
    "https://porturun.com/api/health/",
)


def probe(url):
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Porturun-Healthcheck/1.0"})
        with urllib.request.urlopen(request, timeout=5) as response:
            if response.status != 200:
                return False
            if url.endswith("/api/health/"):
                return json.loads(response.read(4096)).get("status") == "ok"
            return True
    except Exception:
        return False


def read_json(client, bucket, key):
    try:
        response = client.get_object(Bucket=bucket, Key=key)
    except client.exceptions.NoSuchKey:
        return {}
    with response["Body"] as stream:
        return json.loads(stream.read(32768))


def fresh(value, name, now, maximum):
    stamp = value.get(name, 0)
    return type(stamp) in (int, float) and math.isfinite(stamp) and stamp > 0 and 0 <= now - stamp <= maximum


def billing_issues(value):
    groups = {
        "billing_review_required": ("review_wallets", "review_orders", "review_refunds"),
        "billing_confirmation_delayed": ("old_confirming_orders",),
        "billing_refund_delayed": ("old_pending_refunds",),
        "billing_manual_refund_delayed": ("old_manual_refunds",),
        "billing_reconciliation_delayed": ("overdue_order_checks", "overdue_refund_checks"),
        "billing_webhook_delayed": ("old_webhooks",),
    }
    if not isinstance(value, dict) or value.get("policy") != "billing-health-v1" or not all(
            type(value.get(key)) is int and value[key] >= 0
            for keys in groups.values() for key in keys):
        return ["billing_status_missing"]
    return [code for code, keys in groups.items() if any(value[key] for key in keys)]


def cpu_metrics(host):
    """Only bounded-purpose numeric fields may enter alerts, never host payloads."""
    cpu = host.get("cpu", {})
    cpu = cpu if isinstance(cpu, dict) else {}
    return {key: cpu[key] for key in ("load_per_cpu", "busy_pct", "steal_pct")
            if type(cpu.get(key)) in (int, float) and math.isfinite(cpu[key]) and cpu[key] >= 0}


def issues(host, backup, results, now):
    found = []
    for index, good in enumerate(results):
        if not good:
            found.append(f"public_endpoint_{index + 1}")
    if not fresh(host, "at", now, 15 * 60):
        found.append("host_heartbeat_stale")
    else:
        required = ("caddy", "postgres", "redis", "django", "next", "gateway", "youtube-worker", "matching-worker")
        if any(host.get("services", {}).get(name) is not True for name in required):
            found.append("container_unhealthy")
        for name in ("youtube-worker", "matching-worker"):
            progress = host.get("worker_progress", {}).get(name, {})
            # New containers may be working their first (bounded) batch. Old
            # completion times and restart loops never receive renewed grace.
            starting = progress.get("completed_at") == 0 and fresh(progress, "created_at", now, 30 * 60)
            if not starting and not fresh(progress, "completed_at", now, 30 * 60):
                found.append(name.replace("-", "_") + "_stalled")
        security = host.get("admin_security", {})
        security = security if isinstance(security, dict) else {}
        if not security:
            found.append("admin_security_status_missing")
        else:
            if not security.get("active_staff", 0) or security.get("mfa_ready") != security["active_staff"] or not security.get("emergency_ready"):
                found.append("admin_security_setup_incomplete")
            if not security.get("alerts_configured"):
                found.append("admin_security_alerts_unconfigured")
        if security.get("failed_alerts", 0) or security.get("overdue_alerts", 0):
            found.append("admin_security_alert_delivery_failed")
        found.extend(billing_issues(host.get("billing_health")))
        probe = host.get("operations_probe", {})
        probe = probe if isinstance(probe, dict) else {}
        if probe.get("status") == "timeout":
            found.append("operations_health_timeout")
        duration = probe.get("duration_ms")
        if type(duration) in (int, float) and math.isfinite(duration) and duration > 15000:
            found.append("operations_health_slow")
        cpu = cpu_metrics(host)
        # Linux load includes uninterruptible I/O waits. A backup can push load
        # above the CPU count while capacity remains available. Confirm CPU
        # saturation with the same five-minute busy/steal sample; older hosts
        # lacking utilization telemetry retain the conservative load-only check.
        capacity_used = (cpu["busy_pct"] + cpu["steal_pct"]
                         if "busy_pct" in cpu and "steal_pct" in cpu else None)
        if cpu.get("load_per_cpu", 0) >= 1 and (capacity_used is None or capacity_used >= 85):
            found.append("cpu_overloaded")
        for key, threshold, code in (("steal_pct", 20, "cpu_capacity_limited"),
                                     ("busy_pct", 85, "cpu_busy")):
            if cpu.get(key, 0) >= threshold:
                found.append(code)
        if host.get("memory_available_pct", 0) < 10:
            found.append("memory_low")
        if host.get("disk_free_pct", 0) < 15:
            found.append("disk_low")
    if not fresh(backup, "at", now, 3 * 3600):
        found.append("backup_stale")
    if not fresh(backup, "restored_at", now, 48 * 3600):
        found.append("restore_check_stale")
    return sorted(found)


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
    host = read_json(s3, bucket, "status/host.json")
    backup = read_json(s3, bucket, "status/backup.json")
    previous = read_json(s3, bucket, "monitor/state.json")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(probe, URLS))
    current = issues(host, backup, results, now)
    updated, notify = transition(previous, current, now)
    if notify:
        sns = boto3.client("sns", config=SDK_CONFIG)
        sns.publish(TopicArn=os.environ["ALERT_TOPIC"], Subject="Porturun 운영 경보" if updated["active"] else "Porturun 정상 복구",
                    Message=json.dumps({"service": "porturun", "issues": updated["active"], "at": now,
                                        "cpu": cpu_metrics(host)}, ensure_ascii=False))
    s3.put_object(Bucket=bucket, Key="monitor/state.json", Body=json.dumps(updated).encode(),
                  ContentType="application/json", ServerSideEncryption="AES256")
    print(json.dumps({"issue_count": len(current), "notified": notify}))
    return {"issue_count": len(current), "notified": notify}
