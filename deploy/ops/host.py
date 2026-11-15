"""Root-only host backup and numeric heartbeat. Never log secrets or exception messages."""

import argparse
import fcntl
import json
import os
import re
import signal
import selectors
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path
from datetime import datetime
from contextlib import contextmanager

import boto3
from botocore.config import Config

from seal import digest, encrypt


def run(*args, **kwargs):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=kwargs.pop("timeout", 300), **kwargs).stdout


def containers(project):
    ids = run("docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}").decode().split()
    return json.loads(run("docker", "inspect", *ids)) if ids else []


def service(items, name):
    matches = [item for item in items if item["Config"]["Labels"].get("com.docker.compose.service") == name]
    if len(matches) != 1:
        raise RuntimeError("Service not unique")
    return matches[0]


def running(item):
    state = item["State"]
    return state["Running"] and state.get("Health", {}).get("Status", "healthy") == "healthy"


def worker_progress(item):
    # Created is immutable across restarts; restart loops cannot renew startup grace.
    created = int(datetime.fromisoformat(item["Created"].replace("Z", "+00:00")).timestamp())
    stamp = 0
    if running(item):
        try:
            value = json.loads(run("docker", "exec", "--user", "app", item["Id"],
                                   "python", "-m", "config.worker_progress", timeout=5))
            candidate = value.get("completed_at")
            if type(candidate) in (int, float) and 0 < candidate < float("inf"):
                stamp = candidate
        except (subprocess.SubprocessError, ValueError, AttributeError):
            # Missing file, blocked docker exec and malformed data remain failures,
            # without preventing host/resource/other-worker checks from uploading.
            pass
    return {"completed_at": stamp, "created_at": created}


def operations_health(item):
    """One Django startup; the in-container deadline also kills timed-out probes."""
    started = time.monotonic()
    result = {"admin_security": {}, "billing_health": {}, "status": "unavailable"}
    if not running(item):
        return result
    try:
        value = json.loads(run("docker", "exec", "--user", "app", item["Id"],
                              "timeout", "--signal=TERM", "--kill-after=5s", "55s",
                              "python", "manage.py", "operations_health_check", timeout=65))
        if not isinstance(value, dict) or value.get("policy") != "operations-health-v1":
            raise ValueError("Invalid operations policy")
        security = value.get("admin_security")
        security_keys = ("active_staff", "mfa_ready", "emergency_ready", "failed_alerts", "overdue_alerts")
        if isinstance(security, dict) and all(type(security.get(k)) is int and security[k] >= 0 for k in security_keys) and type(security.get("alerts_configured")) is bool:
            result["admin_security"] = {k: security[k] for k in (*security_keys, "alerts_configured")}
        billing = value.get("billing_health")
        billing_keys = ("review_wallets", "review_orders", "review_refunds", "old_confirming_orders",
                        "old_pending_refunds", "old_manual_refunds", "overdue_order_checks",
                        "overdue_refund_checks", "old_webhooks")
        if isinstance(billing, dict) and billing.get("policy") == "billing-health-v1" and all(type(billing.get(k)) is int and billing[k] >= 0 for k in billing_keys):
            result["billing_health"] = {"policy": "billing-health-v1", **{k: billing[k] for k in billing_keys}}
        result["status"] = "ok" if result["admin_security"] and result["billing_health"] else "invalid"
    except subprocess.TimeoutExpired:
        result["status"] = "timeout"
    except subprocess.CalledProcessError as error:
        result["status"] = "timeout" if error.returncode in (124, 137) else "error"
    except (subprocess.SubprocessError, ValueError, AttributeError, TypeError):
        result["status"] = "invalid"
    result["duration_ms"] = round((time.monotonic() - started) * 1000)
    return result


