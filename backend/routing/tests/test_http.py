import json
import secrets

import yaml
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from routing.models import Binding, Device, Policy, Release, Rule


class ProviderTests(TestCase):
    def setUp(self):
        self.device = Device.objects.create(name="测试设备")
        self.policy = Policy.objects.get(key="openai")
        self.sub = Binding.objects.create(device=self.device, policy=self.policy, target="自定义")
        self.key = self.device.issue_token()
        self.url = "/rules/openai.yaml"

    def get(self, key, **headers):
        return self.client.get(self.url, HTTP_AUTHORIZATION=f"Bearer {key}", **headers)

    def test_scope_revocation_rotation_and_no_url_auth(self):
        for key in ("", "x", "é" * 43, "A" * 43):
            self.assertEqual(self.get(key).status_code, 401)
        self.assertEqual(self.client.get(self.url + "?token=" + self.key).status_code, 401)
        self.assertEqual(self.client.get(
            "/rules/github.yaml", HTTP_AUTHORIZATION=f"Bearer {self.key}").status_code, 401)
        self.assertIsNone(Binding.objects.get().last_request)
        new = self.device.issue_token()
        self.assertEqual(self.get(self.key).status_code, 401)
        self.assertEqual(self.get(new).status_code, 200)
        self.device.active = False
        self.device.save()
        self.assertEqual(self.get(new).status_code, 401)
        self.assertNotIn(new, self.device.token_hash)

    def test_only_rule_text_and_cache_revision(self):
        Rule.objects.create(policy=self.policy, value="demo.test", note="internal note")
        response = self.get(self.key)
        self.assertEqual(yaml.safe_load(response.content), {"payload": ["DOMAIN-SUFFIX,demo.test"]})
        self.assertNotIn(self.key, response.content.decode())
        self.assertEqual(response["Vary"], "Authorization")
        self.assertEqual(self.get(self.key, HTTP_IF_NONE_MATCH=response["ETag"]).status_code, 304)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.last_revision, Release.objects.first().pk)
        Rule.objects.get().delete()
        new = self.get(self.key, HTTP_IF_NONE_MATCH=response["ETag"])
        self.assertEqual(new.status_code, 200)
        self.assertEqual(yaml.safe_load(new.content), {"payload": []})
        self.assertNotEqual(response["ETag"], new["ETag"])

    def test_only_confirmed_post_returns_snippet(self):
        url = reverse("admin:device_issue", args=(self.device.pk,))
        self.assertEqual(self.client.get(url).status_code, 302)
        user = User.objects.create_superuser(username="admin")
        c = Client(enforce_csrf_checks=True)
        c.force_login(user)
        self.assertEqual(c.post(url, {"confirm": "yes"}).status_code, 403)
        self.client.force_login(user)
        self.assertNotContains(self.client.get(url), self.key)
        self.assertEqual(self.get(self.key).status_code, 200)
        response = self.client.post(url, {"confirm": "yes"})
        self.assertIn("no-store", response["Cache-Control"])
        config = yaml.safe_load(response.context["config"])
        header = config["rule-providers"]["crm-openai"]["header"]["Authorization"][0]
        self.assertEqual(self.client.get(self.url, HTTP_AUTHORIZATION=header).status_code, 200)
        self.assertEqual(self.get(self.key).status_code, 401)
        self.assertEqual(config["rules"], ["RULE-SET,crm-openai,自定义,no-resolve"])
        self.assertNotIn("proxies", config)


