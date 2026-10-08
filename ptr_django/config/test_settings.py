"""Disposable service tests only; production always uses config.settings."""

from django.conf import global_settings

from .settings import *  # noqa: F403

PRODUCTION_PASSWORD_HASHERS = tuple(
    globals().get("PASSWORD_HASHERS", global_settings.PASSWORD_HASHERS)
)
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
    *PRODUCTION_PASSWORD_HASHERS,
]
