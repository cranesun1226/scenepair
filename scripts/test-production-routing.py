"""Exercise actual Bash recovery functions in conditional contexts, without Docker/DB."""

import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

PRODUCTION = Path(__file__).with_name("production")
FUNCTIONS = (
    "require_auth_compatible_slot",
    "active_slot",
    "deploy",
    "select_slot",
    "contract_preflight",
    "require_compatible_slot",
    "protected_slot",
    "require_protected_slot",
    "require_collector_image",
    "old_worker_name",
    "publish_route",
    "write_route",
    "container_present",
    "stop_container_if_present",
    "stop_slot_workers",
    "drain_slot_http",
    "bootstrap_read_only",
    "write_maintenance",
    "fail_closed_recovery",
    "reload_caddy",
    "public_check",
    "rollback_on_error",
)

MOCKS = r"""
scripts/time-step() { shift; "$@"; }
DEPLOY_PROJECT=synthetic
base=(synthetic_base)
old_slot=blue
new_slot=green
old_upstream=gateway-blue
old_route_mode=restricted
cutover_started=1
old_workers_stopped=1
legacy_app_stopped=0
synthetic_fail() {
    [[ "$FAIL_POINT" = "$1" ]] || return 1
    if [[ "$FAIL_ONCE" = 1 ]]; then
        [[ ! -f "$CASE_ROOT/failed" ]] || return 1
        touch "$CASE_ROOT/failed"
    fi
    return 0
}
synthetic_base() {
    printf 'base %s\n' "$*" >> "$CASE_ROOT/trace"
    if [[ "$*" = *accounts_emailidentity* ]]; then
        synthetic_fail auth_state && return 42
        if [[ "$*" = *to_regclass* ]]; then printf 't\n';
        elif [[ "${AUTH_REQUIRED:-0}" = 1 ]]; then printf 't\n'; else printf 'f\n'; fi
        return 0
    fi
    if [[ "$*" = 'exec -T caddy cat /data/active-slot' ]]; then
        synthetic_fail slot_read && return 42
        [[ "$SLOT_RECORD" != missing ]] || return 1
        printf '%s\n' "$SLOT_RECORD"
        return 0
    fi
    if [[ "$*" = 'exec -T caddy ls -1A /data' ]]; then
        synthetic_fail slot_directory && return 42
        [[ "$SLOT_RECORD" = missing ]] || printf 'active-slot\n'
        return 0
    fi
    if [[ "$1" = ps ]]; then
        synthetic_fail ps && return 42
        [[ "$CADDY_RUNNING" != 1 ]] || printf 'caddy\n'
        return 0
    fi
    if [[ "$*" = *route.caddy.tmp* ]]; then
        if [[ "$REAL_FILESYSTEM" = 1 ]]; then
            local command="${@: -1}"
            sh -c "${command//\/data/$CASE_ROOT}"
            return $?
        fi
        cat > "$CASE_ROOT/route-request"
        synthetic_fail route && return 42
        cp "$CASE_ROOT/route-request" "$CASE_ROOT/published-route"
        return 0
    fi
    if [[ "$*" = *advertiser-route-mode.tmp* ]]; then
        if [[ "$REAL_FILESYSTEM" = 1 ]]; then
            local command="${@: -1}"
            sh -c "${command//\/data/$CASE_ROOT}"
            return $?
        fi
        cat > "$CASE_ROOT/mode-request"
        synthetic_fail mode && return 42
        cp "$CASE_ROOT/mode-request" "$CASE_ROOT/published-mode"
        return 0
    fi
    if [[ "$*" = *'caddy validate'* ]]; then
        synthetic_fail validate && return 42
        return 0
    fi
    if [[ "$*" = *'caddy reload'* ]]; then
        synthetic_fail reload && return 42
        return 0
    fi
    return 1
}
docker() {
    printf 'docker %s\n' "$*" >> "$CASE_ROOT/trace"
    if [[ "$1" = volume && "$2" = create ]]; then
        [[ "$3" != synthetic-video-reviews ]] || { synthetic_fail review_volume && return 42; }
        [[ "$3" != synthetic-advertiser-research ]] || { synthetic_fail research_volume && return 42; }
        return 0
    fi
    if [[ "$1" = exec ]]; then
        if [[ "$*" = *'environ.Env().bool'* ]]; then
            synthetic_fail auth_probe && return 42
            if [[ "${AUTH_ENABLED:-0}" = 1 ]]; then printf 'enabled\n'; else printf 'disabled\n'; fi
        elif [[ "$*" = *'unified_auth_check --compatible'* ]]; then
            synthetic_fail auth_backend && return 42
            printf 'unified-auth-v1\n'
        elif [[ "$*" = *'check-auth-contract.mjs'* ]]; then
            synthetic_fail auth_frontend && return 42
            printf 'unified-auth-v1\n'
        elif [[ "$*" = *'advertiser_schema --compatible'* ]]; then
            synthetic_fail schema && return 42
            printf 'advertiser-compatible-v1\n'
        else printf '/synthetic-admin\n'; fi
        return 0
    fi
    if [[ "$1" = container && "$2" = ls ]]; then
        synthetic_fail list && return 42
        if [[ "$TOPOLOGY" = release ]]; then
            for slot in blue green; do
                for service in youtube-worker matching-worker advertiser-collector django gateway; do
                    [[ "$FAIL_POINT" != absent || "$service" != advertiser-collector ]] || continue
                    printf 'synthetic-%s-%s-1\n' "$slot" "$service"
                done
            done
        elif [[ "$TOPOLOGY" = legacy ]]; then
            for service in django youtube-worker matching-worker; do printf 'synthetic-%s-1\n' "$service"; done
        fi
        [[ "$CADDY_PRESENT" != 1 ]] || printf 'synthetic-caddy-1\n'
        return 0
    fi
    if [[ "$1" = inspect ]]; then
        if [[ "$*" = *State.Running* && "$*" = *synthetic-caddy-1* ]]; then
            synthetic_fail slot_inspect && return 42
            if [[ "$CADDY_RUNNING" = 1 ]]; then printf 'true\n'; else printf 'false\n'; fi
        elif [[ "$*" = *Config.Image* ]]; then printf 'porturun-django:synthetic\n'
        elif [[ "$*" = *State.Running* ]]; then
            [[ "$*" != *advertiser-collector* ]] || { synthetic_fail inspect && return 42; }
            if synthetic_fail still_running; then printf 'true\n'; else printf 'false\n'; fi
        else printf 'healthy\n'; fi
        return 0
    fi
    if [[ "$1" = stop ]]; then synthetic_fail stop && return 42; return 0; fi
    if [[ "$1" = start ]]; then return 0; fi
    return 1
}
official_protected() { [[ "$1" != legacy ]] || return 1; synthetic_fail official && return 42; return 0; }
require_official_schema() { synthetic_fail official_schema && return 42; return 0; }
restore_old_workers() { printf 'restore_old_workers\n' >> "$CASE_ROOT/trace"; }
stop_old_workers() { stop_slot_workers "$old_slot"; }
check_prerequisites() { printf 'check_prerequisites\n' >> "$CASE_ROOT/trace"; }
"""


