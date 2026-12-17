import yaml
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from routing.models import Binding, Device, Policy, Release, Rule

from dispatch.layouts import current
from dispatch.models import Enrollment, Revision


class BoardTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(username="manager")
        self.client.force_login(self.user)
        self.phone = Device.objects.create(name="测试手机")
        self.pc = Device.objects.create(name="独立电脑")
        self.phone_token = self.phone.issue_token()
        self.pc_token = self.pc.issue_token()
        self.old = Binding.objects.create(policy=Policy.objects.get(key="google"), device=self.pc)
        self.release = Release.objects.first().pk

    def post(self, page, *params, **data):
        data.setdefault("revision", current().pk)
        return self.client.post(reverse("dispatch:" + page, args=params), data)

    def request(self, token, path="manifest.json", **kw):
        return self.client.get("/v2/" + path, HTTP_AUTHORIZATION="Bearer " + token, **kw)

    def enroll(self):
        result = self.post("clients", devices=[self.pc.pk, self.phone.pk])
        self.assertRedirects(result, "/v2/")

    def add(self):
        self.assertRedirects(self.post("add", key="reddit", name="Reddit", priority=120,
                                       devices=[self.phone.pk]), "/v2/")

    def test_isolation_rename_archive_recovery(self):
        self.assertEqual(self.request(self.phone_token).status_code, 401)
        self.enroll()
        self.add()
        old = current().pk
        self.assertEqual(Release.objects.first().pk, self.release)
        self.assertEqual(list(Binding.objects.all()), [self.old])
        self.assertEqual(self.request(self.pc_token).json()["groups"],
                         [{"key": "google", "name": "Google", "priority": 70}])
        self.assertEqual(self.request(self.phone_token).json()["groups"],
                         [{"key": "reddit", "name": "Reddit", "priority": 120}])
        rule = Rule.objects.create(policy=Policy.objects.get(key="reddit"), value="reddit.example", note="internal")
        self.assertEqual(self.request(self.pc_token, "rules/reddit.yaml").status_code, 401)
        self.assertEqual(self.request(self.phone_token, "rules/reddit.yaml").status_code, 200)
        self.assertEqual(self.request(self.phone_token, "rules/google.yaml").status_code, 401)
        self.assertEqual(self.client.get("/rules/reddit.yaml", HTTP_AUTHORIZATION="Bearer "+self.phone_token).status_code, 401)
        self.assertRedirects(self.post("edit", "reddit", name="社区", priority=2, key="other",
                                       devices=[self.phone.pk]), "/v2/")
        self.assertEqual(self.request(self.phone_token).json()["groups"][0],
                         {"key": "reddit", "name": "社区", "priority": 2})
        self.assertRedirects(self.post("archive", "reddit"), "/v2/")
        self.assertFalse(self.request(self.phone_token).json()["groups"])
        self.assertEqual(self.request(self.phone_token, "rules/reddit.yaml").status_code, 401)
        self.assertRedirects(self.post("restore", "reddit"), "/v2/")
        self.assertTrue(Rule.objects.filter(pk=rule.pk).exists())
        self.post("clients", devices=[self.pc.pk])
        self.assertRedirects(self.post("rollback", old), "/v2/")
        self.assertEqual(self.request(self.phone_token).status_code, 401)
        self.enroll()
        self.assertEqual(self.request(self.phone_token).json()["groups"][0]["name"], "Reddit")
        self.assertEqual(self.post("archive", "direct").status_code, 404)

    def test_access_validator_cache_and_rotation(self):
        self.enroll()
        self.add()
        p = "rules/reddit.yaml"
        self.assertEqual(self.client.get("/v2/manifest.json?token="+self.phone_token).status_code, 401)
        for key in ("", "abc", "x"*43, "漢"*43):
            self.assertEqual(self.request(key).status_code, 401)
        for path in ("manifest.json", p):
            response = self.request(self.phone_token, path)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(self.phone_token, response.content.decode())
            self.assertNotIn(self.pc.name, response.content.decode())
            self.assertEqual(self.request(self.phone_token, path, HTTP_IF_NONE_MATCH=response["ETag"]).status_code, 304)
        self.assertEqual(yaml.safe_load(response.content)["payload"], [])
        self.assertEqual(Enrollment.objects.get(device=self.phone).last_revision, current().pk)
        Rule.objects.create(policy=Policy.objects.get(key="reddit"), value="one.example", note="private")
        changed = self.request(self.phone_token, p, HTTP_IF_NONE_MATCH=response["ETag"])
        self.assertEqual(yaml.safe_load(changed.content), {"payload":["DOMAIN-SUFFIX,one.example"]})
        new_token = self.phone.issue_token()
        self.assertEqual(self.request(self.phone_token).status_code, 401)
        self.phone.active = False
        self.phone.save()
        self.assertEqual(self.request(new_token, p).status_code, 401)
        self.assertEqual(self.request(new_token).status_code, 401)

    def test_conflict_rollbacks_and_permissions(self):
        self.enroll()
        r = current().pk
        self.add()
        newer = current().pk
        self.post("archive", "reddit", revision=r)
        self.assertEqual(current().pk, newer)
        for key, name in [("nosave", "rEdDiT"), ("invalid", "GLOBAL"), ("reddit", "Other")]:
            resp = self.post("add", key=key, name=name, priority=1)
            self.assertTrue(resp.context["form"].errors)
        self.assertFalse(Policy.objects.filter(key="nosave").exists())
        self.assertEqual(current().pk, newer)
        self.assertRedirects(self.post("rollback", r), "/v2/")
        self.assertTrue(next(g for g in current().groups if g["key"] == "reddit")["archived"])
        self.assertEqual(self.client.post("/v2/manifest.json").status_code, 405)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.user)
        self.assertEqual(csrf.post("/v2/groups/add/", {}).status_code, 403)
        self.client.force_login(User.objects.create(username="assistant", is_staff=True))
        self.assertEqual(self.client.get("/v2/").status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get("/v2/").status_code, 302)

    def test_pages_and_temporary_device(self):
        for path in ("", "clients/", "clients/new/", "groups/add/", "groups/google/edit/",
                     "groups/google/archive/", f"history/{current().pk}/rollback/"):
            self.assertContains(self.client.get("/v2/"+path), "策略组调度")
        response = self.post("new_device", name="实验设备", groups=["openai", "github"])
        token = response.context["token"]
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotContains(self.client.get("/v2/"), token)
        self.assertEqual([g["key"] for g in self.request(token).json()["groups"]], ["openai", "github"])
        self.assertTrue(Revision.objects.count() >= 2)

    def test_per_device_preview_and_no_node_data(self):
        self.enroll()
        self.add()
        phone_page = self.client.get(reverse("dispatch:preview", args=[self.phone.pk]))
        pc_page = self.client.get(reverse("dispatch:preview", args=[self.pc.pk]))
        self.assertEqual(phone_page.context["labels"], ["Reddit"])
        self.assertEqual(pc_page.context["labels"], ["Google"])
        self.assertNotContains(pc_page, "Reddit")
        self.assertNotContains(phone_page, self.phone_token)
        self.assertIsNone(Enrollment.objects.get(device=self.phone).last_check)

    def test_rules_ui_uses_new_label_without_renaming_v1_bindings(self):
        self.enroll()
        group = Policy.objects.get(key="google")
        Rule.objects.create(policy=group, value="sample.example")
        self.post("edit", "google", name="搜索站点", priority=1, devices=[self.pc.pk])
        for path in ("/admin/routing/rule/add/", "/admin/routing/rule/"):
            self.assertContains(self.client.get(path), "搜索站点")
        page = reverse("admin:rule_preview")
        self.assertContains(self.client.post(page, {"query": "sample.example"}), "搜索站点")
        self.post("archive", "google")
        self.assertNotContains(self.client.post(page, {"query": "sample.example"}), "搜索站点")
        group.refresh_from_db()
        self.assertEqual(group.target, "Google")
