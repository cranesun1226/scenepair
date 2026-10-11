"""Choose reproducible validation scope from the complete Git change set."""

import ast
import io
import json
import os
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


def backend_tests(root, paths):
    """Follow imports and HTTP routes, including cross-app tests and fixtures."""
    if any(not test_file(path) and not (root / path).is_file() for path in paths):
        return []
    modules = {}
    application = root / "ptr_django"
    for directory, folders, files in os.walk(application):
        folders[:] = [
            name
            for name in folders
            if not name.startswith(".") and name not in {"__pycache__", "migrations"}
        ]
        for filename in files:
            if not filename.endswith(".py"):
                continue
            path = Path(directory) / filename
            relative = path.relative_to(application)
            name = ".".join(relative.with_suffix("").parts).removesuffix(".__init__")
            try:
                modules[name] = (path, ast.parse(path.read_text()))
            except (SyntaxError, UnicodeError):
                return []

    dependencies, aliases, routes, tests, strings = {}, {}, {}, set(), {}
    for name, (path, tree) in modules.items():
        package = (
            name.split(".") if path.name == "__init__.py" else name.split(".")[:-1]
        )
        imported, bindings = set(), {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
                    bindings[alias.asname or alias.name.split(".")[0]] = (
                        alias.name if alias.asname else alias.name.split(".")[0]
                    )
            elif isinstance(node, ast.ImportFrom):
                prefix = node.module or ""
                if node.level:
                    prefix = ".".join(
                        package[: len(package) - node.level + 1]
                        + ([prefix] if prefix else [])
                    )
                imported.add(prefix)
                for alias in node.names:
                    target = ".".join(filter(None, (prefix, alias.name)))
                    imported.add(target)
                    bindings[alias.asname or alias.name] = target
        dependencies[name] = set()
        for item in imported:
            target = item
            while target and target not in modules:
                target = target.rpartition(".")[0]
            if target:
                dependencies[name].add(target)
        aliases[name] = bindings
        routes[name] = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"path", "re_path"}
        ]
        if test_file(str(path.relative_to(application))):
            strings[name] = {
                node.value
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
            }
            strings[name].update(
                "".join(
                    node.value if isinstance(node, ast.Constant) else "__value__"
                    for node in joined.values
                )
                for joined in ast.walk(tree)
                if isinstance(joined, ast.JoinedStr)
            )
            tests.add(name)
            for value in strings[name]:
                if not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+", value):
                    continue
                target = value
                while target and target not in modules:
                    target = target.rpartition(".")[0]
                if target:
                    dependencies[name].add(target)

    changed = {
        ".".join(Path(path).with_suffix("").parts[1:]).removesuffix(".__init__")
        for path in paths
    }
    affected = set(changed)
    while True:
        consumers = {
            name
            for name, imported in dependencies.items()
            if not name.endswith("urls") and imported & affected
        }
        expanded = affected | consumers
        if expanded == affected:
            break
        affected = expanded
    selected = tests & affected
    patterns, route_names = [], set()
    for name, calls in routes.items():
        for call in calls:
            if (
                len(call.args) < 2
                or not isinstance(call.args[0], ast.Constant)
                or not isinstance(call.args[0].value, str)
            ):
                continue
            handler = call.args[1]
            while isinstance(handler, ast.Call):
                handler = handler.func
            while isinstance(handler, ast.Attribute):
                handler = handler.value
            target = (
                aliases[name].get(handler.id, name + "." + handler.id)
                if isinstance(handler, ast.Name)
                else ""
            )
            if not any(
                target == module or target.startswith(module + ".")
                for module in affected
            ):
                continue
            if call.func.id == "re_path":
                return []  # Regex routes need application-wide discovery.
            # Match complete routes so detail endpoints don't select every room test.
            route = call.args[0].value
            chunks = re.split(r"(<[^>]+>)", route)
            pattern = (
                "/"
                + "".join(
                    "[^/?]+" if chunk.startswith("<") else re.escape(chunk)
                    for chunk in chunks
                )
                + r"(?=[?#]|$)"
            )
            patterns.append(re.compile(pattern))
            route_names.update(
                kw.value.value
                for kw in call.keywords
                if kw.arg == "name"
                and isinstance(kw.value, ast.Constant)
                and isinstance(kw.value.value, str)
            )
    for name in tests:
        if strings[name] & route_names or any(
            pattern.search(value) for pattern in patterns for value in strings[name]
        ):
            selected.add(name)
    while True:
        consumers = {name for name in tests if dependencies[name] & selected}
        expanded = selected | consumers
        if expanded == selected:
            return sorted(selected)
        selected = expanded


def schema_input(path):
    return path.startswith("ptr_django/") and (
        "migrations" in Path(path).parts or Path(path).name == "models.py"
    )


