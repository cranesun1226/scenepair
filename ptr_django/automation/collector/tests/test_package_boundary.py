"""The consolidated source must still run without Django or backend settings."""

import os
import subprocess
import sys
from pathlib import Path


def test_collector_imports_do_not_initialize_django_or_shadow_backend_config():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, types; "
            "backend_config = types.ModuleType('config'); sys.modules['config'] = backend_config; "
            "from automation.collector import main, server_worker; "
            "from automation import ppl_policy; "
            "assert main.config.__name__ == 'automation.collector.config'; "
            "assert sys.modules['config'] is backend_config; "
            "assert server_worker.classify is ppl_policy.classify; "
            "assert not any(n == 'django' or n.startswith('django.') for n in sys.modules)",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_module_help_works_outside_the_repository_without_credentials(tmp_path):
    backend = Path(__file__).resolve().parents[3]
    result = subprocess.run(
        [sys.executable, "-m", "automation.collector.main", "--help"],
        cwd=tmp_path,
        env={"PATH": os.environ["PATH"], "PYTHONPATH": str(backend)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "--mode" in result.stdout


def test_argument_validation_does_not_import_external_clients():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from automation.collector.arguments import parse_args; "
            "assert parse_args(['--mode', 'search', '--query', 'example']).query == 'example'; "
            "assert not any(n.split('.')[0] in "
            "{'django', 'google', 'gspread', 'httpx', 'dotenv', 'playwright'} "
            "for n in sys.modules)",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
