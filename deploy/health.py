"""Check Waitress, HTTPS URL handling and a collected static asset over loopback."""
import http.client
import os
from urllib.parse import urlsplit

host = urlsplit(os.environ["CRM_PUBLIC_URL"]).netloc
with_host = {"Host": host}
for path in ("/admin/login/", "/static/routing/manager.css"):
    conn = http.client.HTTPConnection("127.0.0.1", 8765, timeout=2)
    try:
        conn.request("GET", path, headers=with_host)
        response = conn.getresponse()
        if response.status != 200 or not response.read(1):
            raise SystemExit(f"{path} returned {response.status}")
    finally:
        conn.close()
