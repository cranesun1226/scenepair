import base64
import hashlib
from pathlib import Path
from urllib.parse import urlsplit

import environ
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

from config.analytics import (
    configure as configure_posthog,
)
from config.analytics import (
    posthog_request_filter,
    posthog_tag_map,
)
from config.sentry import init_sentry, parse_traces_sample_rate, resolve_environment

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env()
environ.Env.read_env(BASE_DIR.parent / ".env")

DEBUG = env.bool("DEBUG", default=True)
SECRET_KEY = env("DJANGO_SECRET_KEY", default="porturun-local-development-only")
if not DEBUG and (len(SECRET_KEY) < 50 or "development" in SECRET_KEY):
    raise ImproperlyConfigured("Set a random DJANGO_SECRET_KEY of at least 50 characters.")

# MFA 키는 DB 백업과 별도로 보관한다. 개발용 기본값은 운영에서 허용하지 않는다.
ADMIN_MFA_ENCRYPTION_KEY = env("ADMIN_MFA_ENCRYPTION_KEY", default="").strip()
LOCAL_ADMIN_MFA_KEY = base64.urlsafe_b64encode(
    hashlib.sha256(b"porturun-local-admin-mfa-only").digest()
).decode()
if not ADMIN_MFA_ENCRYPTION_KEY and DEBUG:
    ADMIN_MFA_ENCRYPTION_KEY = LOCAL_ADMIN_MFA_KEY
if not DEBUG and ADMIN_MFA_ENCRYPTION_KEY == LOCAL_ADMIN_MFA_KEY:
    raise ImproperlyConfigured("The local MFA key cannot be used in production.")
try:
    Fernet(ADMIN_MFA_ENCRYPTION_KEY.encode())
except (ValueError, TypeError):
    raise ImproperlyConfigured("Set a valid ADMIN_MFA_ENCRYPTION_KEY (Fernet key).") from None
ADMIN_SESSION_COOKIE_NAME = "porturun_admin_session"
ADMIN_CSRF_COOKIE_NAME = "porturun_admin_csrf"
ADMIN_IDLE_SECONDS = 30 * 60
ADMIN_ABSOLUTE_SECONDS = 8 * 60 * 60
ADMIN_PENDING_SECONDS = 5 * 60
ADMIN_AUTH_WINDOW_SECONDS = 15 * 60
ADMIN_ACCOUNT_ATTEMPTS = 10
ADMIN_IP_ATTEMPTS = 50
ADMIN_AUDIT_RETENTION_DAYS = 365
ADMIN_SECURITY_ALERTS_ENABLED = env.bool("ADMIN_SECURITY_ALERTS_ENABLED", default=not DEBUG)
SLACK_SECURITY_CHANNEL_ID = env("SLACK_SECURITY_CHANNEL_ID", default="").strip()

ADVERTISER_RESEARCH_ENABLED = env.bool("ADVERTISER_RESEARCH_ENABLED", default=False)
ADVERTISER_RESEARCH_TOKEN = env("ADVERTISER_RESEARCH_TOKEN", default="").strip()
ADVERTISER_AUTOMATIC_ENABLED = env.bool("ADVERTISER_AUTOMATIC_ENABLED", default=False)
ADVERTISER_AUTOMATIC_PUBLISH_ENABLED = env.bool(
    "ADVERTISER_AUTOMATIC_PUBLISH_ENABLED", default=False
)
ADVERTISER_AUTOMATIC_ACTOR_ID = env.int("ADVERTISER_AUTOMATIC_ACTOR_ID", default=0)
ADVERTISER_AUTOMATIC_LOOKBACK_DAYS = env.int("ADVERTISER_AUTOMATIC_LOOKBACK_DAYS", default=30)
ADVERTISER_AUTOMATIC_TARGET_LANGUAGE = env("ADVERTISER_AUTOMATIC_TARGET_LANGUAGE", default="ko")
if ADVERTISER_AUTOMATIC_TARGET_LANGUAGE not in {"ko", "all"}:
    raise ImproperlyConfigured("자동 PPL 언어는 ko 또는 all이어야 합니다.")
ADVERTISER_AUTOMATIC_MIN_VIEWS = env.int("ADVERTISER_AUTOMATIC_MIN_VIEWS", default=0)
if not 1 <= ADVERTISER_AUTOMATIC_LOOKBACK_DAYS <= 90 or ADVERTISER_AUTOMATIC_MIN_VIEWS < 0:
    raise ImproperlyConfigured("자동 PPL 기간은 1~90일, 조회수는 0 이상이어야 합니다.")