def cpu_status(state_dir):
    """Five-minute CPU averages, with no blocking sample or identifying data."""
    values = [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    total, idle, steal = sum(values), values[3] + values[4], values[7]
    now = int(time.time())
    sample = {"at": now, "total": total, "idle": idle, "steal": steal}
    path = Path(state_dir) / "cpu.json"
    try:
        prior = json.loads(path.read_text())
    except (OSError, ValueError):
        prior = {}
    if not isinstance(prior, dict) or not all(type(prior.get(k)) is int and prior[k] >= 0 for k in ("at", "total", "idle", "steal")):
        prior = {}
    result = {"load_per_cpu": round(os.getloadavg()[1] / (os.cpu_count() or 1), 2)}
    elapsed = total - prior.get("total", total)
    if elapsed > 0 and 0 < now - prior.get("at", now) <= 15 * 60:
        result["steal_pct"] = round(max(0, steal - prior["steal"]) * 100 / elapsed, 1)
        result["busy_pct"] = round(max(0, elapsed - (idle - prior["idle"]) - (steal - prior["steal"])) * 100 / elapsed, 1)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(sample))
    temporary.replace(path)
    return result


def s3_client(region):
    return boto3.client("s3", region_name=region,
                        config=Config(connect_timeout=5, read_timeout=60,
                                      retries={"max_attempts": 3, "mode": "standard"}))


def put_json(client, bucket, key, value):
    client.put_object(Bucket=bucket, Key=key, Body=json.dumps(value).encode(),
                      ContentType="application/json", ServerSideEncryption="AES256")


def validate_config(config):
    for name in ("env_file", "public_key", "state_dir"):
        if not Path(config[name]).is_absolute():
            raise ValueError("Paths must be absolute")
    if not re.fullmatch(r"[a-z0-9-]+", config["project"]):
        raise ValueError("Invalid project")
    if not re.fullmatch(r"[a-z0-9.-]+", config["bucket"]):
        raise ValueError("Invalid bucket")
    if Path(config["env_file"]).stat().st_mode & 0o077:
        raise ValueError("Production environment must be private")


def postgres(config):
    item = service(containers(config["project"]), "postgres")
    if not running(item):
        raise RuntimeError("Postgres unavailable")
    # Never source production.env in a shell. The bounded client reads its
    # database password from Docker metadata without logging it.
    return item["Id"]


@contextmanager
def backup_capacity(config):
    """Borrow collector CPU without interrupting its lease or restarting its store."""
    base = containers(config["project"])
    slot = run("docker", "exec", service(base, "caddy")["Id"],
               "cat", "/data/active-slot").decode().strip()
    if slot not in ("blue", "green"):
        raise RuntimeError("Invalid active slot")
    collectors = [item for item in containers(config["project"] + "-" + slot)
                  if item["Config"]["Labels"].get("com.docker.compose.service") == "advertiser-collector"
                  and item["State"]["Running"]]
    if len(collectors) > 1:
        raise RuntimeError("Collector not unique")
    item = collectors[0] if collectors else None
    original = item["HostConfig"]["NanoCpus"] if item else 0
    changed = item is not None and (not original or original > 50_000_000)
    try:
        if changed:
            run("docker", "update", "--cpus", "0.05", item["Id"], timeout=20)
        yield
    finally:
        if changed:
            # The deployment lock spans this context. Still preserve an explicit
            # operator adjustment rather than overwriting a concurrently changed cap.
            current = json.loads(run("docker", "inspect", item["Id"], timeout=20))[0]
            if current["HostConfig"]["NanoCpus"] == 50_000_000:
                run("docker", "update", "--cpus", str(original / 1_000_000_000),
                    item["Id"], timeout=20)


def copy_dump(process, target, *, rate=1024 * 1024, timeout=1800):
    """Backpressure COPY on the database too, with a bounded read deadline."""
    started = time.monotonic()
    copied = 0
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            remaining = started + timeout - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise subprocess.TimeoutExpired("pg_dump", timeout)
            chunk = os.read(process.stdout.fileno(), 64 * 1024)
            if not chunk:
                break
            target.write(chunk)
            copied += len(chunk)
            delay = started + copied / rate - time.monotonic()
            if delay > 0:
                time.sleep(min(delay, remaining))
    returncode = process.wait(timeout=max(0.01, started + timeout - time.monotonic()))
    if returncode:
        raise subprocess.CalledProcessError(returncode, "pg_dump")


