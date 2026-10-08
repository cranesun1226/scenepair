"""Forward Docker/browser runtime configuration, never service credentials."""

import os

DOCKER_ENV = (
    "PORTURUN_TEST_LOCK_HELD",
    "PORTURUN_TEST_LOCK_SCOPE",
    "PORTURUN_TEST_LOCK_FDS",
    "PATH",
    "HOME",
    "TMPDIR",
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CONFIG",
    "DOCKER_TLS_VERIFY",
    "DOCKER_CERT_PATH",
    "SSH_AUTH_SOCK",
)


def check_environment(extra=()):
    return {key: os.environ[key] for key in (*DOCKER_ENV, *extra) if key in os.environ}