if ADVERTISER_RESEARCH_ENABLED and len(ADVERTISER_RESEARCH_TOKEN) < 32:
    raise ImproperlyConfigured("광고주 수집 전용 인증값은 32자 이상이어야 합니다.")

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list(
    "CSRF_TRUSTED_ORIGINS",
    default=["http://localhost:3000", "http://localhost:3200"],
)
PUBLIC_SITE_URL = env("PUBLIC_SITE_URL", default="http://localhost:3000").rstrip("/")
INFLUENCER_SITE_URL = env("INFLUENCER_SITE_URL", default=PUBLIC_SITE_URL).rstrip("/")
ADVERTISER_SITE_URL = env("ADVERTISER_SITE_URL", default="http://localhost:3200").rstrip("/")
SCENEPAIR_SITE_URL = env("SCENEPAIR_SITE_URL", default="").rstrip("/")
if SCENEPAIR_SITE_URL:
    scenepair = urlsplit(SCENEPAIR_SITE_URL)
    if (
        scenepair.scheme not in ({"http", "https"} if DEBUG else {"https"})
        or not scenepair.hostname
        or scenepair.username is not None
        or scenepair.path
        or scenepair.query
        or scenepair.fragment
        or scenepair.hostname
        in {
            urlsplit(PUBLIC_SITE_URL).hostname,
            urlsplit(INFLUENCER_SITE_URL).hostname,
            urlsplit(ADVERTISER_SITE_URL).hostname,
        }
    ):
        raise ImproperlyConfigured("별도의 SCENEPAIR_SITE_URL 진입점이 필요합니다.")
    ALLOWED_HOSTS.append(scenepair.hostname)
    CSRF_TRUSTED_ORIGINS.append(SCENEPAIR_SITE_URL)
KAKAO_APP_ID = env("KAKAO_APP_ID", default="")
KAKAO_REST_API_KEY = env("KAKAO_REST_API_KEY", default="")
KAKAO_CLIENT_SECRET = env("KAKAO_CLIENT_SECRET", default="")
KAKAO_ADMIN_KEY = env("KAKAO_ADMIN_KEY", default="")
KAKAO_IDENTITY_HMAC_KEY = env("KAKAO_IDENTITY_HMAC_KEY", default="")
KAKAO_SIGNUP_TERMS_TAGS = env.list("KAKAO_SIGNUP_TERMS_TAGS", default=[])
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", default="")
YOUTUBE_TOKEN_ENCRYPTION_KEY = env("YOUTUBE_TOKEN_ENCRYPTION_KEY", default="")

# 기본 배포는 과금 OFF. 테스트 키와 라이브 키를 환경에서 명시적으로 분리한다.
ADVERTISER_MONETIZATION_ENABLED = env.bool("ADVERTISER_MONETIZATION_ENABLED", default=False)
PAYMENTS_WRITE_ENABLED = env.bool("PAYMENTS_WRITE_ENABLED", default=False)
TOSS_MODE = env("TOSS_MODE", default="off")
TOSS_CLIENT_KEY = env("TOSS_CLIENT_KEY", default="")
TOSS_SECRET_KEY = env("TOSS_SECRET_KEY", default="")
PAYMENT_TOKEN_ENCRYPTION_KEY = env("PAYMENT_TOKEN_ENCRYPTION_KEY", default="")
TOSS_CONTRACT_APPROVED = env.bool("TOSS_CONTRACT_APPROVED", default=False)
YOUTUBE_DERIVED_TERMS_ACCEPTED = env.bool("YOUTUBE_DERIVED_TERMS_ACCEPTED", default=False)
YOUTUBE_PAID_SHARING_APPROVED = env.bool("YOUTUBE_PAID_SHARING_APPROVED", default=False)
# 인플루언서 한 명의 24시간 역제안 상한. 격리 E2E처럼 같은 계정을 반복 사용하는 검사만 늘린다.
MATCHING_MAX_PITCHES_PER_DAY = env.int("MATCHING_MAX_PITCHES_PER_DAY", default=10)
DISCOVERY_ACCOUNT_RATE = env.int("DISCOVERY_ACCOUNT_RATE", default=60)
DISCOVERY_IP_RATE = env.int("DISCOVERY_IP_RATE", default=240)
DISCOVERY_REPEAT_RATE = env.int("DISCOVERY_REPEAT_RATE", default=20)
DISCOVERY_TRUSTED_PROXY_CIDRS = env.list("DISCOVERY_TRUSTED_PROXY_CIDRS", default=[])
if TOSS_MODE not in {"off", "test", "live"}:
    raise ImproperlyConfigured("TOSS_MODE는 off, test, live 중 하나여야 합니다.")