def choose(paths):
    code = [p for p in paths if not p.endswith(".md")]
    if not code:
        return "docs", "none", "문서·주석·포맷 변경"
    modes = set()
    for path in code:
        if e2e_input(path):
            modes.add("frontend")
        elif path.startswith("ptr_django/automation/collector/"):
            modes.add("automation")
        elif path.startswith("ptr_django/"):
            modes.add("backend")
        elif tooling(path):
            modes.add("tools")
        elif path.startswith("ptr_nextjs/"):
            modes.add("frontend")
        elif path.startswith("deploy/ops/") or path == "scripts/install-operations":
            modes.add("operations")
        elif path.startswith(("deploy/", "scripts/")):
            modes.add("tools")
        elif path.startswith((".env", "compose.")) or path == "docker-compose.yml":
            modes.update(("backend", "frontend", "tools"))
        else:
            return "full", "none", "공유 입력 변경: 전체 회귀 범위를 확인하세요"
    return (
        (next(iter(modes)) if len(modes) == 1 else "mixed"),
        "none",
        "변경 영역의 정적·단위 검사",
    )


def affected_modes(paths):
    modes = []
    for path in paths:
        mode = choose([path])[0]
        for item in ["backend", "frontend", "tools"] if mode == "mixed" else [mode]:
            if item != "docs" and item not in modes:
                modes.append(item)
    if "operations" in modes and "tools" in modes:
        modes.remove("tools")
    return modes


TOOL_TESTS = {
    "scripts/check": "test-check-tools.py",
    "scripts/check_environment.py": "test-check-tools.py",
    "scripts/check_evidence.py": "test-check-tools.py",
    "scripts/time-step": "test-check-tools.py",
    "scripts/test-e2e": "test-check-tools.py",
    "scripts/e2e-runner.py": "test-check-tools.py",
    "scripts/production": "test-production-routing.py",
    "scripts/test-production": "test-production-routing.py",
    "scripts/test-lock.py": "test-test-lock.py",
    "scripts/validation_policy.py": "test-validation-policy.py",
    "ptr_nextjs/scripts/source-impact.mjs": "test-validation-policy.py",
    "scripts/verify-release": "test-verification-runner.py",
}


def plan(root=ROOT, base=None):
    baseline = comparison_base(root, base)
    state = source_state(root)
    paths = changed_paths(root, baseline)
    unchanged = unchanged_source_paths(root, baseline, paths)
    effective = [p for p in paths if p not in unchanged]
    check, smoke, reason = choose(effective)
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
    modes = affected_modes(code_paths) if check == "mixed" else [check]
    selected_commands = [commands[mode][:] for mode in modes]
    if "backend" in modes:
        command = selected_commands[modes.index("backend")]
        code = [
            p
            for p in effective
            if p.startswith("ptr_django/") and not p.endswith(".md")
        ]
        areas = sorted({Path(p).parts[1] for p in code})
        schema = any(schema_input(p) for p in code)
        startup = any(
            Path(p).name in {"apps.py", "signals.py", "__init__.py"} for p in code
        )
        if (
            not schema
            and not startup
            and set(areas).issubset(
                {
                    "accounts",
                    "billing",
                    "compliance",
                    "creators",
                    "matching",
                    "automation",
                }
            )
        ):
            selected = (
                backend_tests(root, code)
                if all(p.endswith(".py") for p in code)
                else []
            )
            command.extend(
                selected
                or sorted(
                    set(areas)
                    | ({"matching"} if set(areas) & {"accounts", "billing"} else set())
                )
            )
        if schema:
            command.append("--include-migrations")
            command.append("--schema")
        files = [
            p.removeprefix("ptr_django/")
            for p in code
            if (root / p).is_file() and p.endswith(".py")
        ]
        if files:
            command.extend(["--files", *files])
    if "frontend" in modes:
        code = [p for p in code_paths if p.startswith("ptr_nextjs/")]
        shared = any(
            Path(p).name
            in {
                "package.json",
                "pnpm-lock.yaml",
                "eslint.config.mjs",
                "tsconfig.json",
                ".prettierrc.json",
            }
            for p in code
        )
        files = [p.removeprefix("ptr_nextjs/") for p in code if (root / p).is_file()]
        if files and not shared:
            selected_commands[modes.index("frontend")].extend(["--files", *files])
    if "tools" in modes:
        tests = set()
        for path in code_paths:
            name = TOOL_TESTS.get(path)
            if name:
                tests.add(name)
            elif (
                path.startswith("scripts/test-")
                and path.endswith(".py")
                and (root / path).is_file()
            ):
                tests.add(Path(path).name)
        if tests:
            selected_commands[modes.index("tools")].extend(sorted(tests))
    if any(
        p
        in {
            "ptr_django/compliance/content.json",
            "ptr_nextjs/src/lib/legal-content.json",
            "scripts/sync-legal-content",
        }
        for p in effective
    ):
        selected_commands.insert(
            0, ["python3", "scripts/sync-legal-content", "--check"]
        )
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
            if p.endswith(".spec.ts") and (root / p).is_file()
        }
    )
    if runtime_frontend and not browser_harness:
        specs = sorted(set(specs + ["core-flow.spec.ts"]))
    return {
        "policy_version": 4,
        "base": baseline,
        "source": state,
        "changed_file_count": len(paths),
        "effective_paths": effective,
        "unchanged_source_paths": unchanged,
        "check": check,
        "smoke": smoke,
        "reason": reason,
        "commands": selected_commands,
        "e2e": False,
        "e2e_specs": (["core-flow.spec.ts"] if browser_harness else specs),
        "schema_changed": any(schema_input(p) for p in effective),
        "previous_sha": baseline if smoke != "none" else None,
    }
