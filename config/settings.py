"""
Django settings for the institute platform.

Every environment-specific value is read from environment variables
(or a local, git-ignored `.env` file). See `.env.example` for the list.
Nothing secret is hard-coded here.
"""

import sys
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
# Read .env if present (local development). In Docker, compose also passes it via env_file.
environ.Env.read_env(BASE_DIR / ".env")

# --- Core -------------------------------------------------------------------

# No default: the app refuses to start without a secret key.
SECRET_KEY = env("DJANGO_SECRET_KEY")

# Safe default: debug is off unless explicitly turned on.
DEBUG = env.bool("DJANGO_DEBUG", default=False)

ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

# --- Applications -----------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Project apps (one per module, see CLAUDE.md)
    "apps.accounts",
    "apps.core",
    "apps.academics",
    "apps.fees",
    "apps.finance",
    "apps.dashboards",
    "apps.staff",
    "apps.students",
    "apps.documents",
    "apps.exams",
    "apps.scholarships",
]

# Test-only app (a small tenant model used by the core tests). Installed only for
# `manage.py test`, or when DJANGO_INCLUDE_TEST_APPS=True (to make its migrations).
TESTING = sys.argv[1:2] == ["test"]
if TESTING or env.bool("DJANGO_INCLUDE_TEST_APPS", default=False):
    INSTALLED_APPS += ["apps.core.tests.testapp"]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.accounts.language.UserLanguageMiddleware",  # each person's screen language
    "apps.accounts.session.SessionTimeLimitMiddleware",  # 2 h without activity, 12 h at most
    "apps.accounts.password.ForcePasswordChangeMiddleware",  # admin-set passwords must be changed
    "apps.core.middleware.TenantMiddleware",  # active institute + tenant scope
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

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
                "apps.core.navigation.menu",  # nav_items: the main menu for this person
                "apps.accounts.profile.profile",  # profile_items, profile: the profile menu (top right)
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# --- Database ---------------------------------------------------------------

DATABASES = {
    "default": env.db("DATABASE_URL"),
}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DJANGO_CONN_MAX_AGE", default=60)

# --- Portal mode: demo data or a blank database (docs/first-run.md) ---------
# PORTAL_MODE=demo (default) uses the database in DATABASE_URL. PORTAL_MODE=blank uses a separate database
# (that name + "_blank", made by scripts/blank-db.sh create) and a separate document bucket, to test the first
# run of a new organisation. Blank mode refuses to start unless DEBUG is on: never in production.
from config import portal_mode  # noqa: E402

