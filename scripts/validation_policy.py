"""Choose reproducible validation scope from the complete Git change set."""

import ast
import io
import json
import re
import subprocess
import tokenize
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


COMMENT_DIRECTIVES = re.compile(
    r"^#!|coding[:=]|type:\s*ignore|noqa|\b(?:ruff|fmt|isort|pylint|pyright|pragma)\b",
    re.IGNORECASE,
)
WEB_SOURCE = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".css"}


def unchanged_source_paths(root, base, paths):
    entries = subprocess.check_output(["git", "ls-tree", "-rz", base], cwd=root)
    previous = {}
    for entry in entries.split(b"\0"):
        if entry:
            metadata, name = entry.split(b"\t", 1)
            mode, kind, oid = metadata.decode().split()
            if kind == "blob" and name.decode() in paths:
                previous[name.decode()] = (mode, oid)
    candidates = []
    for name in paths:
        current = root / name
        if name not in previous or current.is_symlink() or not current.is_file():
            continue
        mode, oid = previous[name]
        current_mode = "100755" if current.stat().st_mode & 0o111 else "100644"
        if mode == current_mode:
            candidates.append((name, oid, current.read_bytes()))
    if not candidates:
        return []
    data = subprocess.check_output(
        ["git", "cat-file", "--batch"],
        input="".join(oid + "\n" for _, oid, _ in candidates).encode(),
        cwd=root,
    )
    unchanged, web = [], []
    offset = 0
    for name, _, after in candidates:
        end = data.index(b"\n", offset)
        size = int(data[offset:end].split()[-1])
        before = data[end + 1 : end + 1 + size]
        offset = end + size + 2
        if before == after:
            unchanged.append(name)
            continue
        try:
            if Path(name).suffix == ".py":

                def syntax(source):
                    comments = [
                        (token.start, token.string)
                        for token in tokenize.tokenize(io.BytesIO(source).readline)
                        if token.type == tokenize.COMMENT
                        and COMMENT_DIRECTIVES.search(token.string)
                    ]
                    return ast.dump(ast.parse(source, type_comments=True)), comments

                if syntax(before) == syntax(after):
                    unchanged.append(name)
            elif Path(name).suffix in WEB_SOURCE:
                web.append(
                    {"path": name, "before": before.decode(), "after": after.decode()}
                )
        except (SyntaxError, UnicodeError, tokenize.TokenError, ValueError):
            continue
    if web:
        try:
            output = subprocess.check_output(
                ["node", str(ROOT / "ptr_nextjs/scripts/source-impact.mjs")],
                input=json.dumps(web).encode(),
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
            selected = json.loads(output)
            allowed = {item["path"] for item in web}
            if isinstance(selected, list) and all(name in allowed for name in selected):
                unchanged.extend(selected)
        except (OSError, subprocess.SubprocessError, ValueError, TypeError):
            pass  # Missing parsers retain the original validation scope.
    return sorted(unchanged)


def test_file(path):
    name = Path(path).name
    return (
        name.startswith(("test_", "tests_"))
        or name == "tests.py"
        or "tests" in Path(path).parts
    )


TOOL_FILES = {
    "scripts/check",
    "scripts/check-docs.py",
    "scripts/check_environment.py",
    "scripts/check_evidence.py",
    "scripts/test-lock.py",
    "scripts/time-step",
    "scripts/validation-plan",
    "scripts/validation_policy.py",
    "scripts/verify-release",
    "ptr_nextjs/scripts/source-impact.mjs",
    "justfile",
    ".gitignore",
}
E2E_HARNESS = {"scripts/test-e2e", "scripts/e2e-runner.py", "compose.e2e.yml"}


def tooling(path):
    return path in TOOL_FILES or path.startswith(("scripts/test-", ".githooks/"))


def e2e_input(path):
    return (
        path in E2E_HARNESS
        or path.startswith("ptr_nextjs/e2e/")
        or path in ("ptr_nextjs/playwright.config.ts",)
    )


def runtime_input(path):
    return not (
        path.endswith(".md")
        or test_file(path)
        or tooling(path)
        or e2e_input(path)
        or path.startswith("deploy/ops/")
        or path == "scripts/install-operations"
    )


def test_module(root, path):
    if not test_file(path) or not (root / path).is_file():
        return False
    try:
        tree = ast.parse((root / path).read_text())
    except (SyntaxError, UnicodeError):
        return False
    return any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
        for node in ast.walk(tree)
    )


def shared_test_module(root, path):
    """Imported fixtures/base classes require application-wide discovery."""
    module = ".".join(Path(path).with_suffix("").parts[1:])
    for consumer in (root / "ptr_django").rglob("*.py"):
        if consumer == root / path:
            continue
        try:
            tree = ast.parse(consumer.read_text())
        except (SyntaxError, UnicodeError):
            return True  # An uncertain consumer cannot justify narrowing.
        package = list(consumer.relative_to(root / "ptr_django").parts[:-1])
        for node in ast.walk(tree):
            imported = []
            if isinstance(node, ast.Import):
                imported = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = node.module or ""
                if node.level:
                    parent = package[: len(package) - node.level + 1]
                    prefix = ".".join(parent + ([prefix] if prefix else []))
                imported = [prefix] + [
                    ".".join(filter(None, (prefix, alias.name))) for alias in node.names
                ]
            if any(
                name == module or name.startswith(module + ".") for name in imported
            ):
                return True
    return False


def sensitive(path):
    testing = test_file(path)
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
    r"(?i:csrf|session_cookie|entry_cookie)|\bselect_for_update\b|transaction\.atomic|cache\.add"
)