if TOSS_MODE != "off":
    try:
        Fernet(PAYMENT_TOKEN_ENCRYPTION_KEY.encode())
    except (ValueError, TypeError):
        raise ImproperlyConfigured("결제 키 암호화 키가 필요합니다.") from None
    prefix = "test_" if TOSS_MODE == "test" else "live_"
    if not TOSS_SECRET_KEY.startswith(prefix):
        raise ImproperlyConfigured("결제 복구·환불에는 동일 환경의 토스 시크릿 키가 필요합니다.")
if PAYMENTS_WRITE_ENABLED:
    if (
        not ADVERTISER_MONETIZATION_ENABLED
        or TOSS_MODE == "off"
        or not TOSS_CLIENT_KEY.startswith(prefix)
    ):
        raise ImproperlyConfigured(
            "과금 쓰기에는 동일 환경의 토스 클라이언트·시크릿 키가 필요합니다."
        )
    if TOSS_MODE == "live" and not (
        TOSS_CONTRACT_APPROVED and YOUTUBE_DERIVED_TERMS_ACCEPTED and YOUTUBE_PAID_SHARING_APPROVED
    ):
        raise ImproperlyConfigured(
            "라이브 과금에는 토스 계약, YouTube 파생 지표 조건 수락과 유료 공유 범위 승인이 필요합니다."
        )

# 운영에서는 공개 포트가 없는 앱 앞의 신뢰된 프록시만 이 헤더를 설정한다.
TRUST_PROXY = env.bool("TRUST_PROXY", default=False)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if TRUST_PROXY else None
SECURE_SSL_REDIRECT = not DEBUG
SECURE_REDIRECT_EXEMPT = [r"^api/health/$", r"^internal/advertiser-research/v1/"]
SECURE_HSTS_SECONDS = 3600 if not DEBUG else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"] if not DEBUG else []

if not DEBUG:
    if not PUBLIC_SITE_URL.startswith("https://"):
        raise ImproperlyConfigured("운영 PUBLIC_SITE_URL에는 HTTPS가 필요합니다.")
    if "*" in ALLOWED_HOSTS:
        raise ImproperlyConfigured("운영 ALLOWED_HOSTS에 와일드카드를 사용할 수 없습니다.")
    for role_url in [INFLUENCER_SITE_URL, ADVERTISER_SITE_URL]:
        if not role_url.startswith("https://"):
            raise ImproperlyConfigured("운영 역할별 진입점에는 HTTPS가 필요합니다.")

if urlsplit(ADVERTISER_SITE_URL).netloc in {
    urlsplit(PUBLIC_SITE_URL).netloc,
    urlsplit(INFLUENCER_SITE_URL).netloc,
}:
    raise ImproperlyConfigured("광고주 진입점은 메인·인플루언서와 다르게 설정하세요.")

INSTALLED_APPS = [
    "config.apps.OperationsAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts.apps.AccountsConfig",
    "creators.apps.CreatorsConfig",
    "matching.apps.MatchingConfig",
    "billing.apps.BillingConfig",
    "compliance.apps.ComplianceConfig",
    "automation.apps.AutomationConfig",
    "video_reviews.apps.VideoReviewsConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "config.performance.PerformanceMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "matching.middleware.SurfaceSessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "matching.middleware.SurfaceCsrfMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.beta.PublicBetaMiddleware",
    "accounts.signup.SignupGateMiddleware",
    "accounts.admin_security.AdminSecurityMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
# Django LoginView는 운영 센터에서 사용한다. 잘못된 next도 실제 운영 홈으로 복귀한다.
LOGIN_REDIRECT_URL = "admin:index"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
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
# ASGI에서는 영속 연결(CONN_MAX_AGE)을 쓰지 않고 psycopg 풀로 연결을 재사용한다.
# 풀·타임아웃 값은 환경 변수로만 조절하고 기본값은 단일 DB·소규모 워커 기준이다.
if "postgresql" in DATABASES["default"].get("ENGINE", ""):
    DATABASES["default"]["CONN_MAX_AGE"] = 0
    DATABASES["default"]["CONN_HEALTH_CHECKS"] = env.bool("DB_CONN_HEALTH_CHECKS", default=False)
    db_options = dict(DATABASES["default"].get("OPTIONS", {}))
    db_options.setdefault("connect_timeout", env.int("DB_CONNECT_TIMEOUT", default=5))
    statement_timeout = (
        f"-c statement_timeout={env.int('DB_STATEMENT_TIMEOUT_MS', default=30000)} "
        f"-c jit={'on' if env.bool('DB_JIT', default=False) else 'off'}"
    )
    if db_options.get("options"):
        db_options["options"] = f"{db_options['options']} {statement_timeout}"
    else:
        db_options["options"] = statement_timeout
    if env.bool("DB_POOL", default=True):
        db_options.setdefault(
            "pool",
            {
                "min_size": env.int("DB_POOL_MIN_SIZE", default=2),
                "max_size": env.int("DB_POOL_MAX_SIZE", default=10),
                "timeout": env.int("DB_POOL_TIMEOUT", default=10),
            },
        )
    DATABASES["default"]["OPTIONS"] = db_options

# 집계 캐시·세션 저장소. REDIS_URL이 비어 있으면 프로세스 내 캐시와 DB 세션으로
# 동작해 로컬·테스트 기본값을 유지한다.
REDIS_URL = env("REDIS_URL", default="").strip()
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": REDIS_URL,
            "OPTIONS": {
                "CLIENT_CLASS": "django_redis.client.DefaultClient",
                "SOCKET_CONNECT_TIMEOUT": 2,
                "SOCKET_TIMEOUT": 2,
                # Redis 장애는 캐시 미스로 취급하고 DB로 폴백한다. 세션도 DB에
                # 기록되므로 로그인 상태가 깨지지 않는다.
                "IGNORE_EXCEPTIONS": True,
            },
            "KEY_PREFIX": "porturun",
            "TIMEOUT": 300,
        }
    }
    SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
