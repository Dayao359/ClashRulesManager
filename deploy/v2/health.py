"""Test the standalone container without entering a real user's session."""
import http.client
import os
from urllib.parse import urlsplit

host = urlsplit(os.environ["CRM_PUBLIC_URL"]).netloc
for path, expected in (
    ("/v2/", 302), ("/v2/admin/login/", 200), ("/v2/static/dispatch/board.css", 200),
    ("/v2/manifest.json", 401),
    ("/v2/setup/", 404), ("/rules/google.yaml", 404),
):
    conn = http.client.HTTPConnection("127.0.0.1", 8765, timeout=2)
    try:
        conn.request("GET", path, headers={"Host": host})
        res = conn.getresponse()
        if res.status != expected or (expected == 200 and not res.read(1)):
            raise SystemExit(f"{path} returned {res.status}")
        if path == "/v2/" and not res.getheader("Location", "").startswith("/v2/admin/login/"):
            raise SystemExit("Unexpected login redirect")
    finally:
        conn.close()
