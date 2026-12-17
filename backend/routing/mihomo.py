"""Render only provider payloads or partial mappings. No node data enters this module."""
import yaml


def payload(snapshot, key):
    items = [
        f"{row['kind']},{row['value']}"
        for row in snapshot
        if row["policy"] == key and row["enabled"]
    ]
    return yaml.safe_dump({"payload": items}, width=4096, sort_keys=False).encode("utf-8")


def snippet(bindings, base_url, token, interval=300):
    providers, rules = {}, []
    for binding in bindings:
        key = binding.policy.key
        name = f"crm-{key}"
        providers[name] = {
            "type": "http",
            "behavior": "classical",
            "format": "yaml",
            "url": f"{base_url}/rules/{key}.yaml",
            "path": f"./rules/{name}.yaml",
            "interval": interval,
            "proxy": "DIRECT",
            "header": {"Authorization": [f"Bearer {token}"]},
        }
        target = binding.target or binding.policy.target
        rules.append(f"RULE-SET,{name},{target},no-resolve")
    return yaml.safe_dump(
        {"rule-providers": providers, "rules": rules},
        allow_unicode=True, sort_keys=False, width=4096, default_flow_style=False,
    )
