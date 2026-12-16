"""Codexa settings.

All environment-specific values come from environment variables (see .env.example).
"""
import os
from datetime import timedelta

from celery.schedules import crontab
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(key, default=None):
    return os.environ.get(key, default)


def env_bool(key, default=False):
    return str(env(key, default)).lower() in {"1", "true", "yes", "on"}


DEBUG = env_bool("DEBUG", True)
SECRET_KEY = env("SECRET_KEY", "dev-insecure-change-me-" + "x" * 32)
ALLOWED_HOSTS = [h.strip() for h in env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in env("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]
SITE_URL = env("SITE_URL", "http://127.0.0.1:8000").rstrip("/")
SITE_NAME = "Codexa"
SITE_TAGLINE = "Premium code. Ready to ship."
SITE_DESCRIPTION = "Professional source code and digital assets marketplace"

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "django.contrib.sitemaps",
    "django.contrib.humanize",
    # Third party
    "rest_framework",
    "django_filters",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "allauth.mfa",
    # Codexa modules
    "apps.core",
    "apps.accounts",
    "apps.vendors",
    "apps.catalog",
    "apps.licensing",
    "apps.orders",
    "apps.payments",
    "apps.downloads",
    "apps.finance",
    "apps.reviews",
    "apps.support",
    "apps.messaging",
    "apps.marketing",
    "apps.cms",
    "apps.api",
    "apps.ai",
    "apps.sandboxes",
    "apps.dashboard",
]

MIDDLEWARE = [
    "apps.core.middleware.ClientIPMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "apps.core.middleware.AccountStatusMiddleware",
    "apps.marketing.middleware.AffiliateTrackingMiddleware",
]

# Header Apache sets with the visitor's IP (deploy/apache/codexa.conf). Trusted when the
# request arrives over the unix socket, or always if TRUSTED_CLIENT_IP_HEADER_ALWAYS=True.
TRUSTED_CLIENT_IP_HEADER = env("TRUSTED_CLIENT_IP_HEADER", "X-Real-IP")
TRUSTED_CLIENT_IP_HEADER_ALWAYS = env_bool("TRUSTED_CLIENT_IP_HEADER_ALWAYS", False)

ROOT_URLCONF = "codexa.urls"
WSGI_APPLICATION = "codexa.wsgi.application"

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
                "django.template.context_processors.i18n",
                "apps.core.context_processors.site",
            ],
        },
    },
]


# --- Database --------------------------------------------------------------
def parse_database_url(url):
    if not url:
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
    p = urlparse(url)
    engine = {
        "postgres": "django.db.backends.postgresql",
        "postgresql": "django.db.backends.postgresql",
        "mysql": "django.db.backends.mysql",
    }[p.scheme]
    options = {}
    if engine.endswith("mysql"):  # full Unicode (emoji, Swahili/French accents) and strict mode
        options = {"charset": "utf8mb4", "init_command": "SET sql_mode='STRICT_TRANS_TABLES'"}
    return {
        "OPTIONS": options,
        "ENGINE": engine,
        "NAME": p.path.lstrip("/"),
        "USER": p.username or "",
        "PASSWORD": p.password or "",
        "HOST": p.hostname or "",
        "PORT": str(p.port or ""),
        "CONN_MAX_AGE": 60,
        "ATOMIC_REQUESTS": False,
    }


DATABASES = {"default": parse_database_url(env("DATABASE_URL"))}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Cache -----------------------------------------------------------------
REDIS_URL = env("REDIS_URL")
if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --- Auth ------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
SITE_ID = 1
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]
try:  # Argon2 is preferred when available
    import argon2  # noqa: F401
except ImportError:
    PASSWORD_HASHERS = PASSWORD_HASHERS[1:]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "dashboard:home"
LOGOUT_REDIRECT_URL = "core:home"

ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = env("ACCOUNT_EMAIL_VERIFICATION", "optional")
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_USER_MODEL_USERNAME_FIELD = "username"
ACCOUNT_ADAPTER = "apps.accounts.adapters.AccountAdapter"
ACCOUNT_RATE_LIMITS = {"login_failed": "5/5m/ip,10/15m/key", "signup": "20/h/ip"}
ACCOUNT_LOGIN_ON_PASSWORD_RESET = False
ACCOUNT_SESSION_REMEMBER = None
SOCIALACCOUNT_ADAPTER = "apps.accounts.adapters.SocialAccountAdapter"
SOCIALACCOUNT_LOGIN_ON_GET = False
SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
        **(
            {"APP": {"client_id": env("GOOGLE_CLIENT_ID"), "secret": env("GOOGLE_CLIENT_SECRET"), "key": ""}}
            if env("GOOGLE_CLIENT_ID")
            else {}
        ),
    }
}
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]
MFA_TOTP_ISSUER = "Codexa"

