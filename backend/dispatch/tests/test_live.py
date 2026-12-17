"""Exercise the actual Django admin, HTTP client, providers, and disposable core."""
import os
import tempfile
import time
from pathlib import Path
from unittest import skipUnless

from django.contrib.auth.models import User
from django.test import LiveServerTestCase
from django.urls import reverse

from dispatch.lab import Preview
from dispatch.layouts import current
from dispatch.sync import SyncError
from routing.models import Device, Policy, Rule


@skipUnless(os.environ.get("CRM_MIHOMO"), "需要 CRM_MIHOMO")
class RealGroupTests(LiveServerTestCase):
    host = "127.0.0.1"
    # The initial policies and dispatch revision come from data migrations.
    # Restore them after each LiveServerTestCase database flush.
    serialized_rollback = True

    def post(self, action, *args, **fields):
        result = self.client.post(reverse("dispatch:" + action, args=args), dict(revision=current().pk, **fields))
        self.assertEqual(result.status_code, 302)
        return current().pk

    def test_full_cycle(self):
        self.client.force_login(User.objects.create_superuser(username="isolated"))
        new = self.client.post("/v2/clients/new/", {"revision":current().pk, "name":"演示手机", "groups":["google"]})
        self.assertEqual(new.status_code, 200)
        d = Device.objects.get(name="演示手机")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        credentials = root / "credential"
        credentials.write_text(new.context["token"], encoding="utf-8")
        preview = Preview(root, self.live_server_url, credentials, Path(os.environ["CRM_MIHOMO"]))
        self.addCleanup(preview.stop)
        before = preview.args.base.read_bytes()
        nodes = root / "providers" / "nodes.yaml"
        local = nodes.read_bytes()
        preview.tick()
        self.assertEqual(preview.mapping(), {"crm-v2-google":"Google"})
        for key, name in (("x","X"),("reddit","Reddit"),("telegram","Telegram")):
            version = self.post("add", key=key, name=name, priority=100, devices=[d.pk])
        Rule.objects.create(policy=Policy.objects.get(key="x"), value="x.example")
        self.assertEqual(preview.tick(), (version, True))
        self.assertEqual(preview.mapping(), {"crm-v2-google":"Google","crm-v2-x":"X",
                                              "crm-v2-reddit":"Reddit","crm-v2-telegram":"Telegram"})
        for _ in range(60):
            info = preview.call("/providers/rules")["providers"].get("crm-v2-x", {})
            if info.get("ruleCount") == 1:
                break
            time.sleep(.05)
        self.assertEqual(info.get("ruleCount"), 1)
        preview.call("/proxies/X", {"name":"demo-B"})
        self.post("edit", "x", name="X-Mobile", priority=5, devices=[d.pk])
        preview.tick()
        self.assertEqual(list(preview.mapping().values())[0], "X-Mobile")
        self.assertEqual(preview.call("/proxies")["proxies"]["X-Mobile"]["now"], "demo-B")
        self.post("archive", "x")
        preview.tick()
        self.assertNotIn("X-Mobile", preview.call("/proxies")["proxies"])
        self.post("rollback", version)
        self.assertTrue(preview.tick()[1])
        self.assertEqual(preview.call("/proxies")["proxies"]["X"]["now"], "demo-B")
        self.assertFalse(preview.tick()[1])
        d.active = False
        d.save()
        with self.assertRaises(SyncError):
            preview.tick()
        self.assertEqual(preview.mapping()["crm-v2-x"], "X")
        self.assertEqual(before, preview.args.base.read_bytes())
        self.assertEqual(local, nodes.read_bytes())
