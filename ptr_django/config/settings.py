from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env()
environ.Env.read_env(BASE_DIR.parent / ".env")
DEBUG = env.bool("DEBUG", default=True)
SECRET_KEY = env("DJANGO_SECRET_KEY", default="porturun-local-development-only")
if not DEBUG and (len(SECRET_KEY) < 50 or "development" in SECRET_KEY):
    raise ImproperlyConfigured("Set a random DJANGO_SECRET_KEY of at least 50 characters.")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=["http://localhost:3100"])
PUBLIC_SITE_URL = env("PUBLIC_SITE_URL", default="http://localhost:3100").rstrip("/")
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "accounts.apps.AccountsConfig",
    "growth",
    "meta_ads.apps.MetaAdsConfig",
    "creative_agent.apps.CreativeAgentConfig",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {"default": env.db(default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")}
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
SESSION_SAVE_EVERY_REQUEST = False
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SAMESITE = "Lax"
ADVERTISER_KAKAO_ENABLED = env.bool("ADVERTISER_KAKAO_ENABLED", default=False)
KAKAO_APP_ID = env("KAKAO_APP_ID", default="")
KAKAO_REST_API_KEY = env("KAKAO_REST_API_KEY", default="")
KAKAO_CLIENT_SECRET = env("KAKAO_CLIENT_SECRET", default="")
KAKAO_ADMIN_KEY = env("KAKAO_ADMIN_KEY", default="")
KAKAO_WEBHOOK_ADMIN_KEY = env("KAKAO_WEBHOOK_ADMIN_KEY", default="")
LEGACY_RECEIPT_SUNSET_AT = env("LEGACY_RECEIPT_SUNSET_AT", default="")
IDENTITY_HMAC_KEY = env("IDENTITY_HMAC_KEY", default=SECRET_KEY)
ACCOUNT_JOB_ENCRYPTION_KEY = env("ACCOUNT_JOB_ENCRYPTION_KEY", default="")
META_ADS_ENABLED = env.bool("META_ADS_ENABLED", default=False)
META_APP_ID = env("META_APP_ID", default="")
META_APP_SECRET = env("META_APP_SECRET", default="")
META_LOGIN_CONFIG_ID = env("META_LOGIN_CONFIG_ID", default="")
META_GRAPH_API_VERSION = env("META_GRAPH_API_VERSION", default="")
META_TOKEN_ENCRYPTION_KEY = env("META_TOKEN_ENCRYPTION_KEY", default="")
META_TOKEN_ENCRYPTION_KEY_RING = env.list("META_TOKEN_ENCRYPTION_KEY_RING", default=[])
META_SUBJECT_HMAC_KEY = env("META_SUBJECT_HMAC_KEY", default=SECRET_KEY)

# AI 광고 소재
AI_CREATIVE_ENABLED = env.bool("AI_CREATIVE_ENABLED", default=False)
OPENAI_API_KEY = env("OPENAI_API_KEY", default="")
OPENAI_CREATIVE_TEXT_MODEL = "gpt-5.6-luna"
OPENAI_CREATIVE_IMAGE_MODEL = "gpt-image-2.5-flare"
AI_CREATIVE_IMAGE_QUALITY = "medium"
AI_CREATIVE_IMAGE_SIZE = "1024x1536"
AI_CREATIVE_PROMPT_VERSION = "creative-v1"
AI_CREATIVE_MAX_PAGES = 6
AI_CREATIVE_MAX_TOOL_CALLS = 12
AI_CREATIVE_MAX_RUN_SECONDS = 600
AI_CREATIVE_RUN_BUDGET_USD = "1.50"
AI_CREATIVE_PRICE_TABLE_VERSION = "openai-2026-09-10"
CREATIVE_STORAGE_BACKEND = "local"
CREATIVE_STORAGE_ROOT = Path("/var/lib/porturun/creative")
CREATIVE_BROWSER_URL = "http://creative-browser:3000"
CREATIVE_EGRESS_PROXY_URL = "http://creative-browser:8080"

# Meta 광고 등록
META_PUBLISH_ENABLED = env.bool("META_PUBLISH_ENABLED", default=False)
META_PUBLISH_LOGIN_CONFIG_ID = env("META_PUBLISH_LOGIN_CONFIG_ID", default="")
META_PUBLISH_PRESET_VERSION = "facebook-feed-traffic-v1"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 16_384
REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_THROTTLE_CLASSES": ["growth.throttles.PublicThrottle"],
    "DEFAULT_THROTTLE_RATES": {"public": "120/hour", "submission": "10/hour"},
    "NUM_PROXIES": 0,
}