class AdminTests(TestCase):
    def test_navigation_only_links_to_lists(self):
        self.client.force_login(User.objects.create_superuser(username="manager"))
        for url in ("/admin/", "/admin/auth/", "/admin/routing/"):
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertNotContains(page, 'class="addlink"')
                self.assertNotContains(page, 'class="changelink"')
                self.assertContains(page, '<th scope="row"')
        for url in ("/admin/routing/rule/", "/admin/auth/user/", "/admin/auth/group/"):
            self.assertContains(self.client.get(url), 'class="addlink"', count=1)

    def test_shared_toolbar_preserves_cross_page_actions_and_auth_search(self):
        self.client.force_login(User.objects.create_superuser(username="manager"))
        users = self.client.get("/admin/auth/user/?q=manager")
        self.assertContains(users, 'class="crm-toolbar"')
        self.assertContains(users, 'id="changelist-search"', count=1)
        self.assertContains(users, 'value="delete_selected"')
        policy = Policy.objects.get(key="openai")
        Rule.objects.bulk_create([Rule(value=f"sample{i}.test", policy=policy) for i in range(31)])
        url = reverse("admin:routing_rule_changelist")
        listing = self.client.get(url)
        self.assertContains(listing, "全选 31 条")
        self.assertContains(listing, 'name="select_across"')
        self.assertContains(listing, 'class="crm-dropdown crm-transfer"')
        self.assertContains(listing, 'value="disable_rules"')
        response = self.client.post(url, {
            "action": "disable_rules", "index": "0", "select_across": "1",
            "_selected_action": str(Rule.objects.first().pk),
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Rule.objects.filter(enabled=True).exists())

    def test_empty_and_populated_device_list(self):
        self.client.force_login(User.objects.create_superuser(username="manager"))
        url = reverse("admin:routing_device_changelist")
        empty = self.client.get(url)
        self.assertContains(empty, "还没有接入设备")
        self.assertContains(empty, "添加设备")
        self.assertNotContains(empty, 'id="changelist-search"')
        device = Device.objects.create(name="测试设备")
        Device.objects.create(name="停用设备", active=False)
        listing = self.client.get(url)
        self.assertContains(listing, 'id="changelist-search"')
        self.assertContains(listing, "已启用")
        self.assertContains(listing, "已停用")
        self.assertContains(listing, reverse("admin:device_issue", args=(device.pk,)))
        self.assertContains(listing, 'class="crm-row-action issue"', count=1)

    def test_rule_list_preserves_search_and_filters(self):
        self.client.force_login(User.objects.create_superuser(username="manager"))
        policy = Policy.objects.get(key="openai")
        rule = Rule.objects.create(value="alpha.test", policy=policy)
        Rule.objects.create(value="beta.test", policy=policy, enabled=False)
        url = reverse("admin:routing_rule_changelist")
        filters = {"enabled__exact": "1", "kind__exact": "DOMAIN-SUFFIX", "q": "test"}
        response = self.client.get(url, filters)
        self.assertContains(response, reverse("admin:routing_rule_change", args=(rule.pk,)))
        self.assertNotContains(response, "beta.test")
        self.assertContains(response, '<input type="hidden" name="enabled__exact" value="1">', html=True)
        self.assertContains(response, '<input type="hidden" name="kind__exact" value="DOMAIN-SUFFIX">', html=True)
        self.assertContains(response, '<strong>域名后缀</strong>', html=True)
        no_match = self.client.get(url, {**filters, "q": "missing"})
        self.assertContains(no_match, "没有符合条件的记录")
        self.assertContains(no_match, f'<a class="crm-reset" href="{url}">清除筛选</a>', html=True)

    def test_breadcrumbs_follow_the_current_admin_section(self):
        self.client.force_login(User.objects.create_superuser(username="manager"))
        device = Device.objects.create(name="测试电脑")
        Binding.objects.create(device=device, policy=Policy.objects.get(key="openai"))
        release = Release.objects.first()
        cases = [
            ("rule_preview", (), "rule", "分流规则", "匹配预览", "返回规则列表"),
            ("rule_import", (), "rule", "分流规则", "批量导入规则", "返回规则列表"),
            ("device_issue", (device.pk,), "device", "接入设备", "生成接入配置", "取消"),
            ("release_restore", (release.pk,), "release", "规则版本", "确认恢复规则", "取消"),
        ]
        for view, args, model, section, title, back in cases:
            with self.subTest(view=view):
                response = self.client.get(reverse(f"admin:{view}", args=args))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'<a href="/admin/routing/{model}/">{back}</a>', html=True)
                self.assertContains(response, '<a href="/admin/">Clash Rules Manager</a>', html=True)
                self.assertInHTML(
                    f'<div class="breadcrumbs">'
                    f'<a href="/admin/">首页</a> › '
                    f'<a href="/admin/routing/">规则管理</a> › '
                    f'<a href="/admin/routing/{model}/">{section}</a> › '
                    f'{title}</div>',
                    response.content.decode(),
                )

    def test_setup_closed_by_default(self):
        self.assertEqual(self.client.get("/setup/").status_code, 404)

    @override_settings(LOCAL_SETUP=True)
    def test_first_run_admin_on_loopback_once(self):
        self.assertRedirects(self.client.get("/"), "/setup/")
        self.assertEqual(self.client.get("/setup/", REMOTE_ADDR="192.0.2.9").status_code, 404)
        secret = secrets.token_urlsafe(24)
        response = self.client.post("/setup/", {
            "username": "local-admin", "password1": secret, "password2": secret,
        }, follow=True)
        self.assertContains(response, "分流规则")
        self.assertTrue(User.objects.get().is_superuser)
        self.assertEqual(self.client.get("/setup/").status_code, 302)

    def test_admin_import_export_preview_and_restore(self):
        self.client.force_login(User.objects.create_superuser(username="admin"))
        before = Release.objects.first()
        for model in ("rule", "device", "release", "policy"):
            self.assertEqual(self.client.get(f"/admin/routing/{model}/").status_code, 200)
        self.assertEqual(self.client.get("/admin/routing/device/add/").status_code, 200)
        import_url = reverse("admin:rule_import")
        response = self.client.post(import_url, {"content": "DOMAIN-SUFFIX,demo.test,openai"})
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.post(import_url, {"content": "DOMAIN-SUFFIX,DEMO.TEST,openai"}),
                            "已有相同匹配条件")
        exported = self.client.get(reverse("admin:rule_export")).json()
        self.assertEqual(exported[0]["policy"], "openai")
        self.assertContains(self.client.post(reverse("admin:rule_preview"), {"query": "demo.test"}),
                            "首个命中 · OpenAI")
        rollback = reverse("admin:release_restore", args=(before.pk,))
        self.assertEqual(self.client.get(rollback).status_code, 200)
        self.client.post(rollback, {"confirm": str(Release.objects.first().pk)})
        self.assertFalse(Rule.objects.exists())
        self.client.post(import_url, {"content": json.dumps(exported)})
        self.assertEqual(Release.objects.first().snapshot, exported)

    def test_admin_form_edits(self):
        self.client.force_login(User.objects.create_superuser(username="manager"))
        add = reverse("admin:routing_rule_add")
        record = {"kind": "DOMAIN", "value": "Example.TEST.", "enabled": "on", "position": 100,
                  "policy": Policy.objects.get(key="github").pk}
        self.assertEqual(self.client.post(add, record).status_code, 302)
        self.assertContains(self.client.post(add, record), "此匹配条件已存在")
        self.assertEqual(Rule.objects.get().value, "example.test")

    def test_low_privilege_denied(self):
        self.client.force_login(User.objects.create_user(username="guest", is_staff=True))
        self.assertEqual(self.client.get(reverse("admin:rule_export")).status_code, 403)
        self.assertEqual(self.client.get("/api/rules/").status_code, 403)