def dump_database(pg, destination):
    """Bound the dump client separately from the production database server."""
    item = json.loads(run("docker", "inspect", pg))[0]
    environment = dict(value.split("=", 1) for value in item["Config"]["Env"])
    password = environment.get("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("Database password unavailable")
    name = "porturun-backup-client-" + os.urandom(8).hex()
    process = None
    try:
        with destination.open("xb") as target, tempfile.TemporaryFile() as errors:
            os.chmod(destination, 0o600)
            process = subprocess.Popen([
                "docker", "run", "--rm", "--pull", "never", "--name", name,
                "--label", "porturun.backup-client=true", "--network", "container:" + pg,
                "--cpus", "0.10", "--memory", "256m", "--pids-limit", "64",
                "--read-only", "--user", "postgres", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "-e", "PGPASSWORD", item["Image"],
                "pg_dump", "-h", "127.0.0.1", "-U", "porturun", "-d", "porturun",
                "-Fc", "--compress=lz4:1",
            ], env={**os.environ, "PGPASSWORD": password}, stdout=subprocess.PIPE, stderr=errors)
            copy_dump(process, target)
    finally:
        # A timed-out Docker CLI does not stop its container automatically.
        subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=20, check=False)
        if process:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=20)
            process.stdout.close()


def restore_check(dump):
    """Import into a disposable DB without published ports or network access."""
    name = "porturun-restore-" + os.urandom(8).hex()
    try:
        run("docker", "run", "-d", "--name", name, "--network", "none", "--memory", "512m",
            "--cpus", "0.15", "--cpu-shares", "128",
            "--label", "porturun.restore-test=true", "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
            "postgres:17")
        for _ in range(45):
            # The image's initialization server accepts only Unix sockets. Wait
            # for TCP so createuser cannot race its shutdown and final startup.
            ready = subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Restore database not ready")
        run("docker", "exec", name, "createuser", "-U", "postgres", "porturun")
        run("docker", "exec", name, "createdb", "-U", "postgres", "-O", "porturun", "porturun")
        with open(dump, "rb") as source:
            run("docker", "exec", "-i", name, "pg_restore", "-U", "postgres", "-d", "porturun",
                "--exit-on-error", stdin=source, timeout=1800)
        count = int(run("docker", "exec", name, "psql", "-U", "postgres", "-d", "porturun",
                        "-Atc", "SELECT count(*) FROM django_migrations;").decode().strip())
        if count < 1:
            raise RuntimeError("Empty restored database")
    finally:
        # These volumes belong exclusively to this disposable restore container.
        subprocess.run(["docker", "rm", "-fv", name], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=60, check=False)