# 광고주 이메일 인증·비밀번호 재설정 링크 유효기간 24시간.
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24

LANGUAGE_CODE = "ko-kr"
TIME_ZONE = "Asia/Seoul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
if DEBUG:
    # runserver가 아닌 개발 서버(uvicorn)에서도 collectstatic 없이 /static/을 서빙한다.
    WHITENOISE_USE_FINDERS = True
    WHITENOISE_AUTOREFRESH = True
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
            if not DEBUG
            else "django.contrib.staticfiles.storage.StaticFilesStorage"
        )
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
# 로그인 유지 2주. 브라우저를 닫아도 유지되며 만료된 세션은 로그인 화면으로 이동한다.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_NAME = "porturun_influencer_session"
SESSION_COOKIE_DOMAIN = None
SESSION_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_NAME = "porturun_influencer_csrf"
CSRF_COOKIE_DOMAIN = None
CSRF_FAILURE_VIEW = "accounts.views.csrf_failure"
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
EMAIL_TIMEOUT = 15
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="noreply@porturun.com")
MATCHING_EMAIL_ENABLED = env.bool("MATCHING_EMAIL_ENABLED", default=False)
ADVERTISER_AUDIENCE_ENABLED = env.bool("ADVERTISER_AUDIENCE_ENABLED", default=False)
SLACK_NOTIFICATIONS_ENABLED = env.bool("SLACK_NOTIFICATIONS_ENABLED", default=False)
SLACK_BOT_TOKEN = env("SLACK_BOT_TOKEN", default="").strip()
SLACK_SIGNUP_CHANNEL_ID = env("SLACK_SIGNUP_CHANNEL_ID", default="").strip()
SLACK_PROPOSAL_NOTIFICATIONS_ENABLED = env.bool(
    "SLACK_PROPOSAL_NOTIFICATIONS_ENABLED", default=False
)
SLACK_PROPOSAL_CHANNEL_ID = env("SLACK_PROPOSAL_CHANNEL_ID", default="").strip()
SENTRY_DSN = env("SENTRY_DSN", default="").strip()
SENTRY_ENVIRONMENT = resolve_environment(env("SENTRY_ENVIRONMENT", default=""), DEBUG)
SENTRY_RELEASE = env("SENTRY_RELEASE", default="").strip()
SENTRY_TRACES_SAMPLE_RATE = parse_traces_sample_rate(
    env("SENTRY_TRACES_SAMPLE_RATE", default=""), DEBUG
)
POSTHOG_PROJECT_API_KEY = env("POSTHOG_PROJECT_API_KEY", default="").strip()
PRODUCT_ANALYTICS_ENABLED = env.bool("PRODUCT_ANALYTICS_ENABLED", default=False)
POSTHOG_HOST = env("POSTHOG_HOST", default="").strip() or "https://us.i.posthog.com"
POSTHOG_ID_SALT = env("POSTHOG_ID_SALT", default="").strip() or SECRET_KEY
FILE_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
VIDEO_REVIEW_ENABLED = env.bool("VIDEO_REVIEW_ENABLED", default=False)
VIDEO_REVIEW_OPENAI_API_KEY = env("VIDEO_REVIEW_OPENAI_API_KEY", default="").strip()
VIDEO_REVIEW_MODEL = env("VIDEO_REVIEW_MODEL", default="gpt-6-luna").strip() or "gpt-6-luna"
VIDEO_REVIEW_TRANSCRIPTION_MODEL = (
    env("VIDEO_REVIEW_TRANSCRIPTION_MODEL", default="whisper-1").strip() or "whisper-1"
)
VIDEO_REVIEW_ROOT = env("VIDEO_REVIEW_ROOT", default=str(BASE_DIR / "private-video-reviews"))
# New submissions are refused above this many bytes on the review volume (20 GiB).
VIDEO_REVIEW_STORAGE_LIMIT_BYTES = env.int("VIDEO_REVIEW_STORAGE_LIMIT_BYTES", default=20 * 1024**3)
VIDEO_REVIEW_GUEST_SERVICE_DAY = env.int("VIDEO_REVIEW_GUEST_SERVICE_DAY", default=30)
# Follow-up AI actions are limited by count; each action's cost is bounded by its structure.
VIDEO_REVIEW_QUESTIONS_PER_REVIEW = env.int("VIDEO_REVIEW_QUESTIONS_PER_REVIEW", default=20)
VIDEO_REVIEW_QUESTIONS_PER_ACCOUNT_DAY = env.int(
    "VIDEO_REVIEW_QUESTIONS_PER_ACCOUNT_DAY", default=30
)
VIDEO_REVIEW_QUESTIONS_PER_GUEST_DAY = env.int("VIDEO_REVIEW_QUESTIONS_PER_GUEST_DAY", default=10)
VIDEO_REVIEW_QUESTIONS_SERVICE_DAY = env.int("VIDEO_REVIEW_QUESTIONS_SERVICE_DAY", default=100)
VIDEO_REVIEW_REEVALUATIONS_PER_REVIEW = env.int("VIDEO_REVIEW_REEVALUATIONS_PER_REVIEW", default=5)
VIDEO_REVIEW_REEVALUATIONS_SERVICE_DAY = env.int(
    "VIDEO_REVIEW_REEVALUATIONS_SERVICE_DAY", default=30
)
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"remove_query": {"()": "creators.logging.RemoveQueryString"}},
    "handlers": {"safe_console": {"class": "logging.StreamHandler", "filters": ["remove_query"]}},
    "loggers": {
        "uvicorn.access": {"handlers": ["safe_console"], "level": "INFO", "propagate": False},
        "django.server": {"handlers": ["safe_console"], "level": "INFO", "propagate": False},
        "django.request": {"handlers": ["safe_console"], "level": "WARNING", "propagate": False},
        "django.security": {"handlers": ["safe_console"], "level": "WARNING", "propagate": False},
    },
}