class APITests(TestCase):
    def test_json_crud_and_rollback(self):
        url = "/api/rules/"
        c = APIClient()
        self.assertEqual(c.get(url).status_code, 403)
        c.force_login(User.objects.create_superuser(username="test"))
        data = {"value": "api.test", "policy": "openai", "kind": "DOMAIN"}
        created = c.post(url, data, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(c.post(url, data, format="json").status_code, 400)
        self.assertEqual(c.post(url, {**data, "value": "x,y"}, format="json").status_code, 400)
        row = f"{url}{created.json()['id']}/"
        version = Release.objects.first().pk
        self.assertEqual(c.patch(row, {"policy": "direct"}, format="json").status_code, 200)
        self.assertEqual(c.get(row).json()["policy"], "direct")
        self.assertEqual(c.delete(row).status_code, 204)
        rollback = f"/api/versions/{version}/restore/"
        self.assertEqual(c.post(rollback, {}, format="json").status_code, 400)
        self.assertEqual(c.post(rollback, {"confirm": True}, format="json").status_code, 200)
        self.assertEqual(c.get(url).json()[0]["policy"], "openai")
        self.assertEqual(c.post(url + "import/", [data], format="json").status_code, 400)
        self.assertEqual(c.post(url + "import/", [{**data, "value": "api2.test"}],
                                format="json").status_code, 201)
        self.assertEqual(len(c.get(url).json()), 2)