# --- Sessions & security ---------------------------------------------------
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
X_FRAME_OPTIONS = "SAMEORIGIN"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

# --- I18N ------------------------------------------------------------------
LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("sw", "Kiswahili"), ("fr", "Français")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Africa/Nairobi"
USE_I18N = True
USE_TZ = True

# --- Static & media --------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
# Product files are stored OUTSIDE the public media root and only served through
# authorised, time-limited download links.
PROTECTED_MEDIA_ROOT = Path(env("PROTECTED_MEDIA_ROOT", BASE_DIR / "protected"))
STORAGE_BACKEND = env("STORAGE_BACKEND", "local")
DOWNLOAD_BACKEND = env("DOWNLOAD_BACKEND", "django")  # django | x-accel (nginx) | x-sendfile (Apache) | s3
X_ACCEL_PREFIX = "/protected-files/"

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "protected": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": str(PROTECTED_MEDIA_ROOT), "base_url": None},
    },
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
if STORAGE_BACKEND == "s3":
    STORAGES["default"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {"bucket_name": env("AWS_STORAGE_BUCKET_NAME"), "endpoint_url": env("AWS_S3_ENDPOINT_URL")},
    }
    STORAGES["protected"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": env("AWS_PRIVATE_BUCKET_NAME"),
            "endpoint_url": env("AWS_S3_ENDPOINT_URL"),
            "default_acl": "private",
            "querystring_auth": True,
            "querystring_expire": 300,
        },
    }

FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
MAX_PRODUCT_FILE_SIZE = int(env("MAX_PRODUCT_FILE_SIZE", 2 * 1024 * 1024 * 1024))  # 2 GB
UPLOAD_CHUNK_SIZE = 8 * 1024 * 1024
ALLOWED_PRODUCT_EXTENSIONS = [
    "zip", "rar", "7z", "tar", "gz", "pdf", "apk", "aab", "ipa", "php", "js", "css", "html",
    "psd", "ai", "fig", "xd", "sketch", "mp3", "wav", "mp4", "mov", "webm", "glb", "gltf",
    "fbx", "obj", "blend", "svg", "png", "jpg", "jpeg", "ttf", "otf", "woff2", "json", "txt",
    "md", "epub", "py",
]

# --- Email -----------------------------------------------------------------
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "Codexa <no-reply@codexa.local>")
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", 587))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", EMAIL_PORT == 465)  # port 465 = implicit SSL
EMAIL_USE_TLS = False if EMAIL_USE_SSL else env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = int(env("EMAIL_TIMEOUT", 20))
if EMAIL_BACKEND.endswith("smtp.EmailBackend") and not EMAIL_HOST:
    # No mail server configured yet: log emails instead of crashing the request.
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# --- Celery ----------------------------------------------------------------
CELERY_BROKER_URL = env("CELERY_BROKER_URL") or REDIS_URL or "memory://"
CELERY_RESULT_BACKEND = None
CELERY_TASK_ALWAYS_EAGER = not (env("CELERY_BROKER_URL") or REDIS_URL)
CELERY_TASK_EAGER_PROPAGATES = False
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    "release-vendor-earnings": {"task": "apps.finance.tasks.release_matured_earnings", "schedule": timedelta(hours=1)},
    "support-expiry-reminders": {"task": "apps.licensing.tasks.remind_support_expiry", "schedule": crontab(hour=8, minute=0)},
    "scheduled-payouts": {"task": "apps.finance.tasks.run_scheduled_payouts", "schedule": crontab(hour=6, minute=0)},
    "abandoned-carts": {"task": "apps.orders.tasks.notify_abandoned_carts", "schedule": timedelta(hours=1)},
    "expire-licences": {"task": "apps.licensing.tasks.expire_licences", "schedule": timedelta(hours=6)},
    "subscription-renewals": {"task": "apps.marketing.tasks.process_subscription_expiry", "schedule": timedelta(hours=6)},
    "expire-pending-payments": {"task": "apps.payments.tasks.expire_stale_payments", "schedule": timedelta(minutes=15)},
    "sync-exchange-rates": {"task": "apps.core.tasks.sync_exchange_rates", "schedule": timedelta(hours=6)},
    "renew-subscriptions": {"task": "apps.marketing.tasks.renew_subscriptions", "schedule": timedelta(hours=1)},
    "refresh-reputations": {"task": "apps.vendors.tasks.refresh_reputations", "schedule": timedelta(hours=24)},
    "expire-sandboxes": {"task": "apps.sandboxes.tasks.expire_sandboxes", "schedule": timedelta(minutes=5)},
    "retry-webhooks": {"task": "apps.api.tasks.retry_failed_webhooks", "schedule": timedelta(minutes=10)},
}
# --- AI (Claude) ------------------------------------------------------------
# Credentials resolve from ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN / an `ant auth login` profile).
# Without credentials every AI feature falls back to non-AI heuristics.
AI_ENABLED = env_bool("AI_ENABLED", True)
AI_MODEL = env("AI_MODEL", "claude-opus-5-5")
AI_DAILY_VENDOR_LIMIT = int(env("AI_DAILY_VENDOR_LIMIT", 40))   # assistant/docs/translate calls per vendor per day
AI_SEARCH_PER_IP_HOURLY = int(env("AI_SEARCH_PER_IP_HOURLY", 30))
OSV_API_URL = env("OSV_API_URL", "https://api.osv.dev/v1/querybatch")   # open-source vulnerability database
SANDBOX_DAILY_LIMIT_PER_USER = int(env("SANDBOX_DAILY_LIMIT_PER_USER", 3))

