import io
import json
import os
import subprocess
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import yaml

from dispatch import sync


TOKEN = "t" * 43
ORIGIN = "https://platform.example:8443"


def manifest(name="Google", revision=1):
    return {"schema": 2, "revision": revision,
            "groups": [{"key": "google", "name": name, "priority": 10}]}


class TransportTests(TestCase):
    @patch("dispatch.sync.http.client.HTTPSConnection")
    def test_direct_authenticated_get_no_upload(self, connect):
        client = connect.return_value
        response = client.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps(manifest()).encode()
        with patch.dict(os.environ, {"HTTPS_PROXY": "http://proxy.invalid"}):
            self.assertEqual(sync.fetch_manifest(ORIGIN, TOKEN), manifest())
        connect.assert_called_once_with("platform.example", 8443, timeout=15)
        client.request.assert_called_once_with("GET", "/v2/manifest.json", headers={
            "Authorization": f"Bearer {TOKEN}", "Accept": "application/json",
            "Cache-Control": "no-cache, no-store",
        })
        client.close.assert_called_once()

    @patch("dispatch.sync.http.client.HTTPConnection")
    def test_loopback_redirect_never_followed(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 302
        with self.assertRaises(sync.SyncError):
            sync.fetch_manifest("http://127.0.0.1:8876", TOKEN)
        connect.assert_called_once_with("127.0.0.1", 8876, timeout=15)
        connect.return_value.request.assert_called_once()
        response.read.assert_not_called()

    @patch("dispatch.sync.http.client.HTTPSConnection")
    @patch("dispatch.sync.http.client.HTTPConnection")
    def test_invalid_origin_never_sends_token(self, plain, tls):
        for url in ("http://platform.example", "http://localhost.evil", "file:///etc/hosts",
                    "https://user@host", ORIGIN + "/path", ORIGIN + "?key=1", ORIGIN + "#tag"):
            with self.subTest(url=url), self.assertRaises(sync.SyncError):
                sync.fetch_manifest(url, TOKEN)
        plain.assert_not_called()
        tls.assert_not_called()

    @patch("dispatch.sync.http.client.HTTPSConnection")
    def test_malformed_or_oversized_manifest(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 200
        for body in (b"0" * 1048577, b"[]", b"{}", json.dumps(manifest(revision=True)).encode()):
            response.read.return_value = body
            with self.assertRaises(sync.SyncError):
                sync.fetch_manifest(ORIGIN, TOKEN)


class StagingTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / "base.yaml"
        self.out = self.root / "candidate.yaml"
        self.bak = self.root / "candidate.yaml.bak"
        self.core = self.root / "test-core"
        self.core.touch()
        self.token = self.root / "credential"
        self.token.write_text(TOKEN, encoding="ascii")
        (self.root / "providers").mkdir()
        (self.root / "providers/nodes.yaml").write_bytes(b"proxies: []")
        self.cache = self.root / "rules/crm-v2-google.yaml"
        self.cache.parent.mkdir()
        self.cache.write_bytes(b"stale")
        self.original = b"proxy-providers:\n  wd: {type: file, path: ./providers/nodes.yaml}\n"
        self.base.write_bytes(self.original)
        self.args = SimpleNamespace(base=self.base, origin=ORIGIN, mihomo=self.core,
                                    output=self.out, token_file=self.token, home=None)
        self.argv = ["--base", str(self.base), "--origin", ORIGIN, "--mihomo", str(self.core),
                     "--output", str(self.out), "--token-file", str(self.token)]
        self.enterContext(patch.object(sync, "merge_profile", side_effect=self.merge))
        self.fetch = self.enterContext(patch.object(sync, "fetch_manifest", return_value=manifest()))
        self.validator = self.enterContext(patch.object(subprocess, "run", side_effect=self.validate))

    def merge(self, base, plan, origin, token):
        self.assertEqual((origin, token), (ORIGIN, TOKEN))
        return {
            **base, "proxy-groups": plan["groups"],
            "rule-providers": {"test": {"type": "http", "path": "./rules/crm-v2-google.yaml"}},
            "secret": token,
        }

    def validate(self, cmd, **kwargs):
        folder = Path(cmd[3])
        self.assertEqual(cmd[:3], [str(self.core.resolve()), "-t", "-d"])
        self.assertEqual(cmd[4], "-f")
        self.assertEqual(Path(cmd[5]).parent, folder)
        self.assertNotEqual(folder, self.root)
        self.assertEqual(kwargs["cwd"], folder)
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertFalse(any(k.lower().endswith("_proxy") for k in kwargs["env"]))
        self.assertFalse((folder / "rules/crm-v2-google.yaml").exists())
        self.assertEqual((folder / "providers/nodes.yaml").read_bytes(), b"proxies: []")
        self.assertEqual(yaml.safe_load(Path(cmd[5]).read_bytes())["secret"], TOKEN)
        return SimpleNamespace(returncode=0)

    def test_first_stage_unchanged_then_replace_and_backup(self):
        self.assertEqual(sync.sync_once(self.args), (1, True))
        first = self.out.read_bytes()
        self.assertFalse(Path(self.validator.call_args.args[0][3]).exists())
        self.assertEqual(sync.sync_once(self.args), (1, False))
        self.validator.assert_called_once()
        self.assertFalse(self.bak.exists())
        self.fetch.return_value = manifest("New", 2)
        self.assertEqual(sync.sync_once(self.args), (2, True))
        self.assertEqual(self.bak.read_bytes(), first)
        self.assertEqual(yaml.safe_load(self.out.read_bytes())["proxy-groups"][0]["name"], "New")
        self.assertEqual(self.base.read_bytes(), self.original)
        self.assertEqual(self.cache.read_bytes(), b"stale")
        if os.name != "nt":
            self.assertEqual(self.out.stat().st_mode & 0o077, 0)

    def test_no_overwrite_of_base_cache_or_user_files(self):
        self.out.write_bytes(b"manual changes")
        self.bak.write_bytes(b"manual backup")
        for dest in (self.base, self.cache, self.out):
            with self.subTest(dest=dest.name), self.assertRaises(sync.SyncError):
                sync.sync_once(SimpleNamespace(**{**vars(self.args), "output": dest}))
        self.assertEqual(self.out.read_bytes(), b"manual changes")
        self.out.unlink()
        with self.assertRaises(sync.SyncError):
            sync.sync_once(self.args)
        self.assertEqual(self.bak.read_bytes(), b"manual backup")
        self.validator.assert_not_called()

    def test_missing_and_unsafe_local_inputs_are_rejected(self):
        for path in ("missing.yaml", "../escape", "rules/crm-v2-google.yaml"):
            self.base.write_text(f"proxy-providers:\n  wd: {{type: file, path: {path}}}", encoding="utf8")
            with self.assertRaises(sync.SyncError):
                sync.sync_once(self.args)
        self.validator.assert_not_called()

    def test_prevent_candidate_from_claiming_future_cache_path(self):
        self.cache.unlink()
        self.args.output = self.cache
        with self.assertRaises(sync.SyncError):
            sync.sync_once(self.args)
        self.assertFalse(self.cache.exists())
        self.validator.assert_not_called()

    def test_user_edit_during_validation_not_lost(self):
        sync.sync_once(self.args)
        self.fetch.return_value = manifest("New", 2)

        def edit(*args, **kwargs):
            self.out.write_bytes(b"user edit")
            return SimpleNamespace(returncode=0)

        self.validator.side_effect = edit
        with self.assertRaises(sync.SyncError):
            sync.sync_once(self.args)
        self.assertEqual(self.out.read_bytes(), b"user edit")

    def test_failed_validation_or_fetch_preserves_last_file_and_redacts_logs(self):
        sync.sync_once(self.args)
        good = self.out.read_bytes()
        self.fetch.return_value = manifest("New", 2)
        self.validator.side_effect = None
        self.validator.return_value = Mock(returncode=1)
        logs = io.StringIO()
        with redirect_stdout(logs), redirect_stderr(logs):
            self.assertEqual(sync.main(self.argv), 1)
            self.fetch.side_effect = ValueError(TOKEN)
            self.assertEqual(sync.main(self.argv), 1)
        self.assertNotIn(TOKEN, logs.getvalue())
        self.assertEqual(self.out.read_bytes(), good)
        self.assertFalse(self.bak.exists())

    def test_watch_retries_in_five_minutes(self):
        self.fetch.side_effect = [TimeoutError(), manifest()]
        with patch.object(sync.time, "sleep", side_effect=[None, KeyboardInterrupt()]) as sleep:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(sync.main(self.argv + ["--watch"]), 130)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], [300, 300])
        self.assertTrue(self.out.exists())

    def test_failed_atomic_replace_leaves_candidate_readable(self):
        sync.sync_once(self.args)
        good = self.out.read_bytes()
        self.fetch.return_value = manifest("New", 2)
        replace = os.replace

        def fail_write(src, dst):
            if dst == self.out:
                raise PermissionError()
            replace(src, dst)

        with patch.object(os, "replace", side_effect=fail_write), self.assertRaises(PermissionError):
            sync.sync_once(self.args)
        self.assertEqual(self.out.read_bytes(), good)
        self.assertEqual(self.bak.read_bytes(), good)
