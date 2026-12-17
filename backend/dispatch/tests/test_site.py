"""Check the deployed URL layout against an isolated Django test database."""
import secrets
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from dispatch.layouts import current
from routing.models import Binding, Device, Policy, Rule


@override_settings(ROOT_URLCONF="config.v2_site_urls", STATIC_URL="/v2/static/", DISPATCH_SITE=True)
class SiteIsolationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password = secrets.token_urlsafe(24)
        cls.manager = User.objects.create_superuser(username="site-manager", password=cls.password)

    def page(self, client, path):
        response = client.get(path)
        self.assertEqual(response.status_code, 200, path)
        html = response.content.decode()
        self.assertNotRegex(html, r"""(?:href|src|action)=["']/(?!v2/)""", path)
        self.assertIn("/v2/static/routing/manager.css", html)
        return response

    def test_login_csrf_and_admin_links_are_scoped(self):
        browser = Client(enforce_csrf_checks=True)
        response = browser.get("/v2/")
        self.assertEqual(response.status_code, 302)
        login = urlsplit(response.url)
        self.assertEqual(login.path, "/v2/admin/login/")
        self.assertEqual(parse_qs(login.query).get("next"), ["/v2/"])
        self.page(browser, response.url)
        result = browser.post(login.path, {
            "username": self.manager.username, "password": self.password, "next": "/v2/",
            "csrfmiddlewaretoken": browser.cookies[settings.CSRF_COOKIE_NAME].value,
        })
        self.assertRedirects(result, "/v2/")
        board = self.page(browser, "/v2/")
        self.assertContains(board, "/v2/admin/routing/rule/")
        self.assertContains(board, "/v2/groups/add/")
        self.assertContains(board, "/v2/static/dispatch/board.css")
        for path in ("clients/", "clients/new/", "admin/routing/rule/", "admin/routing/rule/add/"):
            with self.subTest(path=path):
                self.page(browser, "/v2/" + path)
        self.assertEqual(browser.post("/v2/groups/add/", {}).status_code, 403)
        browser.force_login(User.objects.create(username="staff-only", is_staff=True))
        self.assertEqual(browser.get("/v2/").status_code, 403)

    def test_legacy_endpoints_and_issuer_unavailable_even_to_manager(self):
        self.client.force_login(self.manager)
        device = Device.objects.create(name="旧版测试设备")
        Binding.objects.create(device=device, policy=Policy.objects.get(key="google"))
        device.issue_token()
        original = device.token_hash
        for path in ("/setup/", "/v2/setup/", "/admin/", "/admin/login/", "/rules/google.yaml",
                     "/v2/admin/routing/policy/", "/v2/admin/routing/policy/add/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)
        for suffix in ("", "windows/", f"{device.pk}/issue/"):
            path = "/v2/admin/routing/device/" + suffix
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)
                self.assertEqual(self.client.post(path, {"confirm": "yes"}).status_code, 404)
        device.refresh_from_db()
        self.assertEqual(device.token_hash, original)

    def test_rule_form_crud_stays_in_site(self):
        self.client.force_login(self.manager)
        base = "/v2/admin/routing/rule/"
        data = {
            "kind": "DOMAIN-SUFFIX", "value": "first.example", "enabled": "on",
            "policy": Policy.objects.get(key="google").pk, "position": 20, "_save": "保存",
        }
        self.assertRedirects(self.client.post(base + "add/", data), base)
        rule = Rule.objects.get(value=data["value"])
        path = f"{base}{rule.pk}/"
        self.page(self.client, path + "change/")
        data["value"] = "second.example"
        self.assertRedirects(self.client.post(path + "change/", data), base)
        rule.refresh_from_db()
        self.assertEqual(rule.value, data["value"])
        self.page(self.client, path + "delete/")
        self.assertRedirects(self.client.post(path + "delete/", {"post": "yes"}), base)
        self.assertFalse(Rule.objects.filter(pk=rule.pk).exists())

    def test_device_auth_and_group_lifecycle(self):
        self.client.force_login(self.manager)
        result = self.client.post("/v2/clients/new/", {
            "revision": current().pk, "name": "独立站测试设备", "groups": ["google"],
        })
        self.assertEqual(result.status_code, 200)
        device = Device.objects.get(name="独立站测试设备")
        token = result.context["token"]
        self.assertIn("no-store", result["Cache-Control"])
        self.assertNotContains(self.page(self.client, "/v2/"), token)
        client = Client(HTTP_AUTHORIZATION="Bearer " + token)
        manifest = "/v2/manifest.json"
        for path in (manifest, "/v2/rules/google.yaml"):
            self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(client.get(path).status_code, 200)
        self.assertEqual(client.get("/v2/").status_code, 302)
        rules = "/v2/rules/sample.yaml"
        self.assertEqual(client.get(rules).status_code, 401)

        def submit(suffix, **values):
            url = "/v2/groups/" + suffix
            self.assertContains(self.page(self.client, url), 'name="revision"')
            response = self.client.post(url, {"revision": current().pk, **values})
            self.assertRedirects(response, "/v2/")

        submit("add/", key="sample", name="Sample", priority=40, devices=[device.pk])
        Rule.objects.create(policy=Policy.objects.get(key="sample"), value="sample.example")
        self.assertContains(client.get(rules), "DOMAIN-SUFFIX,sample.example")
        submit("sample/edit/", name="新名称", priority=1, devices=[device.pk])
        self.assertEqual(client.get(manifest).json()["groups"][0]["name"], "新名称")
        submit("sample/archive/")
        self.assertEqual(client.get(rules).status_code, 401)
        submit("sample/restore/")
        self.assertContains(client.get(rules), "DOMAIN-SUFFIX,sample.example")

    def test_isolated_issuance_after_enrollment(self):
        self.client.force_login(self.manager)
        device = Device.objects.create(name="尚未启用")
        Binding.objects.create(device=device, policy=Policy.objects.get(key="google"))
        url = f"/v2/clients/{device.pk}/issue/"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.post("/v2/clients/", {"revision": current().pk, "devices": [device.pk]})
        self.assertContains(self.client.get("/v2/"), "待签发")
        self.assertContains(self.client.get(url), "确认签发")
        form = {"issued": "new", "revision": current().pk}
        response = self.client.post(url, form)
        token = response.context["token"]
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.post(url, form).status_code, 302)
        client = Client(HTTP_AUTHORIZATION="Bearer " + token)
        self.assertEqual(client.get("/v2/manifest.json").json()["groups"][0]["key"], "google")
        device.refresh_from_db()
        form["issued"] = device.issued_at.isoformat()
        self.client.post(url, form)
        self.assertEqual(client.get("/v2/manifest.json").status_code, 401)