def actual_functions():
    source = PRODUCTION.read_text()
    return "\n\n".join(
        re.search(
            rf"^{name}\(\) \{{\n.*?(?=^[a-z_]+\(\) \{{|\Z)",
            source,
            re.MULTILINE | re.DOTALL,
        ).group(0)
        for name in FUNCTIONS
    )


class RecoveryRoutingTests(unittest.TestCase):
    def test_public_check_uses_explicit_migration_origin_and_smoke_default(self):
        for project, origin, expected in (
            ("porturun-production", "203.0.113.7", "203.0.113.7"),
            ("porturun-production", "", ""),
            ("porturun-smoke-example", "", "127.0.0.1"),
        ):
            with self.subTest(project=project, origin=origin):
                result = subprocess.run(
                    [
                        "bash",
                        "-c",
                        actual_functions()
                        + r"""
set -euo pipefail
RELEASE_TAG=synthetic
site_host=example.com
influencer_host=influencer.example.com
advertiser_host=advertiser.example.com
scripts/time-step() { printf '%s' "$CHECK_RESOLVE_IP"; }
public_check
""",
                    ],
                    env={
                        **os.environ,
                        "DEPLOY_PROJECT": project,
                        "CHECK_RESOLVE_IP": origin,
                    },
                    text=True,
                    capture_output=True,
                    check=True,
                )
                self.assertEqual(result.stdout, expected)

    def test_deploy_runs_each_gate_once_and_stops_before_backup_or_start_on_failure(
        self,
    ):
        setup = r"""
RELEASE_TAG=synthetic
base=(deployment_base)
deployment_base() {
    [[ "$*" != *advertiser-route-mode* ]] || printf 'protected\n'
    return 0
}
active_slot() { printf 'blue\n'; }
protected_slot() { return 0; }
select_slot() { release=(deployment_release); }
deployment_release() {
    printf 'release %s\n' "$*" >> "$CASE_ROOT/trace"
    if [[ "$*" = *"$FAIL_POINT"* && "$FAIL_POINT" != none ]]; then return 42; fi
    # End after observing the start boundary; no live route is changed.
    [[ "$*" != 'up -d --wait --wait-timeout 180 django next gateway' ]] || return 91
}
backup() { printf 'backup\n' >> "$CASE_ROOT/trace"; }
quiesce_legacy_writer() { :; }
deploy transition
"""
        for failed in (
            "review_volume",
            "nginx -t",
            "research_volume",
            "automation.collector.config",
            "release_check preflight",
            "release_check migrated",
            "none",
        ):
            with self.subTest(failed=failed):
                result, files = self.run_case(setup, failed)
                self.assertEqual(
                    result.returncode, 91 if failed == "none" else 42, result.stderr
                )
                trace = files["trace"]
                self.assertEqual(trace.count("gateway nginx -t"), 0 if failed == "review_volume" else 1)
                self.assertEqual(trace.count("docker volume create synthetic-video-reviews"), 1)
                if failed in ("review_volume", "nginx -t", "research_volume", "automation.collector.config", "release_check preflight"):
                    self.assertNotIn("backup\n", trace)
                    self.assertNotIn("advertiser_schema --migrate-stage", trace)
                else:
                    self.assertEqual(trace.count("-m automation.collector.config"), 1)
                    self.assertEqual(trace.count("release_check preflight"), 1)
                    self.assertEqual(trace.count("release_check migrated"), 1)
                    self.assertNotIn("unified_auth_check", trace)
                    self.assertNotIn("business_readiness_check", trace)
                if failed != "none":
                    self.assertNotIn("up -d --wait --wait-timeout 180", trace)

    def test_authentication_probe_uses_the_actual_legacy_container(self):
        result, files = self.run_case(
            "AUTH_ENABLED=1; require_auth_compatible_slot blue legacy"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("docker exec synthetic-django-1 python -c", files["trace"])

    def test_authentication_recovery_requires_both_slot_contracts(self):
        for requirement in ("AUTH_REQUIRED=1", "AUTH_ENABLED=1"):
            for failure in (
                "auth_backend",
                "auth_frontend",
                "auth_state",
                "auth_probe",
            ):
                with self.subTest(requirement=requirement, failure=failure):
                    result, _ = self.run_case(
                        requirement
                        + "; if require_auth_compatible_slot blue green; then exit 99; fi",
                        failure,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
        result, _ = self.run_case(
            "AUTH_REQUIRED=1; require_auth_compatible_slot blue green"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_authentication_incompatible_automatic_recovery_keeps_maintenance(self):
        result, files = self.run_case(
            "AUTH_ENABLED=1; set +e; (exit 7); rollback_on_error", "auth_backend"
        )
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(files["published-mode"], "maintenance\n")
        self.assertNotIn("docker start", files["trace"])

    def run_case(
        self,
        command,
        failure="none",
        once=False,
        running=True,
        filesystem=None,
        topology="release",
        slot_record="missing",
        caddy_present=True,
    ):
        with tempfile.TemporaryDirectory() as work:
            env = dict(
                os.environ,
                CASE_ROOT=work,
                FAIL_POINT=failure,
                FAIL_ONCE=str(int(once)),
                CADDY_RUNNING=str(int(running)),
                REAL_FILESYSTEM=str(int(filesystem is not None)),
                TOPOLOGY=topology,
                SLOT_RECORD=slot_record,
                CADDY_PRESENT=str(int(caddy_present)),
            )
            if filesystem and filesystem.endswith(".move"):
                binary = Path(work) / "bin"
                binary.mkdir()
                mv = binary / "mv"
                mv.write_text(
                    '#!/bin/sh\ncase "$2" in */"$FAIL_MV_DEST") exit 42;; esac\nexec /bin/mv "$@"\n'
                )
                mv.chmod(0o700)
                env.update(
                    PATH=str(binary) + os.pathsep + env["PATH"],
                    FAIL_MV_DEST=filesystem[:-5],
                )
            elif filesystem:
                (Path(work) / filesystem).mkdir()
            script = (
                "set -euo pipefail\n"
                + actual_functions()
                + "\n"
                + MOCKS
                + "\n"
                + command
            )
            result = subprocess.run(
                ["bash", "-c", script],
                env=env,
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
            files = {p.name: p.read_text() for p in Path(work).iterdir() if p.is_file()}
            return result, files

    def test_actual_temp_file_creation_failure_cannot_report_route_success(self):
        for running in (True, False):
            for target in (
                "route.caddy.tmp",
                "advertiser-route-mode.tmp",
                "route.caddy.move",
                "advertiser-route-mode.move",
            ):
                with self.subTest(running=running, target=target):
                    result, files = self.run_case(
                        "if write_route gateway-blue restricted; then exit 99; fi",
                        running=running,
                        filesystem=target,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertNotIn("advertiser-route-mode", files)
                    if target.endswith(".tmp"):
                        self.assertTrue(result.stderr)

    def test_route_and_mode_failures_propagate_inside_if_running_and_stopped(self):
        for running in (True, False):
            for point in ("route", "mode", "ps"):
                with self.subTest(running=running, point=point):
                    result, files = self.run_case(
                        "if write_route gateway-blue restricted; then exit 99; fi",
                        point,
                        running=running,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertNotIn("published-mode", files)
                    if point == "route":
                        self.assertNotIn("mode-request", files)
                    self.assertNotIn("caddy reload", files.get("trace", ""))

    def test_route_success_has_matching_mode(self):
        for running in (True, False):
            result, files = self.run_case(
                "write_route gateway-blue restricted", running=running
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(files["published-mode"], "restricted\n")
            self.assertIn("@recovery_api_read", files["published-route"])

    def test_historical_mode_alias_publishes_accurate_restricted_mode(self):
        result, files = self.run_case("write_route gateway-blue read-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(files["published-mode"], "restricted\n")

    def test_maintenance_failures_propagate_in_condition(self):
        for point in ("route", "mode", "ps", "validate", "reload"):
            with self.subTest(point=point):
                result, files = self.run_case(
                    "if write_maintenance; then exit 99; fi", point
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                if point == "validate":
                    self.assertNotIn("caddy reload", files["trace"])
                if point in ("route", "mode", "ps"):
                    self.assertNotIn("caddy validate", files["trace"])

    def test_reload_validation_failure_does_not_reload(self):
        result, files = self.run_case("if reload_caddy; then exit 99; fi", "validate")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("caddy reload", files["trace"])

    def test_recovery_transient_route_and_mode_failure_installs_maintenance_without_restart(
        self,
    ):
        for point in ("route", "mode", "validate", "reload", "ps"):
            with self.subTest(point=point):
                result, files = self.run_case(
                    "set +e; (exit 7); rollback_on_error", point, once=True
                )
                self.assertEqual(result.returncode, 7, result.stderr)
                self.assertEqual(files["published-mode"], "maintenance\n")
                self.assertIn(
                    'respond "서비스 업데이트 중입니다.', files["published-route"]
                )
                self.assertNotIn("docker start ", files["trace"])
                self.assertNotIn("restore_old_workers", files["trace"])
                for slot in ("blue", "green"):
                    for worker in (
                        "youtube-worker",
                        "matching-worker",
                        "advertiser-collector",
                    ):
                        self.assertIn(
                            f"docker stop synthetic-{slot}-{worker}-1", files["trace"]
                        )

    def test_persistent_route_mode_and_reload_errors_stop_ingress_and_backends(self):
        for point in ("route", "mode", "validate", "reload", "ps"):
            with self.subTest(point=point):
                result, files = self.run_case(
                    "set +e; (exit 7); rollback_on_error", point
                )
                self.assertEqual(result.returncode, 7, result.stderr)
                self.assertIn("docker stop synthetic-caddy-1", files["trace"])
                for slot in ("blue", "green"):
                    self.assertIn(
                        f"docker stop synthetic-{slot}-django-1", files["trace"]
                    )
                self.assertNotIn("docker start ", files["trace"])
                self.assertNotIn("restore_old_workers", files["trace"])

    def test_worker_stop_failure_attempts_all_workers(self):
        result, files = self.run_case(
            "if stop_slot_workers blue; then exit 99; fi", "stop"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for worker in ("youtube-worker", "matching-worker", "advertiser-collector"):
            self.assertIn(f"docker stop synthetic-blue-{worker}-1", files["trace"])

    def test_failed_backend_stop_does_not_restart_it(self):
        result, files = self.run_case(
            "if drain_slot_http blue; then exit 99; fi", "stop"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("docker start ", files["trace"])

    def test_lookup_and_verification_failures_never_certify_worker_quiescence(self):
        for point in ("list", "inspect", "still_running"):
            for command in (
                "stop_slot_workers blue",
                "drain_slot_http blue",
                "bootstrap_read_only",
            ):
                with self.subTest(point=point, command=command):
                    result, files = self.run_case(
                        f"if {command}; then exit 99; fi", point
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertNotIn("docker start ", files["trace"])
                    if point != "list":
                        self.assertIn(
                            "docker stop synthetic-blue-advertiser-collector-1",
                            files["trace"],
                        )

    def test_successful_inventory_proves_absence_without_swallowing_control_errors(
        self,
    ):
        result, files = self.run_case("stop_slot_workers blue", "absent")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(
            "docker stop synthetic-blue-advertiser-collector-1", files["trace"]
        )
        self.assertIn("docker stop synthetic-blue-youtube-worker-1", files["trace"])

    def test_unknown_writer_state_stops_backends_even_when_maintenance_succeeds(self):
        for point in ("list", "inspect", "still_running", "stop"):
            with self.subTest(point=point):
                result, files = self.run_case(
                    "if fail_closed_recovery; then exit 99; fi", point
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(files["published-mode"], "maintenance\n")
                for slot in ("blue", "green"):
                    self.assertIn(
                        f"docker stop synthetic-{slot}-django-1", files["trace"]
                    )
                self.assertNotIn("docker start ", files["trace"])

    def test_drain_rechecks_every_writer_before_backend_restart(self):
        result, files = self.run_case("drain_slot_http blue")
        self.assertEqual(result.returncode, 0, result.stderr)
        trace = files["trace"]
        last_worker = trace.index(
            "docker inspect -f {{.State.Running}} synthetic-blue-advertiser-collector-1"
        )
        self.assertLess(
            last_worker, trace.index("docker start synthetic-blue-django-1")
        )

    def test_unreadable_active_slot_with_release_topology_aborts_before_deploy_mutation(
        self,
    ):
        for running, present in ((True, True), (False, True), (False, False)):
            for bootstrap in ("", "--bootstrap-restricted"):
                with self.subTest(
                    running=running, present=present, bootstrap=bootstrap
                ):
                    result, files = self.run_case(
                        f"if deploy transition {bootstrap}; then exit 99; fi",
                        "slot_read",
                        running=running,
                        caddy_present=present,
                        slot_record="blue",
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    trace = files["trace"]
                    self.assertNotIn("base up", trace)
                    self.assertNotIn("docker compose", trace)
                    self.assertNotIn("docker stop", trace)
                    self.assertNotIn("docker start", trace)

    def test_missing_slot_file_with_any_existing_release_topology_is_unknown(self):
        result, files = self.run_case("if active_slot; then exit 99; fi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("caddy ls", files["trace"])

    def test_valid_active_slot_record_is_preserved_and_invalid_record_rejected(self):
        for record in ("blue", "green", "legacy"):
            result, _ = self.run_case("active_slot", slot_record=record)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, record + "\n")
        for record in ("", "corrupt", "blue\ngreen"):
            result, _ = self.run_case(
                "if active_slot; then exit 99; fi", slot_record=record
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "")

    def test_verified_fresh_and_legacy_topology_keep_initial_bootstrap(self):
        for topology in ("fresh", "legacy"):
            for running, present in ((True, True), (False, True), (False, False)):
                with self.subTest(topology=topology, running=running, present=present):
                    result, _ = self.run_case(
                        "active_slot",
                        topology=topology,
                        running=running,
                        caddy_present=present,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "legacy\n")
        result, files = self.run_case(
            "if deploy transition; then exit 99; fi", topology="legacy"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("base up", files["trace"])

    def test_fresh_topology_control_errors_and_unreadable_existing_file_fail_closed(
        self,
    ):
        for point in ("list", "slot_inspect", "slot_directory", "slot_read"):
            with self.subTest(point=point):
                result, files = self.run_case(
                    "if deploy transition; then exit 99; fi",
                    point,
                    topology="fresh",
                    slot_record="blue" if point == "slot_read" else "missing",
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("base up", files["trace"])
                self.assertNotIn("docker compose", files["trace"])

    def test_contract_preflight_schema_or_inventory_error_propagates_inside_condition(
        self,
    ):
        for point in ("schema", "official", "official_schema", "list"):
            result, files = self.run_case(
                "if contract_preflight; then exit 99; fi", point
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            if point == "schema":
                self.assertNotIn("docker inspect", files["trace"])

    def test_official_floor_rejects_unprotected_slot_before_route_or_build(self):
        for command in (
            "if write_route gateway-blue protected; then exit 99; fi",
            "if deploy transition; then exit 99; fi",
        ):
            result, files = self.run_case(command, "official", slot_record="blue")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("published-route", files)
            self.assertNotIn("base up", files.get("trace", ""))
            self.assertNotIn("docker compose", files.get("trace", ""))
            self.assertNotIn("docker stop", files.get("trace", ""))

    def test_protected_predicate_requires_official_capability(self):
        for official, expected in ((0, 0), (1, 1)):
            command = (
                f"official_protected() {{ return {official}; }}; protected_slot blue"
            )
            result, _ = self.run_case(command)
            self.assertEqual(result.returncode, expected, result.stderr)

    def test_bootstrap_stops_both_slot_workers_before_http_drain(self):
        result, files = self.run_case("bootstrap_read_only")
        self.assertEqual(result.returncode, 0, result.stderr)
        trace = files["trace"]
        drain = trace.index("docker stop synthetic-blue-django-1")
        for slot in ("blue", "green"):
            for worker in ("youtube-worker", "matching-worker", "advertiser-collector"):
                self.assertLess(
                    trace.index(f"docker stop synthetic-{slot}-{worker}-1"), drain
                )

    def test_failure_restore_checks_worker_and_optional_collector_images_before_any_start(
        self,
    ):
        restore = re.search(
            r"^restore_old_workers\(\) \{\n.*?(?=^[a-z_]+\(\) \{)",
            PRODUCTION.read_text(),
            re.MULTILINE | re.DOTALL,
        ).group(0)
        mocks = r"""
docker() {
    printf 'docker %s\n' "$*" >> "$CASE_ROOT/trace"
    if [[ "$1" = exec ]]; then
        case "$*" in
            *'--compatible'*) printf 'advertiser-compatible-v1\n' ;;
            *'--enabled'*) printf 'enabled\n' ;;
            *'--policy'*) printf '2\n' ;;
        esac
        return 0
    fi
    if [[ "$1" = container ]]; then
        synthetic_fail inventory && return 42
        printf 'synthetic-blue-advertiser-collector-1\n'
        return 0
    fi
    if [[ "$1" = inspect ]]; then
        if [[ "$*" = *advertiser-collector* ]]; then
            if synthetic_fail collector_image; then printf 'porturun-advertiser:wrong\n'
            else printf 'porturun-advertiser:%040d\n' 1; fi
        elif [[ "$*" = *matching-worker* ]] && synthetic_fail worker_image; then
            printf 'porturun-django:wrong\n'
        else printf 'porturun-django:%040d\n' 1; fi
        return 0
    fi
    if [[ "$1" = run ]]; then
        synthetic_fail pending_batch && return 42
        return 0
    fi
    [[ "$1" = start ]]
}
"""
        for point in (
            "none",
            "worker_image",
            "collector_image",
            "inventory",
            "pending_batch",
        ):
            result, files = self.run_case(
                restore + mocks + "\nrestore_old_workers", point
            )
            if point == "none":
                self.assertEqual(result.returncode, 0, result.stderr)
                for worker in (
                    "youtube-worker",
                    "matching-worker",
                    "advertiser-collector",
                ):
                    self.assertIn(
                        f"docker start synthetic-blue-{worker}-1", files["trace"]
                    )
            else:
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("docker start", files["trace"])


class CollectorResumeProtocolTests(unittest.TestCase):
    def test_previous_collector_cannot_replay_pending_batch_or_response(self):
        code = re.search(
            r"import pathlib,sqlite3\n.*?(?=\n' \|\| return 1)",
            PRODUCTION.read_text(),
            re.DOTALL,
        ).group(0)
        for protocol, pending in (
            (1, "batch"),
            (1, "staged"),
            (1, "started"),
            (1, "none"),
            (2, "batch"),
            (2, "staged"),
            (2, "started"),
            (2, "full_fields"),
            (3, "full_fields"),
            (3, "expanded_sources"),
            (4, "expanded_sources"),
        ):
            with (
                self.subTest(protocol=protocol, pending=pending),
                tempfile.TemporaryDirectory() as directory,
            ):
                path = Path(directory) / "jobs.sqlite3"
                with sqlite3.connect(path) as db:
                    db.execute("CREATE TABLE llm_batch_groups (payload TEXT)")
                    db.execute("CREATE TABLE automatic_cache (key TEXT, expires TEXT)")
                    db.execute("CREATE TABLE llm_calls (payload TEXT)")
                    if pending == "batch":
                        db.execute("INSERT INTO llm_batch_groups VALUES ('{}')")
                    elif pending == "staged":
                        db.execute(
                            "INSERT INTO automatic_cache VALUES ('llm-outcome:fingerprint','2999-01-01')"
                        )
                    elif pending == "started":
                        db.execute(
                            "INSERT INTO llm_calls VALUES (?)",
                            ('{"status":"STARTED"}',),
                        )
                    elif pending == "full_fields":
                        db.execute(
                            "INSERT INTO automatic_cache VALUES ('collector-protocol:v3','2999-01-01')"
                        )
                    elif pending == "expanded_sources":
                        db.execute(
                            "INSERT INTO automatic_cache VALUES ('collector-protocol:v4','2999-01-01')"
                        )
                module = types.ModuleType("automation.collector.server_worker")
                module.capabilities = lambda protocol=protocol: {
                    "analysis_protocol_version": protocol
                }
                with (
                    patch.dict(sys.modules, {module.__name__: module}),
                    patch("pathlib.Path", return_value=path),
                ):
                    if (
                        protocol == 1
                        and pending != "none"
                        or protocol < 3
                        and pending == "full_fields"
                        or protocol < 4
                        and pending == "expanded_sources"
                    ):
                        with self.assertRaises(SystemExit):
                            exec(code, {})  # noqa: S102
                    else:
                        exec(code, {})  # noqa: S102


class DeploymentSmokeTests(unittest.TestCase):
    def test_single_deployment_restore_and_fail_fast(self):
        import runpy

        exercise = runpy.run_path(str(PRODUCTION.with_name("test-production")))[
            "exercise"
        ]
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as directory:
                workspace = Path(directory)
                env = {
                    "DEPLOY_ENV_FILE": str(workspace / "synthetic.env"),
                    "DEPLOY_PROJECT": "porturun-smoke-unit",
                }
                calls = []

                def run(
                    command, calls=calls, workspace=workspace, fail=fail, **options
                ):
                    calls.append(command)
                    if command[-1] == "deploy" and fail:
                        raise subprocess.CalledProcessError(42, command)
                    if command[-1] == "backup":
                        backup = workspace / "backups/current"
                        backup.mkdir(parents=True)
                        (backup / "COMPLETE").touch()
                        (backup / "database.dump").write_bytes(b"synthetic")
                    if "pg_restore" in command:
                        self.assertEqual(options["stdin"].read(), b"synthetic")

                if fail:
                    with self.assertRaises(subprocess.CalledProcessError):
                        exercise(workspace, env, None, run)
                    self.assertEqual(len(calls), 1)
                else:
                    exercise(workspace, env, None, run)
                    self.assertEqual(
                        sum(command[-1] == "deploy" for command in calls), 1
                    )
                    self.assertEqual(
                        sum("pg_restore" in command for command in calls), 1
                    )
                    self.assertFalse(any("rollback" in command for command in calls))

    def test_cleanup_keeps_the_isolated_network_and_runs_after_failure(self):
        import contextlib
        import io
        import runpy
        from unittest.mock import Mock

        main = runpy.run_path(str(PRODUCTION.with_name("test-production")))["main"]
        for failure in (False, True):
            exercise = Mock(
                side_effect=subprocess.CalledProcessError(42, ["synthetic"])
                if failure
                else None
            )
            evidence = Mock(finish=lambda status: status)
            with (
                self.subTest(failure=failure),
                patch.dict(
                    main.__globals__,
                    exercise=exercise,
                    CheckEvidence=Mock(return_value=evidence),
                ),
                patch.dict(
                    os.environ,
                    PORTURUN_TEST_LOCK_HELD="1",
                    PORTURUN_TEST_LOCK_SCOPE="global",
                ),
                patch("sys.argv", ["test-production"]),
                patch("subprocess.check_output", return_value=b"a" * 40),
                patch("subprocess.run", return_value=Mock(returncode=0)) as docker,
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(), 42 if failure else 0)
            self.assertEqual(docker.call_count, 3)
            for call in docker.call_args_list:
                env = call.kwargs["env"]
                self.assertTrue(env["DEPLOY_PROJECT"].startswith("porturun-smoke-"))
                self.assertEqual(
                    env["PRODUCTION_NETWORK"], env["DEPLOY_PROJECT"] + "_default"
                )
                self.assertIn("--volumes", call.args[0])

    def test_predecessor_is_the_supplied_source_and_rollbacks_run_twice(self):
        import io
        import runpy
        import tarfile

        exercise = runpy.run_path(str(PRODUCTION.with_name("test-production")))[
            "exercise"
        ]
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w"):
            pass
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            env = {
                "DEPLOY_ENV_FILE": str(workspace / "synthetic.env"),
                "DEPLOY_PROJECT": "porturun-smoke-unit",
                "RELEASE_TAG": "b" * 40,
            }
            calls = []

            def run(command, **options):
                calls.append((command, options))
                if command[-1] == "backup":
                    backup = workspace / "backups/current"
                    backup.mkdir(parents=True)
                    (backup / "COMPLETE").touch()
                    (backup / "database.dump").write_bytes(b"synthetic")

            with patch(
                "subprocess.check_output", return_value=archive.getvalue()
            ) as git:
                exercise(workspace, env, "a" * 40, run)
            git.assert_called_once_with(
                ["git", "archive", "a" * 40], cwd=exercise.__globals__["ROOT"]
            )
            self.assertEqual(calls[0][1]["env"]["RELEASE_TAG"], "a" * 40)
            self.assertEqual(
                calls[0][0][0], str(workspace / "previous/scripts/production")
            )
            self.assertEqual(sum("rollback" in command for command, _ in calls), 2)
            self.assertEqual(sum(command[-1] == "deploy" for command, _ in calls), 2)
            self.assertTrue(
                any(
                    "SMOKE_CHAT_ROLLBACK_STAGE=withdraw" in command
                    for command, _ in calls
                )
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
