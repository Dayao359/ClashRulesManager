import json
import shutil
import subprocess
from unittest import skipUnless

import yaml
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from routing.models import Binding, Device, Policy, Release, Rule
from routing.releases import import_verge_domains
from routing.verge import imported_matches, verge_script


class VergeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(username="owner")
        self.client.force_login(self.user)
        self.url = reverse("admin:device_windows")
        self.data = {"name": "Windows QA", "policies": list(Policy.objects.values_list("id", flat=True))}
        self.item = {"policy": "openai", "kind": "DOMAIN-SUFFIX", "value": "shared.test"}

    def test_windows_permissions_and_csrf(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.user)
        self.assertEqual(c.post(self.url, self.data).status_code, 403)
        self.client.force_login(User.objects.create_user(username="staff", is_staff=True))
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertFalse(Device.objects.exists())

    def test_quick_setup_validates_and_issues_only_once(self):
        self.assertContains(self.client.get(reverse("admin:routing_device_changelist")), self.url)
        self.assertContains(self.client.get(self.url), " checked", count=9)
        self.client.post(self.url, {"name": "bad"})
        self.assertFalse(Device.objects.exists())
        r = self.client.post(self.url, self.data)
        self.assertContains(r, "复制脚本")
        self.assertIn("no-store", r["Cache-Control"])
        device = Device.objects.get()
        self.assertEqual(device.bindings.count(), 9)
        token = yaml.safe_load(r.context["config"])["rule-providers"]["crm-direct"]["header"]["Authorization"][0].split()[1]
        self.assertIn(token, r.context["script"])
        self.assertEqual(Device.digest(token), device.token_hash)
        self.assertNotContains(self.client.post(self.url, self.data), token)
        issue = reverse("admin:device_issue", args=(device.pk,))
        self.assertNotContains(self.client.get(issue), token)
        self.assertEqual(self.client.post(issue, {"confirm": "yes", "issued": ""}).status_code, 302)
        self.assertEqual(Device.objects.get().token_hash, device.token_hash)

    def test_only_migrated_domains_are_suppressed_after_removal(self):
        version = Release.objects.first().pk
        with self.assertRaises(ValidationError):
            import_verge_domains([{**self.item, "kind": "IP-CIDR", "value": "10.0.0.0/8"}], expected_version=version)
        import_verge_domains([self.item], expected_version=version)
        with self.assertRaises(ValidationError):
            import_verge_domains([{**self.item, "value": "new.test"}], expected_version=version)
        Rule.objects.get().delete()
        self.assertEqual(imported_matches(), [["openai", "DOMAIN-SUFFIX", "shared.test"]])

    @skipUnless(shutil.which("node"), "JavaScript checks require Node.js")
    def test_verge_matches_and_mapping(self):
        name = 'My "group"'
        dev = Device.objects.create(name="one")
        for key in ("direct", "openai"):
            Binding.objects.create(device=dev, policy=Policy.objects.get(key=key),
                                   target=name if key=="openai" else "")
        script = verge_script(dev.bindings.select_related("policy"), "https://example.test", "dummy",
                              [["openai","DOMAIN-SUFFIX","shared.test"], ["github","DOMAIN","private.test"]])
        self.assertNotIn("private.test", script)
        rules = ["DOMAIN-SUFFIX,local,DIRECT", "PROCESS-NAME,example.exe,"+name,
                 "DOMAIN-SUFFIX,shared.test,"+name, "DOMAIN-SUFFIX,shared.test,DIRECT", "MATCH,DIRECT"]
        original = {"proxy-groups": [{"name": name}], "rules": rules, "dns": {"enable": True}}
        incompatible = {**original, "proxy-groups": []}
        conflict = {**original, "rule-providers": {"crm-openai": {"type": "file"}}}
        code = script + """
const inputs = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(inputs.map(config => main(main(config)))));
"""
        out = subprocess.run([shutil.which("node"), "-e", code],
                             input=json.dumps([original, incompatible, conflict]),
                             capture_output=True, text=True, timeout=10, check=True)
        result, skipped, untouched = json.loads(out.stdout)
        self.assertEqual(skipped, incompatible)
        self.assertEqual(untouched, conflict)
        self.assertEqual(result["rules"], [rules[0], "RULE-SET,crm-direct,DIRECT,no-resolve", rules[1],
                         "RULE-SET,crm-openai,"+name+",no-resolve", *rules[3:]])
        self.assertEqual(result["dns"], original["dns"])
        self.assertEqual(result["rule-providers"]["crm-openai"]["interval"], 300)