BLANK_MODE, DATABASES["default"]["NAME"], _storage_bucket = portal_mode.resolve(
    env("PORTAL_MODE", default="demo"), debug=DEBUG, database_name=DATABASES["default"]["NAME"],
    bucket=env("STORAGE_BUCKET", default="institute-documents"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Authentication ---------------------------------------------------------

# Custom user model, created before the first migration. Login is by email.
AUTH_USER_MODEL = "accounts.User"

LOGIN_URL = "accounts:login"
LOGIN_URL_PATH = "/accounts/login/"

# Sign-in time limits for shared office computers (apps/accounts/session.py).
SESSION_IDLE_SECONDS = env.int("SESSION_IDLE_SECONDS", default=2 * 3600)
SESSION_MAX_SECONDS = env.int("SESSION_MAX_SECONDS", default=12 * 3600)
SESSION_COOKIE_AGE = SESSION_MAX_SECONDS
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "accounts:login"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --- Security ---------------------------------------------------------------

# Turn on in production (HTTPS). Off for local http://localhost.
SECURE_COOKIES = env.bool("DJANGO_SECURE_COOKIES", default=not DEBUG)
SESSION_COOKIE_SECURE = SECURE_COOKIES
CSRF_COOKIE_SECURE = SECURE_COOKIES
SESSION_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"

# --- Internationalisation ---------------------------------------------------

LANGUAGE_CODE = "en"
# English first; Hindi translations are added later (locale/hi/LC_MESSAGES/django.po).
LANGUAGES = [
    ("en", "English"),
    ("hi", "हिन्दी"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
FORMAT_MODULE_PATH = ["config.formats"]  # DD-MM-YYYY dates, Indian number grouping
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# --- Static files -----------------------------------------------------------

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# --- Student documents (private S3-compatible storage) ------------------------

_s3_options = {
    "bucket_name": _storage_bucket,  # "-blank" added in blank mode (portal mode above)
    "access_key": env("STORAGE_ACCESS_KEY", default=""),
    "secret_key": env("STORAGE_SECRET_KEY", default=""),
    "region_name": env("STORAGE_REGION", default="us-east-1"),
    "signature_version": "s3v4",
    "addressing_style": "path",
    "default_acl": None,  # bucket stays private; no public-read objects
    "querystring_auth": True,
    "file_overwrite": False,
}
STORAGES["documents"] = {  # used by the app to store and delete files
    "BACKEND": "storages.backends.s3.S3Storage",
    "OPTIONS": {**_s3_options, "endpoint_url": env("STORAGE_ENDPOINT", default="http://storage:8333")},
}
STORAGES["documents_links"] = {  # used only to sign short-lived links the browser can reach
    "BACKEND": "storages.backends.s3.S3Storage",
    "OPTIONS": {
        **_s3_options,
        "endpoint_url": env("STORAGE_PUBLIC_ENDPOINT", default="http://localhost:8333"),
    },
}

DOCUMENT_MAX_BYTES = env.int("DOCUMENT_MAX_BYTES", default=10 * 1024 * 1024)
DOCUMENT_MAX_IMAGE_SIDE = env.int("DOCUMENT_MAX_IMAGE_SIDE", default=8000)  # pixels, longer side
DOCUMENT_LINK_SECONDS = env.int("DOCUMENT_LINK_SECONDS", default=60)
DOCUMENT_ZIP_MAX_BYTES = env.int("DOCUMENT_ZIP_MAX_BYTES", default=100 * 1024 * 1024)  # bulk upload

if TESTING:
    # Tests never touch real storage.
    STORAGES["documents"] = {"BACKEND": "django.core.files.storage.InMemoryStorage"}
    STORAGES["documents_links"] = {"BACKEND": "apps.documents.tests.fakes.FakeLinkStorage"}

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Cash taken from one student in one day must stay below this (₹). Income-tax law limits cash receipts
# (₹2 lakh under the old Act's section 269ST). India has a new Income-tax Act: the CA must confirm the
# current rule and section before go-live. See docs/finance.md.
CASH_LIMIT_PER_DAY = env.int("CASH_LIMIT_PER_DAY", default=200000)
# Cheques, DDs and bank payments may be dated up to this many days back; cash only today.
PAYMENT_BACKDATE_DAYS = env.int("PAYMENT_BACKDATE_DAYS", default=30)

# --- Platform admin full access (building and demo only) --------------------
# Draft, changed by choice (docs/roles-and-tenancy.md). When on, the platform admin works as the chairman in the
# groups named in PLATFORM_ADMIN_FULL_ACCESS_GROUPS (short names), but only in groups marked as demo (Group.is_demo,
# set by seed_dev_data). Off unless the environment turns it on; an empty list covers nothing. Before real data,
# decide whether to switch it off for good (docs/LOCK-LATER.md).
PLATFORM_ADMIN_FULL_ACCESS = env.bool("PLATFORM_ADMIN_FULL_ACCESS", default=False)
PLATFORM_ADMIN_FULL_ACCESS_GROUPS = env.list("PLATFORM_ADMIN_FULL_ACCESS_GROUPS", default=[])
if TESTING:
    # Tests start with it off whatever .env says; tests that need it use override_settings.
    PLATFORM_ADMIN_FULL_ACCESS, PLATFORM_ADMIN_FULL_ACCESS_GROUPS = False, []
    # Tests start in demo mode whatever .env says (the test database is still a separate one); tests of blank
    # mode use override_settings(BLANK_MODE=True).
    BLANK_MODE = False
