"""Container settings. TLS terminates at the existing Nginx server."""
from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403

if not SECURE_SSL_REDIRECT:
    raise ImproperlyConfigured("容器必须配置 HTTPS 根地址 CRM_PUBLIC_URL。")

# Waitress supplies the fixed HTTPS scheme. Do not trust client forwarding headers.
SECURE_PROXY_SSL_HEADER = None
SECURE_HSTS_SECONDS = 3600
MIDDLEWARE = [MIDDLEWARE[0], "whitenoise.middleware.WhiteNoiseMiddleware", *MIDDLEWARE[1:]]
WHITENOISE_ALLOW_ALL_ORIGINS = False
