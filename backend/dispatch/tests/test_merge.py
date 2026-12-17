from copy import deepcopy
from unittest import TestCase

import yaml

from dispatch.merge import merge_profile


ORIGIN = "https://control.example.test:8443"
TOKEN = "t" * 43


def manifest(*pairs):
    return {
        "schema": 2, "revision": 1,
        "groups": [dict(key=k, name=n, priority=i * 10) for i, (k, n) in enumerate(pairs)],
    }


def merge(base, *pairs):
    return merge_profile(base, manifest(*pairs), ORIGIN, TOKEN)


def old_provider(key):
    return {
        "type": "http", "behavior": "classical", "format": "yaml",
        "path": f"./rules/crm-{key}.yaml", "interval": 300, "proxy": "DIRECT",
        "url": f"https://v1.example.test:8443/rules/{key}.yaml",
        "header": {"Authorization": ["Bearer " + "o" * 43]},
    }


def local():
    return {
        "mode": "rule", "mixed-port": 12345, "dns": {"enable": False}, "tun": {"enable": False},
        "proxies": [dict(name=n, type="http", server="127.0.0.1", port=18080) for n in ("A", "B")],
        "proxy-groups": [dict(name="Local", type="select", proxies=["A", "DIRECT"])],
        "rule-providers": {"home": dict(type="file", behavior="domain", path="./home.yaml")},
        "rules": ["DOMAIN-SUFFIX,local,DIRECT", "RULE-SET,home,DIRECT", "MATCH,Local"],
    }


def wd():
    base = local()
    base["proxy-groups"].append(dict(name="Google", type="select", proxies=["B", "DIRECT"]))
    base["rule-providers"].update({f"crm-{k}": old_provider(k) for k in ("direct", "google")})
    base["rules"][-1:] = [
        "RULE-SET,crm-direct,DIRECT,no-resolve",
        "PROCESS-NAME,example.exe,Google",
        "RULE-SET,crm-google,Google,no-resolve",
        "MATCH,DIRECT",
    ]
    return base


