"""End-to-end preview using only a disposable loopback core and two fake nodes."""
import argparse
import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import yaml

from .sync import SyncError, sync_once


class Preview:
    """This adapter owns its child process. It can never target an existing controller."""

    def __init__(self, root, origin, token_file, core):
        if not re.fullmatch(
                r"http://127\.0\.0\.1:[0-9]{1,5}", origin):
            raise SyncError("预览仅允许本机回环地址。")
        self.args = SimpleNamespace(base=root / "base.yaml", output=root / "candidate.yaml",
                                    home=root, origin=origin, token_file=token_file, mihomo=core)
        self.child = None
        self.secret = secrets.token_urlsafe(32)
        self.selected = {}
        self.loaded = None
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        providers = root / "providers"
        providers.mkdir()
        (providers / "nodes.yaml").write_text(yaml.safe_dump({"proxies": [
            dict(name="demo-A", type="http", server="127.0.0.1", port=9),
            dict(name="demo-B", type="http", server="127.0.0.1", port=9),
        ]}), encoding="utf-8")
        self.args.base.write_text(yaml.safe_dump({
            "external-controller": f"127.0.0.1:{self.port}", "secret": self.secret,
            "mode": "rule", "allow-lan": False, "log-level": "silent",
            "tun": {"enable": False}, "dns": {"enable": False}, "find-process-mode": "off",
            "proxy-providers": {"local": {"type": "file", "path": "./providers/nodes.yaml"}},
            "rules": ["DOMAIN-SUFFIX,local,DIRECT", "MATCH,DIRECT"],
        }), encoding="utf-8")

    def call(self, path, data=None):
        if self.child is None or self.child.poll() is not None:
            raise SyncError("预览内核未运行。")
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            client.request("GET" if data is None else "PUT", path,
                           None if data is None else json.dumps(data),
                           headers={"Authorization": "Bearer " + self.secret,
                                    "Content-Type": "application/json"})
            res = client.getresponse()
            if not 200 <= res.status < 300:
                raise SyncError("预览内核拒绝请求。")
            raw = res.read()
            return json.loads(raw) if raw else None
        finally:
            client.close()

    def start(self):
        args = self.args
        env = {k: v for k, v in os.environ.items()
               if not k.lower().endswith("_proxy") and not k.upper().startswith(("CLASH_", "MIHOMO_"))}
        self.child = subprocess.Popen(
            [str(args.mihomo.resolve()), "-d", str(args.home), "-f", str(args.output)],
            cwd=args.home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for _ in range(100):
            try:
                self.call("/version")
                return
            except OSError:
                time.sleep(0.05)
        raise SyncError("预览内核超时。")

    def stop(self):
        if self.child is not None:
            if self.child.poll() is None:
                self.child.terminate()
                self.child.wait(timeout=8)
            self.child = None

    def mapping(self):
        return {r["payload"]: r["proxy"] for r in self.call("/rules")["rules"]
                if r["type"] == "RuleSet" and r["payload"].startswith("crm-v2-")}

    def tick(self):
        revision, _ = sync_once(self.args)
        data = self.args.output.read_bytes()
        if self.child is not None and self.child.poll() is not None:
            self.stop()
        if self.child is not None and data == self.loaded:
            return revision, False
        if self.child is not None:
            proxies = self.call("/proxies")["proxies"]
            for key, name in self.mapping().items():
                if "now" in proxies.get(name, {}):
                    self.selected[key] = proxies[name]["now"]
        try:
            if self.child is None:
                self.start()
            else:
                self.call("/configs?force=true", {"path": str(self.args.output)})
            self.check_and_select(data)
        except Exception:
            self.stop()
            if self.loaded:
                self.args.output.write_bytes(self.loaded)
                self.start()
                self.check_and_select(self.loaded)
            raise
        self.loaded = data
        return revision, True

    def check_and_select(self, data):
        pairs = [(parts[1], parts[2]) for r in yaml.safe_load(data)["rules"]
                 if (parts := r.split(","))[0] == "RULE-SET"]
        if list(self.mapping().items()) != pairs:
            raise SyncError("实际规则顺序或目标与新版本不一致。")
        proxies = self.call("/proxies")["proxies"]
        restored = set()
        for key, name in pairs:
            if name in ("DIRECT", "REJECT") or name in restored:
                continue
            if proxies[name]["all"] != ["demo-A", "demo-B"]:
                raise SyncError("本地测试节点未能加载。")
            if self.selected.get(key) in proxies[name]["all"]:
                self.call("/proxies/" + quote(name, safe=""), {"name": self.selected[key]})
                restored.add(name)


def main():
    parser = argparse.ArgumentParser(description="以独立的虚拟节点演示策略组变更，不接管任何实际流量。")
    parser.add_argument("--origin", default="http://127.0.0.1:8876")
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--mihomo", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="crm-lab-") as folder:
        preview = Preview(Path(folder).resolve(), args.origin, args.token_file, args.mihomo)
        try:
            while True:
                try:
                    revision, changed = preview.tick()
                    if changed:
                        print(f"已加载版本 {revision}，规则集 {len(preview.mapping())} 个。", flush=True)
                except Exception:
                    print("预览同步失败，检查本机服务、凭据和测试内核。", flush=True)
                time.sleep(5)
        except KeyboardInterrupt:
            pass
        finally:
            preview.stop()


if __name__ == "__main__":
    main()