POSTHOG_CLIENT = configure_posthog(POSTHOG_PROJECT_API_KEY, POSTHOG_HOST)
POSTHOG_MW_CLIENT = POSTHOG_CLIENT
# 에러는 Sentry 전담이므로 PostHog 예외 캡처는 끈다.
POSTHOG_MW_CAPTURE_EXCEPTIONS = False
POSTHOG_MW_REQUEST_FILTER = posthog_request_filter
POSTHOG_MW_TAG_MAP = posthog_tag_map
if POSTHOG_CLIENT is not None:
    MIDDLEWARE.insert(
        MIDDLEWARE.index("django.contrib.auth.middleware.AuthenticationMiddleware") + 1,
        "posthog.integrations.django.PosthogContextMiddleware",
    )

# DSN이 비어 있으면 Sentry를 초기화하지 않고 조용히 넘어간다.
init_sentry(
    dsn=SENTRY_DSN,
    environment=SENTRY_ENVIRONMENT,
    release=SENTRY_RELEASE,
    traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
)

# 홈 가입 인증: SENS 실발송은 발신번호 등록과 운영 설정 후에만 활성화한다.
SMS_ENABLED = env.bool("SMS_ENABLED", default=False)
SMS_DAILY_LIMIT = env.int("SMS_DAILY_LIMIT", default=100)
SENS_ACCESS_KEY = env("SENS_ACCESS_KEY", default="")
SENS_SECRET_KEY = env("SENS_SECRET_KEY", default="")
SENS_SERVICE_ID = env("SENS_SERVICE_ID", default="")
SENS_SENDER_NUMBER = env("SENS_SENDER_NUMBER", default="")

UNIFIED_AUTH_ENABLED = env.bool("UNIFIED_AUTH_ENABLED", default=False)
PUBLIC_BETA_ENABLED = env.bool("PUBLIC_BETA_ENABLED", default=False)