class MergeTests(TestCase):
    def test_new_selectors_in_order_local_overrides_and_credentials(self):
        base = local()
        original = deepcopy(base)
        spec = manifest(("direct", "DIRECT"), ("x", "X"), ("reddit", "Reddit"), ("reject", "REJECT"))
        spec["groups"][1]["url"] = "https://ignored.example.test"
        spec["groups"][1]["proxies"] = ["untrusted"]
        result = merge_profile(base, spec, ORIGIN + "/", TOKEN)
        self.assertEqual(base, original)
        self.assertEqual(result, yaml.safe_load(yaml.safe_dump(result)))
        self.assertEqual(merge_profile(result, spec, ORIGIN, TOKEN), result)
        for key in ("mode", "mixed-port", "dns", "tun", "proxies"):
            self.assertEqual(result[key], original[key])
        self.assertEqual(result["proxy-groups"], [
            dict(name="X", type="select", proxies=["A", "B"]),
            dict(name="Reddit", type="select", proxies=["A", "B"]),
            *original["proxy-groups"],
        ])
        self.assertEqual(result["rules"], [
            *original["rules"][:-1],
            "RULE-SET,crm-v2-direct,DIRECT,no-resolve",
            "RULE-SET,crm-v2-x,X,no-resolve",
            "RULE-SET,crm-v2-reddit,Reddit,no-resolve",
            "RULE-SET,crm-v2-reject,REJECT,no-resolve",
            "MATCH,Local",
        ])
        self.assertEqual(result["rule-providers"]["crm-v2-x"], {
            "type": "http", "behavior": "classical", "format": "yaml", "proxy": "DIRECT",
            "interval": 300, "path": "./rules/crm-v2-x.yaml",
            "url": ORIGIN + "/v2/rules/x.yaml", "header": {"Authorization": ["Bearer " + TOKEN]},
        })
        result["proxy-groups"][0]["proxies"].pop()
        self.assertEqual(result["proxy-groups"][1]["proxies"], ["A", "B"])

    def test_file_provider_only_no_upload_or_implicit_remote_provider(self):
        base = {"rules": ["MATCH,DIRECT"], "proxy-providers": {
            "WD": {"type": "file", "path": "./providers/nodes.yaml"},
            "other": {"type": "http", "url": "https://example.test/other"},
        }}
        result = merge(base, ("reddit", "Reddit"))
        self.assertEqual(result["proxy-groups"], [dict(name="Reddit", type="select", use=["WD"])])
        self.assertEqual(result["proxy-providers"], base["proxy-providers"])
        del base["proxy-providers"]["WD"]
        with self.assertRaises(ValueError):
            merge(base, ("reddit", "Reddit"))

    def test_wd_replaces_v1_in_place_rename_process_and_preserve_candidates(self):
        base = wd()
        base["proxy-groups"][0]["proxies"].append("Google")
        base["sub-rules"] = {"vpn": ["IP-CIDR,192.0.2.0/24,Google,no-resolve", "MATCH,REJECT"]}
        result = merge(base, ("direct", "DIRECT"), ("google", "谷歌"), ("telegram", "Telegram"))
        self.assertEqual(result["rules"], [
            *base["rules"][:2],
            "RULE-SET,crm-v2-direct,DIRECT,no-resolve",
            "PROCESS-NAME,example.exe,谷歌",
            "RULE-SET,crm-v2-google,谷歌,no-resolve",
            "RULE-SET,crm-v2-telegram,Telegram,no-resolve",
            "MATCH,DIRECT",
        ])
        self.assertEqual(result["sub-rules"]["vpn"][0], "IP-CIDR,192.0.2.0/24,谷歌,no-resolve")
        self.assertEqual(result["proxy-groups"][0], dict(name="谷歌", type="select", proxies=["B", "DIRECT"]))
        self.assertEqual(result["proxy-groups"][-1]["proxies"], ["A", "DIRECT", "谷歌"])
        self.assertNotIn("v1.example.test", str(result))
        self.assertEqual(result["rule-providers"]["home"], base["rule-providers"]["home"])

    def test_reordering_preserves_original_exceptions_and_new_manifest_order(self):
        result = merge(wd(), ("google", "Google"), ("x", "X"), ("direct", "DIRECT"))
        self.assertEqual(result["rules"], [
            "DOMAIN-SUFFIX,local,DIRECT", "RULE-SET,home,DIRECT",
            "PROCESS-NAME,example.exe,Google", "RULE-SET,crm-v2-google,Google,no-resolve",
            "RULE-SET,crm-v2-x,X,no-resolve", "RULE-SET,crm-v2-direct,DIRECT,no-resolve",
            "MATCH,DIRECT",
        ])

    def test_shared_selector_and_reversible_split(self):
        base = local()
        result = merge(base, ("github", "GitHub"), ("dockerhub", "GitHub"))
        self.assertEqual([g["name"] for g in result["proxy-groups"]], ["GitHub", "Local"])
        self.assertEqual(result["rules"][-3:-1], [
            "RULE-SET,crm-v2-github,GitHub,no-resolve", "RULE-SET,crm-v2-dockerhub,GitHub,no-resolve",
        ])
        split = merge(result, ("github", "GitHub"), ("dockerhub", "Docker Hub"))
        self.assertEqual([g["name"] for g in split["proxy-groups"]], ["GitHub", "Docker Hub", "Local"])
        self.assertEqual(merge(split, ("github", "GitHub"), ("dockerhub", "GitHub")), result)
        self.assertEqual(merge(split), base)

    def test_removal_rejects_local_dependencies(self):
        for case in ("process", "nested", "provider"):
            with self.subTest(case=case), self.assertRaises(ValueError):
                base = wd()
                if case != "process":
                    base["rules"].pop(3)
                if case == "nested":
                    base["proxy-groups"][0]["proxies"].append("Google")
                elif case == "provider":
                    base["rule-providers"]["home"]["proxy"] = "Google"
                merge(base, ("direct", "DIRECT"))

    def test_removal_preserves_local_profile_and_unrelated_crm_prefix(self):
        base = wd()
        base["rules"].pop(3)
        base["rule-providers"]["crm-personal"] = {"type": "file", "path": "./rules/personal.yaml"}
        result = merge(base, ("direct", "DIRECT"))
        self.assertEqual(result["proxy-groups"], local()["proxy-groups"])
        self.assertIn("crm-personal", result["rule-providers"])
        self.assertNotIn("crm-google", result["rule-providers"])

    def test_conflicts_and_malformed_manifests_leave_source_unchanged(self):
        for pairs in [
            [("x", "A")], [("x", "X"), ("x", "Reddit")], [("../x", "X")],
            [("x", "X,REJECT")], [("x", "X\n")], [("x", "DIRECT")],
            [("reject", "X")], [("x", "Global")], [("x", "REJECT-DROP")],
        ]:
            with self.subTest(pairs=pairs):
                base = local()
                with self.assertRaises(ValueError):
                    merge(base, *pairs)
                self.assertEqual(base, local())
        for spec in [{}, manifest() | {"schema": 1}, manifest() | {"revision": False}]:
            with self.assertRaises(ValueError):
                merge_profile(local(), spec, ORIGIN, TOKEN)

    def test_partial_or_ambiguous_existing_crm_config_is_not_overwritten(self):
        bad = local()
        bad["rule-providers"]["crm-v2-x"] = {"type": "file", "path": "./custom.yaml"}
        partial = wd()
        partial["rules"].pop(-2)
        duplicate = wd()
        duplicate["rules"].insert(0, "RULE-SET,crm-google,Local")
        nested = wd()
        nested["rules"].insert(0, "AND,((RULE-SET,crm-google),(NETWORK,tcp)),DIRECT")
        for base in (bad, partial, duplicate, nested):
            with self.assertRaises(ValueError):
                merge(base, ("google", "Google"), ("x", "X"))

    def test_reject_cache_path_collision_and_existing_unbound_rule(self):
        base = local()
        base["proxy-providers"] = {"local": {"type": "file", "path": r"rules\CRM-V2-X.yaml"}}
        with self.assertRaises(ValueError):
            merge(base, ("x", "X"))
        base = local()
        base["rules"].insert(0, "RULE-SET,crm-v2-x,DIRECT")
        with self.assertRaises(ValueError):
            merge(base, ("x", "X"))

    def test_never_activate_a_previously_unreachable_ruleset(self):
        base = wd()
        base["rules"].append(base["rules"].pop(-2))
        with self.assertRaises(ValueError):
            merge(base, ("google", "Google"))

    def test_origin_and_header_reject_injection(self):
        for url in ("http://example.test", "https://user@origin.test", "https://origin.test/path",
                    "https://origin.test/?secret", "https://evil\\@localhost", "https://origin.test:0"):
            with self.assertRaises(ValueError):
                merge_profile(local(), manifest(), url, TOKEN)
        with self.assertRaises(ValueError):
            merge_profile(local(), manifest(), ORIGIN, TOKEN + "\r\n")
        self.assertEqual(merge_profile(local(), manifest(), "http://127.0.0.1:8876", TOKEN), local())
