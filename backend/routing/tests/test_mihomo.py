"""Opt-in test with a separate real Mihomo. No user profile, system proxy or TUN changes."""
import http.client
import json
import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import skipUnless

import yaml
from django.contrib.auth.models import User
from django.test import LiveServerTestCase
from django.urls import reverse

from routing.mihomo import snippet
from routing.models import Binding, Device, Policy, Release, Rule

CORE = os.environ.get("CRM_MIHOMO")
FIRST = "a.crm-check.test"
SECOND = "b.crm-check.test"


class Origin(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "8")
        self.end_headers()
        self.wfile.write(b"loopback")

    def log_message(self, *args):
        pass


def loopback_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@skipUnless(CORE, "设置 CRM_MIHOMO 后运行独立内核测试")
class RealMihomoTest(LiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="crm-core-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.api_port = loopback_port()
        self.proxy_port = loopback_port()
        self.secret = secrets.token_urlsafe(32)
        self.origin = ThreadingHTTPServer((self.host, 0), Origin)
        threading.Thread(target=self.origin.serve_forever, daemon=True).start()
        self.addCleanup(self.origin.server_close)
        self.addCleanup(self.origin.shutdown)
        self.device = Device.objects.create(name="隔离测试")
        # TransactionTestCase can flush the data migration between test cases.
        self.reject, _ = Policy.objects.get_or_create(key="reject", defaults={"target": "REJECT"})
        self.direct, _ = Policy.objects.get_or_create(key="direct", defaults={"target": "DIRECT"})
        if not Release.objects.exists():
            Release.objects.create(summary="测试基线", snapshot=[], enabled_count=0)
        self.client.force_login(User.objects.create_superuser(username="integration"))
        for policy in (self.reject, self.direct):
            Binding.objects.create(device=self.device, policy=policy)
        self.key = self.device.issue_token()
        self.process = None
        self.addCleanup(self.stop)

    def start(self, interval, offline=False):
        base = self.live_server_url if not offline else f"http://127.0.0.1:{loopback_port()}"
        config = yaml.safe_load(snippet(
            self.device.bindings.select_related("policy"), base, self.key, interval=interval
        ))
        config.update({
            "mode": "rule", "allow-lan": False, "mixed-port": self.proxy_port,
            "external-controller": f"127.0.0.1:{self.api_port}", "secret": self.secret,
            "tun": {"enable": False}, "dns": {"enable": False},
            "ipv6": False, "log-level": "warning", "find-process-mode": "off",
            "hosts": {FIRST: "127.0.0.1", SECOND: "127.0.0.1"},
        })
        config["rules"].append("MATCH,DIRECT")
        path = self.root / "config.yaml"
        path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        env = {k: v for k, v in os.environ.items()
               if not k.lower().endswith("_proxy") and not k.startswith(("CLASH_", "MIHOMO_"))}
        self.process = subprocess.Popen(
            [CORE, "-d", str(self.root), "-f", str(path)], cwd=self.root, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.wait_for("内核就绪", lambda: len(self.counts()) == 2, timeout=15)

    def stop(self):
        if self.process is not None:
            self.process.terminate()
            self.process.wait(timeout=10)
            self.process = None

    def counts(self):
        conn = http.client.HTTPConnection(self.host, self.api_port, timeout=2)
        try:
            conn.request("GET", "/providers/rules", headers={"Authorization": "Bearer " + self.secret})
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            data = json.loads(response.read())
            return {k: v["ruleCount"] for k, v in data["providers"].items()}
        finally:
            conn.close()

    def gets_through(self, hostname):
        conn = http.client.HTTPConnection(self.host, self.proxy_port, timeout=2)
        try:
            conn.request("GET", f"http://{hostname}:{self.origin.server_port}/check",
                         headers={"Connection": "close"})
            response = conn.getresponse()
            return response.status == 200 and response.read() == b"loopback"
        except (http.client.RemoteDisconnected, ConnectionResetError):
            return False
        finally:
            conn.close()

    def wait_for(self, label, check, timeout=12):
        started = time.monotonic()
        while time.monotonic() - started < timeout:
            if self.process.poll() is not None:
                self.fail(f"内核提前退出，状态码 {self.process.returncode}")
            try:
                if check():
                    print(f"  {label}  {time.monotonic() - started:.1f}s", flush=True)
                    return
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(0.25 if timeout < 60 else 1)
        self.fail(f"{label} 超时，当前计数 {self.counts()}")

    def observed(self, reject, direct, first, second):
        revision = Release.objects.first().pk
        if self.device.bindings.filter(last_revision=revision).count() != 2:
            return False
        return (
            self.counts() == {"crm-reject": reject, "crm-direct": direct}
            and self.gets_through(FIRST) == first
            and self.gets_through(SECOND) == second
        )

    def test_sync(self):
        self.start(2)
        self.wait_for("空集合允许两个域名", lambda: self.observed(0, 0, True, True))
        record = {"value": FIRST, "policy": self.reject.pk, "enabled": "on", "position": 100,
                  "kind": "DOMAIN-SUFFIX"}
        response = self.client.post(reverse("admin:routing_rule_add"), record)
        self.assertEqual(response.status_code, 302)
        pk = Rule.objects.get().pk
        change_url = reverse("admin:routing_rule_change", args=(pk,))
        self.wait_for("新增后仅拒绝 A", lambda: self.observed(1, 0, False, True))
        record["value"] = SECOND
        self.assertEqual(self.client.post(change_url, record).status_code, 302)
        self.wait_for("修改后仅拒绝 B", lambda: self.observed(1, 0, True, False))
        record["policy"] = self.direct.pk
        self.assertEqual(self.client.post(change_url, record).status_code, 302)
        self.wait_for("改为直连并清空原集合", lambda: self.observed(0, 1, True, True))
        record["policy"] = self.reject.pk
        self.assertEqual(self.client.post(change_url, record).status_code, 302)
        self.wait_for("改回拒绝", lambda: self.observed(1, 0, True, False))
        remove_url = reverse("admin:routing_rule_delete", args=(pk,))
        self.assertEqual(self.client.post(remove_url, {"post": "yes"}).status_code, 302)
        self.wait_for("删除最后一条也能恢复", lambda: self.observed(0, 0, True, True))
        Rule.objects.create(value=FIRST, policy=self.reject)
        self.wait_for("写入有效缓存", lambda: self.observed(1, 0, False, True))
        self.stop()
        self.start(2, offline=True)
        self.wait_for("断开规则源后重启读取本地缓存", lambda: (
            self.counts().get("crm-reject") == 1
            and not self.gets_through(FIRST) and self.gets_through(SECOND)
        ))

    @skipUnless(os.getenv("CRM_TEST_300") == "1", "完整五分钟周期需显式启用")
    def test_five_minutes(self):
        self.start(300)
        self.wait_for("300 秒基线", lambda: self.observed(0, 0, True, True))
        started = time.monotonic()
        Rule.objects.create(value=SECOND, policy=self.reject)
        self.wait_for("300 秒自动更新", lambda: self.observed(1, 0, True, False), timeout=330)
        self.assertGreater(time.monotonic() - started, 285)