EXCHANGE_RATE_URL = env("EXCHANGE_RATE_URL", "https://open.er-api.com/v6/latest/{base}")

# --- REST framework --------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.api.authentication.APIKeyAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticatedOrReadOnly"],
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 24,
    "DEFAULT_VERSIONING_CLASS": "rest_framework.versioning.URLPathVersioning",
    "ALLOWED_VERSIONS": ["v1"],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
        "rest_framework.throttling.ScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {"anon": "120/min", "user": "600/min", "licence": "60/min", "webhook": "600/min"},
}

# --- Payments --------------------------------------------------------------
BASE_CURRENCY = "USD"
PAYMENT_GATEWAYS = {
    "mpesa": "apps.payments.gateways.mpesa.MpesaGateway",
    "stripe": "apps.payments.gateways.stripe_gateway.StripeGateway",
    "paypal": "apps.payments.gateways.paypal.PayPalGateway",
    "bank": "apps.payments.gateways.bank.BankTransferGateway",
    "sandbox": "apps.payments.gateways.sandbox.SandboxGateway",
}
MPESA = {
    "ENV": env("MPESA_ENV", "sandbox"),
    "CONSUMER_KEY": env("MPESA_CONSUMER_KEY", ""),
    "CONSUMER_SECRET": env("MPESA_CONSUMER_SECRET", ""),
    "SHORTCODE": env("MPESA_SHORTCODE", "174379"),
    "PASSKEY": env("MPESA_PASSKEY", ""),
    "TILL_NUMBER": env("MPESA_TILL_NUMBER", ""),
    "CALLBACK_URL": env("MPESA_CALLBACK_URL", ""),
    "B2C_INITIATOR": env("MPESA_B2C_INITIATOR", ""),
    "B2C_SECURITY_CREDENTIAL": env("MPESA_B2C_SECURITY_CREDENTIAL", ""),
}
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", "")
PAYPAL = {"ENV": env("PAYPAL_ENV", "sandbox"), "CLIENT_ID": env("PAYPAL_CLIENT_ID", ""), "CLIENT_SECRET": env("PAYPAL_CLIENT_SECRET", "")}
SMS = {"USERNAME": env("AT_USERNAME", "sandbox"), "API_KEY": env("AT_API_KEY", ""), "SENDER_ID": env("AT_SENDER_ID", "")}
CLAMD_HOST = env("CLAMD_HOST", "")
CLAMD_PORT = int(env("CLAMD_PORT", 3310))
GOOGLE_ANALYTICS_ID = env("GOOGLE_ANALYTICS_ID", "")
GOOGLE_SITE_VERIFICATION = env("GOOGLE_SITE_VERIFICATION", "")

# --- Logging ---------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}
