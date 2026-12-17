"""Django settings shared by local development and the container."""
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("CRM_DATA_DIR", BASE_DIR.parent / "data")).resolve()
DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)


def secret_key():
    key = os.environ.get("CRM_SECRET_KEY")
    if not key:
        path = DATA_DIR / "django.secret"
        try:
            with open(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
                f.write(secrets.token_urlsafe(64))
        except FileExistsError:
            pass
        key = path.read_text(encoding="ascii").strip()
    if len(key) < 50:
        raise ImproperlyConfigured("请为 Django 配置至少 50 个字符的随机密钥。")
    return key


SECRET_KEY = secret_key()
DEBUG = False
LOCAL_SETUP = False
PUBLIC_URL = os.getenv("CRM_PUBLIC_URL", "http://127.0.0.1:8765").rstrip("/")
_origin = urlsplit(PUBLIC_URL)
_local = _origin.hostname in ("localhost", "127.0.0.1")
if (
    not _origin.hostname or _origin.username is not None or _origin.password is not None
    or _origin.path or _origin.query or _origin.fragment
    or _origin.scheme not in (("http", "https") if _local else ("https",))
    or any(c.isspace() for c in PUBLIC_URL)
):
    raise ImproperlyConfigured("CRM_PUBLIC_URL 应为 HTTPS 站点根地址，只有本机测试可用 HTTP。")
ALLOWED_HOSTS = ["127.0.0.1", "localhost"] if _local else [_origin.hostname]
SECURE_SSL_REDIRECT = _origin.scheme == "https"
if SECURE_SSL_REDIRECT:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT
SESSION_COOKIE_NAME = "crm_session"
CSRF_COOKIE_NAME = "crm_csrf"
SESSION_COOKIE_AGE = 12 * 60 * 60
SECURE_REFERRER_POLICY = "same-origin"
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "routing",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": DATA_DIR / "rules.sqlite3",
    "OPTIONS": {"timeout": 15, "transaction_mode": "IMMEDIATE"},
}}
if os.getenv("CRM_MIHOMO"):
    # The integration test receives concurrent provider requests. Use separate
    # connections like the real server instead of sharing an in-memory connection.
    DATABASES["default"]["TEST"] = {"NAME": DATA_DIR / f"test-{secrets.token_hex(8)}.sqlite3"}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + name}
    for name in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAdminUser"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "UNAUTHENTICATED_USER": None,
}
LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Hong_Kong"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
