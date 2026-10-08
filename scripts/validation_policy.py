"""Choose reproducible validation scope from the complete Git change set."""

import re
import subprocess
from pathlib import Path

from check_evidence import source_state

ROOT = Path(__file__).resolve().parent.parent


def git(root, *args):
    return (
        subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.DEVNULL)
        .decode()
        .strip()
    )


def comparison_base(root, supplied=None):
    if supplied:
        if not re.fullmatch(r"[0-9a-fA-F]{40}", supplied):
            raise ValueError("비교 기준은 전체 40자리 SHA여야 합니다.")
        return git(root, "rev-parse", "--verify", supplied + "^{commit}")
    try:
        base = git(root, "merge-base", "HEAD", "origin/main")
        if base != git(root, "rev-parse", "HEAD"):
            return base
    except subprocess.CalledProcessError:
        pass
    return git(root, "rev-parse", "HEAD^1")


def changed_paths(root, base):
    # Include staged/unstaged/deleted/renamed files, not just the last commit.
    data = subprocess.check_output(
        ["git", "diff", "--name-only", "--no-renames", "-z", base], cwd=root
    )
    data += subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=root
    )
    return sorted(set(data.decode().split("\0")) - {""})


def sensitive(path):
    testing = (
        Path(path).name.startswith("test_")
        or Path(path).name == "tests.py"
        or "/tests/" in path
    )
    parts = Path(path).parts
    if "migrations" in parts or Path(path).name in ("models.py", "settings.py"):
        return True
    if (
        path.startswith("ptr_django/")
        and not testing
        and (
            Path(path).name
            in (
                "admin.py",
                "admin_mixins.py",
                "admin_route.py",
                "middleware.py",
                "urls.py",
                "business_auth.py",
                "role_split.py",
            )
            or path
            in (
                "ptr_django/matching/workspace_api.py",
                "ptr_django/matching/middleware.py",
                "ptr_django/config/surfaces.py",
                "ptr_django/matching/views.py",
                "ptr_django/matching/api.py",
                "ptr_django/matching/inquiries.py",
                "ptr_django/matching/directory_admin.py",
                "ptr_django/matching/operations_admin.py",
            )
        )
    ):
        return True
    if path.startswith(
        (
            "ptr_django/accounts/",
            "ptr_django/billing/",
            "ptr_django/compliance/",
            "ptr_django/creators/",
        )
    ):
        return not testing
    if path.startswith(("deploy/product/", ".env", "scripts/production")) or path in (
        "scripts/smoke-runner.py",
        "scripts/test-production",
        "compose.release.yml",
        "compose.production.yml",
        "docker-compose.yml",
    ):
        return True
    if path.startswith("ptr_django/") and any(
        word in path
        for word in (
            "schema",
            "permission",
            "auth",
            "official_source",
            "advertiser_collection_check",
        )
    ):
        return not testing
    return path.startswith("ptr_nextjs/src/") and any(
        word in path
        for word in (
            "auth",
            "/api/",
            "middleware",
            "surface-host",
            "session",
            "csrf",
            "proxy",
            "payment",
        )
    )


# Inspect current and prior source as well as names: removing an access check is
# still a security change, and future modules need not be named "auth".
SECURITY_MARKERS = re.compile(
    r"\b(?:PermissionDenied|has_perm|is_authenticated|is_superuser|is_staff|"
    r"require_[a-z_]*(?:access|permission|verified|auth)[a-z_]*|"
    r"[A-Z_]*(?:SESSION|CSRF)_COOKIE[A-Z_]*)\b|request\.user|"
    r"(?i:csrf|session_cookie|entry_cookie)"
)


def source_security_boundary(root, base, paths):
    for name in paths:
        path = Path(name)
        if (
            not name.startswith("ptr_django/")
            or name.startswith("ptr_django/automation/collector/")
            or path.suffix != ".py"
            or path.name.startswith("test_")
            or path.name == "tests.py"
            or "tests" in path.parts
        ):
            continue
        current = root / path
        if current.is_file() and SECURITY_MARKERS.search(
            current.read_text(errors="replace")
        ):
            return True
        try:
            previous = git(root, "show", base + ":" + name)
        except subprocess.CalledProcessError:
            continue  # A new file has no previous source.
        if SECURITY_MARKERS.search(previous):
            return True
    return False


def choose(paths):
    if not paths or all(p.endswith(".md") for p in paths):
        return "docs", "none", "문서 변경"
    if any(sensitive(p) for p in paths):
        return "full", "full", "DB·인증·권한·금융·배포 호환성 경계 변경"
    code = [p for p in paths if not p.endswith(".md")]
    if all(p.startswith("ptr_django/automation/collector/") for p in code):
        return "automation", "none", "수집 보조 도구만 변경"
    if all(p.startswith("ptr_nextjs/") for p in code):
        return "frontend", "release", "일반 프런트엔드 변경"
    if any(p.startswith("ptr_django/automation/") for p in code):
        return "full", "release", "Django와 수집기가 공유하는 보조 도구 변경"
    if all(p.startswith("ptr_django/") for p in code):
        return "backend", "release", "일반 백엔드 변경"
    known = (
        "ptr_django/",
        "ptr_nextjs/",
        "scripts/",
        "deploy/",
        "justfile",
        ".githooks/",
        ".gitignore",
    )
    if all(p.startswith(known) for p in code):
        return "full", "release", "일반 서비스·검사 도구 변경"
    return "full", "full", "분류되지 않은 변경: 전체 서비스 검사와 확장 복구 검사"


def plan(root=ROOT, base=None):
    baseline = comparison_base(root, base)
    state = source_state(root)
    paths = changed_paths(root, baseline)
    check, smoke, reason = choose(paths)
    if smoke != "full" and source_security_boundary(root, baseline, paths):
        check, smoke, reason = (
            "full",
            "full",
            "인증·권한·세션을 다루는 백엔드 모듈 변경",
        )
    commands = {
        "docs": ["python3", "scripts/check-docs.py"],
        "automation": ["scripts/check", "automation"],
        "frontend": ["scripts/check", "frontend-fast"],
        "backend": ["scripts/check", "backend"],
        "full": ["scripts/check", "full"],
    }
    command = commands[check][:]
    if check == "backend":
        areas = sorted(
            {
                Path(p).parts[1]
                for p in paths
                if p.startswith("ptr_django/") and not p.endswith(".md")
            }
        )
        if set(areas).issubset(
            {"accounts", "billing", "compliance", "creators", "matching"}
        ):
            command.extend(areas)
    if check == "full" and smoke != "none":
        command.append("--build-in-smoke")
    return {
        "policy_version": 1,
        "base": baseline,
        "source": state,
        "changed_file_count": len(paths),
        "check": check,
        "smoke": smoke,
        "reason": reason,
        "commands": [command],
        "e2e": any(
            p.startswith("ptr_nextjs/")
            or p in ("compose.e2e.yml", "scripts/e2e-runner.py", "scripts/test-e2e")
            for p in paths
        ),
        "previous_sha": baseline if smoke != "none" else None,
    }