def source_security_boundary(root, base, paths):
    for name in paths:
        path = Path(name)
        if (
            not name.startswith("ptr_django/")
            or name.startswith("ptr_django/automation/collector/")
            or path.suffix != ".py"
            or test_file(name)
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
    if all(tooling(p) and not e2e_input(p) for p in code):
        return "tools", "none", "개발·검사 도구 변경"
    if all(
        p.startswith("deploy/ops/") or p == "scripts/install-operations" for p in code
    ):
        return "operations", "none", "운영 보조 도구 변경"
    known = (
        "ptr_django/",
        "ptr_nextjs/",
        "scripts/",
        "deploy/",
        "justfile",
        ".githooks/",
        ".gitignore",
        "compose.e2e.yml",
    )
    if not all(p.startswith(known) for p in code):
        return "full", "full", "분류되지 않은 변경: 전체 서비스 검사와 확장 복구 검사"
    if all(p.startswith("ptr_django/automation/collector/") for p in code):
        return "automation", "none", "수집 보조 도구만 변경"
    if all(
        p.startswith("ptr_nextjs/") and not tooling(p) or p in E2E_HARNESS for p in code
    ):
        runtime = any(runtime_input(p) for p in code)
        return "frontend", "release" if runtime else "none", "프런트엔드 변경"
    if any(p.startswith("ptr_django/automation/") for p in code):
        return "full", "release", "Django와 수집기가 공유하는 보조 도구 변경"
    if all(p.startswith("ptr_django/") for p in code):
        runtime = any(runtime_input(p) for p in code)
        return "backend", "release" if runtime else "none", "백엔드 변경"
    if all(
        p.startswith(("ptr_nextjs/", "ptr_django/", "deploy/ops/"))
        or tooling(p)
        or e2e_input(p)
        or p == "scripts/install-operations"
        for p in code
    ):
        smoke = "release" if any(runtime_input(p) for p in code) else "none"
        return "mixed", smoke, "영향받는 영역만 검사"
    return "full", "release", "일반 서비스·검사 도구 변경"


def plan(root=ROOT, base=None):
    baseline = comparison_base(root, base)
    state = source_state(root)
    paths = changed_paths(root, baseline)
    unchanged = unchanged_source_paths(root, baseline, paths)
    effective = [p for p in paths if p not in unchanged]
    check, smoke, reason = choose(effective)
    if smoke != "full" and source_security_boundary(root, baseline, effective):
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
        "tools": ["scripts/check", "tools"],
        "operations": ["scripts/check", "operations"],
    }
    code_paths = [p for p in effective if not p.endswith(".md")]
    if check == "mixed":
        modes = []
        if any(p.startswith("ptr_django/") for p in code_paths):
            modes.append("backend")
        if any(
            p.startswith("ptr_nextjs/") and not tooling(p) or e2e_input(p)
            for p in code_paths
        ):
            modes.append("frontend")
        if any(tooling(p) and not e2e_input(p) for p in code_paths):
            modes.append("tools")
        if any(
            p.startswith("deploy/ops/") or p == "scripts/install-operations"
            for p in code_paths
        ):
            modes.append("operations")
            if "tools" in modes:
                modes.remove("tools")
    else:
        modes = [check]
    selected_commands = [commands[mode][:] for mode in modes]
    if "backend" in modes:
        command = selected_commands[modes.index("backend")]
        code = [
            p
            for p in effective
            if p.startswith("ptr_django/") and not p.endswith(".md")
        ]
        areas = sorted({Path(p).parts[1] for p in code})
        shared_worker = any("/management/commands/" in p for p in code)
        shared_tests = any(test_file(p) and shared_test_module(root, p) for p in code)
        if (
            not shared_worker
            and not shared_tests
            and set(areas).issubset(
                {"accounts", "billing", "compliance", "creators", "matching"}
            )
        ):
            tests_only = all(test_module(root, p) for p in code)
            if tests_only:
                command.extend(
                    ".".join(Path(p).with_suffix("").parts[1:]) for p in code
                )
            else:
                command.extend(areas)
                # Changed test code can inherit transaction cases indirectly.
                # Retain both groups whenever any test input changed.
                if not any(test_file(p) for p in code):
                    command.append("--regular-only")
        # Shared commands and test fixtures have cross-app regressions.
    if check == "full" and smoke != "none":
        selected_commands[0].append("--build-in-smoke")
    runtime_frontend = any(
        p.startswith("ptr_nextjs/") and runtime_input(p) for p in code_paths
    )
    browser_inputs = [p for p in code_paths if e2e_input(p)]
    browser_harness = any(
        p in E2E_HARNESS
        or p == "ptr_nextjs/playwright.config.ts"
        or p.startswith("ptr_nextjs/e2e/")
        and not p.endswith(".spec.ts")
        for p in browser_inputs
    )
    specs = sorted(
        {
            p.removeprefix("ptr_nextjs/e2e/")
            for p in browser_inputs
            if p.endswith(".spec.ts")
        }
    )
    if runtime_frontend and not browser_harness:
        specs = sorted(set(specs + ["core-flow.spec.ts"]))
    return {
        "policy_version": 2,
        "base": baseline,
        "source": state,
        "changed_file_count": len(paths),
        "effective_paths": effective,
        "unchanged_source_paths": unchanged,
        "check": check,
        "smoke": smoke,
        "reason": reason,
        "commands": selected_commands,
        "e2e": runtime_frontend or bool(browser_inputs),
        "e2e_specs": [] if browser_harness else specs,
        "previous_sha": baseline if smoke != "none" else None,
    }
