from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
import yaml

from routing.mihomo import payload
from routing.models import Policy, Release, Rule
from routing.preview import preview
from routing.releases import change_many, import_rules, restore
from routing.validation import normalize


class RuleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.openai = Policy.objects.get(key="openai")
        cls.github = Policy.objects.get(key="github")

    def test_canonical_domains_and_networks(self):
        self.assertEqual(normalize("DOMAIN", " Demo.Example. "), "demo.example")
        self.assertEqual(normalize("DOMAIN-SUFFIX", "例子.测试"), "xn--fsqu00a.xn--0zwm56d")
        self.assertEqual(normalize("DOMAIN-KEYWORD", "HyPeN-A"), "hypen-a")
        self.assertEqual(normalize("IP-CIDR6", "2001:DB8:0:0::/48"), "2001:db8::/48")
        self.assertEqual(normalize("IP-CIDR", "192.0.2.0/24"), "192.0.2.0/24")

    def test_reject_invalid_or_injected_conditions(self):
        for kind, value in (
            ("DOMAIN", "https://invalid.test/a"), ("DOMAIN-SUFFIX", "*.test"),
            ("DOMAIN", "bad.test,DIRECT"), ("DOMAIN", "127.0.0.1"),
            ("DOMAIN-KEYWORD", "hi\n- MATCH,REJECT"), ("DOMAIN-KEYWORD", "x,y"),
            ("IP-CIDR", "192.0.2.1/24"), ("IP-CIDR6", "192.0.2.0/24"),
            ("IP-CIDR", "192.0.2.0"), ("IP-CIDR", "::/0"),
            ("MATCH", "DIRECT"), ("DOMAIN", "a..b"), ("DOMAIN", "-example.com"),
        ):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                normalize(kind, value)

    def test_no_duplicate_after_normalization_even_across_groups(self):
        Rule.objects.create(policy=self.openai, value="demo.test")
        with self.assertRaises(ValidationError):
            Rule.objects.create(policy=self.github, value="DEMO.TEST.")
        self.assertEqual(Rule.objects.count(), 1)

    def test_publish_only_enabled_ordered_rows_and_restore(self):
        rule = Rule.objects.create(policy=self.openai, value="z.test")
        Rule.objects.create(policy=self.openai, value="a.test", position=5)
        Rule.objects.create(policy=self.openai, value="hidden.test", enabled=False)
        original = Release.objects.first()
        expected = {"payload": ["DOMAIN-SUFFIX,a.test", "DOMAIN-SUFFIX,z.test"]}
        self.assertEqual(yaml.safe_load(payload(original.snapshot, "openai")), expected)
        self.assertEqual(yaml.safe_load(payload(original.snapshot, "github")), {"payload": []})
        rule.policy = self.github
        rule.save()
        self.assertEqual(yaml.safe_load(payload(Release.objects.first().snapshot, "github")),
                         {"payload": ["DOMAIN-SUFFIX,z.test"]})
        rule.delete()
        new_version = restore(original)
        self.assertGreater(new_version.pk, original.pk)
        self.assertEqual(new_version.snapshot, original.snapshot)
        self.assertEqual(new_version.enabled_count, 2)
        self.assertEqual(Rule.objects.count(), 3)

    def test_snapshot_is_atomic(self):
        version_count = Release.objects.count()
        with patch("routing.releases.publish", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                Rule.objects.create(policy=self.openai, value="never.test")
        self.assertFalse(Rule.objects.exists())
        self.assertEqual(Release.objects.count(), version_count)

    def test_import_and_batch_enable_publish_once(self):
        data = [{"policy": "openai", "value": f"{i}.test"} for i in range(3)]
        before = Release.objects.count()
        import_rules(data)
        self.assertEqual(Release.objects.count(), before + 1)
        change_many(Rule.objects.all(), False)
        self.assertEqual(Release.objects.first().enabled_count, 0)
        self.assertEqual(Release.objects.count(), before + 2)
        change_many(Rule.objects.all(), True)
        self.assertEqual(Release.objects.first().enabled_count, 3)
        change_many(Rule.objects.all(), None)
        self.assertEqual(Release.objects.first().snapshot, [])

    def test_invalid_batch_cancels_all(self):
        first = {"policy": "openai", "kind": "DOMAIN", "value": "a.test"}
        for row in (first, {**first, "value": "bad,test"}, {**first, "policy": "wrong"}):
            with self.assertRaises(ValidationError):
                import_rules([first, row])
            self.assertFalse(Rule.objects.exists())

    def test_preview_matches_in_provider_order(self):
        Rule.objects.create(policy=self.github, kind="DOMAIN-KEYWORD", value="demo", position=1)
        Rule.objects.create(policy=self.openai, value="demo.test")
        Rule.objects.create(policy=self.github, kind="IP-CIDR", value="192.0.2.0/24")
        rows = Rule.objects.all()
        self.assertEqual([r.policy for r in preview("x.demo.test", rows)], [self.openai, self.github])
        self.assertEqual([r.policy for r in preview("notdemo.test", rows)], [self.github])
        self.assertEqual([r.policy for r in preview("192.0.2.1", rows)], [self.github])
        self.assertEqual(list(preview("203.0.113.1", rows)), [])
