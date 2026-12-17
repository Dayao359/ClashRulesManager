"""Loopback-only lab. This module is never imported by the V1 server."""
import os
import sys
import tempfile
from pathlib import Path

# Do not inherit deployment paths, credentials, hostname or cookies.
_workspace = Path(__file__).resolve().parents[2]
_preview = _workspace / "data" / "v2-preview"
if sys.argv[1:2] == ["test"]:
    # Each test run owns its secret and database, even across Windows users.
    _test_dir = tempfile.TemporaryDirectory(prefix="dispatch-tests-")
    _preview = Path(_test_dir.name)
if _preview.resolve() != _preview:
    raise RuntimeError("预览目录不能指向其他位置。")
os.environ["CRM_DATA_DIR"] = str(_preview)
os.environ["CRM_PUBLIC_URL"] = "http://127.0.0.1:8876"
os.environ.pop("CRM_SECRET_KEY", None)

from .settings import *  # noqa: E402,F403

INSTALLED_APPS = [*INSTALLED_APPS, "dispatch"]
ROOT_URLCONF = "config.v2_urls"
SESSION_COOKIE_NAME = "crm_preview_session"
CSRF_COOKIE_NAME = "crm_preview_csrf"
LOGIN_REDIRECT_URL = "/v2/"
