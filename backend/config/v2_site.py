"""Isolated HTTPS deployment behind the /v2/ location, never a local setup."""
from .production import *  # noqa: F403

INSTALLED_APPS = [*INSTALLED_APPS, "dispatch"]
ROOT_URLCONF = "config.v2_site_urls"
DISPATCH_SITE = True
STATIC_URL = "/v2/static/"
SESSION_COOKIE_NAME = "crm_v2_session"
CSRF_COOKIE_NAME = "crm_v2_csrf"
SESSION_COOKIE_PATH = CSRF_COOKIE_PATH = "/v2/"
LOGIN_REDIRECT_URL = "/v2/"