def backup(config, client, now=None):
    now = int(time.time()) if now is None else now
    state_dir = Path(config["state_dir"])
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    status_file = state_dir / "backup.json"
    prior = json.loads(status_file.read_text()) if status_file.exists() else {}
    with open(config["env_file"] + ".lock", "a") as lock:
        if os.geteuid() == 0:
            owner = Path(config["env_file"]).stat()
            os.fchown(lock.fileno(), owner.st_uid, owner.st_gid)
            os.fchmod(lock.fileno(), 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("backup_skipped_deployment_lock")
            return
        pg = postgres(config)
        with backup_capacity(config), tempfile.TemporaryDirectory(prefix="backup-", dir=state_dir) as directory:
            work = Path(directory)
            size = int(run("docker", "exec", pg, "psql", "-U", "porturun", "-d", "porturun", "-Atc",
                           "SELECT pg_database_size(current_database());").decode().strip())
            if shutil.disk_usage(work).free < max(1024 ** 3, size * 4):
                raise RuntimeError("Insufficient backup space")
            dump = work / "database.dump"
            dump_database(pg, dump)
            with dump.open("rb") as source:
                run("docker", "exec", "-i", pg, "pg_restore", "--list", stdin=source)
            restored_at = prior.get("restored_at", 0)
            if now - restored_at >= 20 * 3600:
                restore_check(dump)
                restored_at = now
            env_digest = digest(config["env_file"])
            manifest = {"format": 1, "created_at": now, "database_sha256": digest(dump),
                        "environment_sha256": env_digest}
            (work / "manifest.json").write_text(json.dumps(manifest))
            archive = work / "recovery.tar"
            with tarfile.open(archive, "w") as bundle:
                for source, name in ((dump, "database.dump"),
                                     (Path(config["env_file"]), "production.env"),
                                     (work / "manifest.json", "manifest.json")):
                    bundle.add(source, arcname=name, recursive=False)
            if digest(config["env_file"]) != env_digest:
                raise RuntimeError("Environment changed during backup")
            encrypted = work / "recovery.sealed"
            encrypt(archive, encrypted, config["public_key"], config.get("recovery_key_arn", ""))
            checksum = digest(encrypted)
            stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now))
            key = f"backups/hourly/{stamp}-{os.urandom(4).hex()}.sealed"
            client.upload_file(str(encrypted), config["bucket"], key,
                               ExtraArgs={"ServerSideEncryption": "AES256", "Metadata": {"sha256": checksum}})
            downloaded = work / "downloaded.sealed"
            client.download_file(config["bucket"], key, str(downloaded))
            if digest(downloaded) != checksum:
                raise RuntimeError("Remote backup mismatch")
            # Keep daily and weekly copies independently of the short hourly retention.
            if not prior.get("daily_at") or time.gmtime(prior["daily_at"])[:3] != time.gmtime(now)[:3]:
                client.copy_object(Bucket=config["bucket"], Key=f"backups/daily/{stamp}.sealed",
                                   CopySource={"Bucket": config["bucket"], "Key": key}, ServerSideEncryption="AES256")
                prior["daily_at"] = now
            if now - prior.get("weekly_at", 0) >= 7 * 86400:
                client.copy_object(Bucket=config["bucket"], Key=f"backups/weekly/{stamp}.sealed",
                                   CopySource={"Bucket": config["bucket"], "Key": key}, ServerSideEncryption="AES256")
                prior["weekly_at"] = now
            status = {"at": now, "restored_at": restored_at, "key": key, "sha256": checksum,
                      "daily_at": prior["daily_at"], "weekly_at": prior["weekly_at"]}
            put_json(client, config["bucket"], "status/backup.json", status)
            temporary = status_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(status))
            temporary.replace(status_file)
            print("backup_uploaded_and_verified")


def heartbeat(config, client):
    base = containers(config["project"])
    caddy = service(base, "caddy")
    slot = run("docker", "exec", caddy["Id"], "cat", "/data/active-slot").decode().strip()
    if slot not in ("blue", "green"):
        raise RuntimeError("Invalid active slot")
    apps = containers(config["project"] + "-" + slot)
    checks = {name: running(service(base, name)) for name in ("postgres", "redis", "caddy")}
    checks.update({name: running(service(apps, name)) for name in
                   ("django", "next", "gateway", "youtube-worker", "matching-worker")})
    progress = {name: worker_progress(service(apps, name)) for name in
                ("youtube-worker", "matching-worker")}
    memory = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
    disk = shutil.disk_usage(config["state_dir"])
    health = operations_health(service(apps, "django"))
    put_json(client, config["bucket"], "status/host.json", {
        "at": int(time.time()), "services": checks, "worker_progress": progress,
        "admin_security": health["admin_security"],
        "billing_health": health["billing_health"],
        "operations_probe": {k: health[k] for k in ("status", "duration_ms") if k in health},
        "cpu": cpu_status(config["state_dir"]),
        "memory_available_pct": round(int(memory["MemAvailable"].split()[0]) * 100 /
                                      int(memory["MemTotal"].split()[0]), 1),
        "disk_free_pct": round(disk.free * 100 / disk.total, 1),
    })
    print("heartbeat_uploaded")


def main():
    os.umask(0o077)
    # Let container/resource cleanup run when systemd stops this oneshot service.
    def terminate(*_):
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, terminate)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("backup", "heartbeat"))
    parser.add_argument("--config", default="/etc/porturun/operations.json")
    arguments = parser.parse_args()
    try:
        config = json.loads(Path(arguments.config).read_text())
        validate_config(config)
        client = s3_client(config["region"])
        {"backup": backup, "heartbeat": heartbeat}[arguments.action](config, client)
    except Exception:
        # Subprocess/SDK messages may contain credentials, SQL, URLs or response bodies.
        print(f"{arguments.action}_failed", flush=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
