"""Merge a device manifest into a private, unchanging local Mihomo profile.

No I/O or Django dependency. Only names, keys and ordering are read from the
manifest. The result contains credentials and must stay on the device.
"""
import re
from copy import deepcopy
from pathlib import PureWindowsPath
from urllib.parse import urlsplit


_KEY = re.compile(r"[a-z][a-z0-9-]{0,39}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_BUILTINS = {"direct": "DIRECT", "reject": "REJECT"}
_RESERVED = {"DIRECT", "REJECT", "GLOBAL", "REJECT-DROP", "REJECT-TINYGIF", "PASS", "COMPATIBLE"}


def _origin(url):
    if isinstance(url, str) and not re.search(r"[\s\x00-\x1f\x7f\\?#@]", url):
        try:
            origin = urlsplit(url)
            if (origin.hostname and origin.port != 0 and origin.path in ("", "/")
                    and (origin.scheme == "https" or (origin.scheme == "http"
                         and origin.hostname in ("127.0.0.1", "localhost", "::1")))):
                return url.removesuffix("/")
        except ValueError:
            pass
    raise ValueError("规则源须为 HTTPS 站点根地址，只有本机测试可用 HTTP。")


def _targets(manifest):
    if (not isinstance(manifest, dict) or type(manifest.get("schema")) is not int or manifest["schema"] != 2
            or type(manifest.get("revision")) is not int or manifest["revision"] < 0
            or not isinstance(manifest.get("groups"), list)):
        raise ValueError("无法识别策略组清单。")
    targets = {}
    priorities = {}
    for row in manifest["groups"]:
        if not isinstance(row, dict):
            raise ValueError("策略组格式无效。")
        key, name, priority = row.get("key"), row.get("name"), row.get("priority")
        if (not isinstance(key, str) or not _KEY.fullmatch(key) or key in targets
                or type(priority) is not int or priority < 0
                or not isinstance(name, str) or not 1 <= len(name) <= 80
                or "," in name or not name.isprintable() or name.strip() != name):
            raise ValueError("策略组标识、名称或顺序无效，或标识重复。")
        if key in _BUILTINS or name.upper() in _RESERVED:
            if _BUILTINS.get(key) != name:
                raise ValueError("内置策略不可重定义。")
        targets[key] = name
        priorities[key] = priority
    return {key: targets[key] for key in sorted(targets, key=priorities.get)}


def _named(rows):
    if not isinstance(rows, list):
        raise ValueError("节点或策略组须为列表。")
    result = {}
    for row in rows:
        name = row.get("name") if isinstance(row, dict) else None
        if not isinstance(name, str) or not name or name in result:
            raise ValueError("本机节点或策略组名称缺失或重复。")
        result[name] = row
    return result


def _owned(name, provider):
    """A crm- prefix alone does not authorize replacing a local provider."""
    if not name.startswith("crm-") or provider.get("type") != "http":
        return None
    path = provider.get("path")
    header = provider.get("header")
    if not isinstance(header, dict) or not header.get("Authorization"):
        return None
    for prefix, route in (("crm-v2-", "/v2/rules/"), ("crm-", "/rules/")):
        key = name.removeprefix(prefix)
        if (name.startswith(prefix) and _KEY.fullmatch(key)
                and provider.get("behavior") == "classical"
                and path in (f"./rules/{name}.yaml", f"rules/{name}.yaml")
                and str(provider.get("url", "")).endswith(f"{route}{key}.yaml")):
            return key
    return None


def _split_rules(rules, owned):
    """Record the number of local rules preceding each previously managed key."""
    if not isinstance(rules, list) or not all(isinstance(r, str) for r in rules):
        raise ValueError("本机规则须为字符串列表。")
    local, old, slots = [], {}, {}
    for rule in rules:
        parts = [p.strip() for p in rule.split(",")]
        if len(parts) >= 2 and parts[0].upper() == "RULE-SET" and parts[1] in owned:
            key = owned[parts[1]]
            if (key in old or len(parts) not in (3, 4) or not parts[2]
                    or (len(parts) == 4 and parts[3] != "no-resolve")):
                raise ValueError("旧规则集引用重复或已自定义，无法安全替换。")
            old[key] = parts[2]
            slots[key] = len(local)
        else:
            local.append(rule)
    if len(old) != len(owned):
        raise ValueError("旧规则集缺少独立引用，无法安全替换。")
    return local, old, slots


def _selectors(profile, old, targets):
    nodes = _named(profile.get("proxies", []))
    groups = _named(profile.get("proxy-groups", []))
    files = [key for key, provider in profile.get("proxy-providers", {}).items()
             if provider.get("type") == "file"]
    if nodes.keys() & groups.keys():
        raise ValueError("本机节点与策略组重名。")

    # Several rule keys may intentionally share a selector, e.g. Docker Hub
    # and GitHub. Split by copying the old selector, never by sharing a list.
    previous = {}
    for key, name in old.items():
        if name in _BUILTINS.values():
            continue
        if name not in groups or groups[name].get("type") != "select":
            raise ValueError("旧规则集的目标并非本机可选策略组。")
        successors = previous.setdefault(name, set())
        if key in targets:
            successors.add(targets[key])
    changes = {}
    for name, successors in previous.items():
        if name not in successors:
            # None means removed or ambiguous. Reject references rather than
            # guessing a replacement and sending local traffic elsewhere.
            changes[name] = next(iter(successors)) if len(successors) == 1 else None

    managed = {}
    for key, name in targets.items():
        if key in _BUILTINS or name in managed:
            continue
        if name in nodes:
            raise ValueError("新策略组与本机节点重名。")
        source = old.get(key)
        if name in groups and (name not in previous or name in previous[name]):
            if groups[name].get("type") != "select":
                raise ValueError("本机同名策略组不是可选组。")
            if source in previous and source != name and name not in previous:
                raise ValueError("改名将覆盖本机独立策略组。")
            managed[name] = groups[name]
        elif source in previous:
            managed[name] = {**deepcopy(groups[source]), "name": name}
        else:
            if not nodes and not files:
                raise ValueError("没有本机节点或本地文件类型的代理集合。")
            group = {"name": name, "type": "select"}
            if nodes:
                group["proxies"] = list(nodes)
            if files:
                group["use"] = list(files)
            managed[name] = group
    other = [g for n, g in groups.items() if n not in previous and n not in managed]
    return [*managed.values(), *other], changes


def _mapped(name, changes):
    target = changes.get(name, name)
    if target is None:
        raise ValueError("待移除或拆分的策略组仍被本机规则或其他组引用。")
    return target


def _rewrite(rule, changes, reserved):
    parts = rule.split(",")
    if any(match[1].strip() in reserved for match in re.finditer(r"(?i)\bRULE-SET\s*,([^,)]+)", rule)):
        raise ValueError("本机规则与托管规则集存在额外引用。")
    if len(parts) > 1 and parts[0].strip().upper() != "SUB-RULE":
        i = -2 if parts[-1].strip() == "no-resolve" else -1
        target = parts[i].strip()
        if target in changes:
            parts[i] = _mapped(target, changes)
    return ",".join(parts)


def _place(local, slots, targets):
    # Keep legacy process exceptions in their original position whenever
    # possible. A plain profile keeps every local rule ahead of the new sets.
    end = next((i for i, r in enumerate(local)
                if r.partition(",")[0].strip().upper() in ("MATCH", "FINAL")), len(local))
    if any(slot > end for slot in slots.values()):
        raise ValueError("旧规则集位于兜底规则之后，无法安全调整顺序。")
    following = end
    anchors = {}
    for key in reversed(targets):
        following = slots.get(key, following)
        anchors[key] = following
    result, cursor = [], 0
    for key, name in targets.items():
        at = max(cursor, anchors[key])
        result.extend(local[cursor:at])
        result.append(f"RULE-SET,crm-v2-{key},{name},no-resolve")
        cursor = at
    return result + local[cursor:]


def merge_profile(base: dict, manifest: dict, origin: str, token: str) -> dict:
    """Return a private profile or raise ValueError before changing any files."""
    origin = _origin(origin)
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise ValueError("设备凭据格式无效。")
    targets = _targets(manifest)
    if not isinstance(base, dict):
        raise ValueError("本机配置必须为映射。")
    profile = deepcopy(base)
    for field in ("proxy-providers", "rule-providers"):
        entries = profile.get(field, {})
        if not isinstance(entries, dict) or not all(
            isinstance(k, str) and isinstance(v, dict) for k, v in entries.items()
        ):
            raise ValueError("本机代理集合或规则集合格式无效。")
    providers = profile.get("rule-providers", {})
    owned = {n: key for n, p in providers.items() if (key := _owned(n, p))}
    local, old, slots = _split_rules(profile.get("rules", []), owned)
    groups, changes = _selectors(profile, old, targets)
    for group in groups:
        if "proxies" in group:
            values = group["proxies"]
            if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                raise ValueError("本机策略组候选列表无效。")
            group["proxies"] = [_mapped(n, changes) for n in values]
    profile["proxy-groups"] = groups
    remaining = {n: p for n, p in providers.items() if n not in owned}
    inputs = [*profile.get("proxy-providers", {}).values(), *remaining.values()]
    for entry in [*profile.get("proxies", []), *inputs, *groups]:
        for field in ("proxy", "dialer-proxy"):
            if field in entry and (not isinstance(entry[field], str) or entry[field] in changes):
                raise ValueError("本机连接配置仍在使用原策略组，请先调整引用。")
    # Also catch Windows case and separator aliases before creating a cache.
    paths = {PureWindowsPath(p["path"]) for p in inputs if isinstance(p.get("path"), str)}
    reserved = set(owned)
    for key in targets:
        name = f"crm-v2-{key}"
        path = f"./rules/{name}.yaml"
        if name in remaining or PureWindowsPath(path) in paths:
            raise ValueError("本机规则集合名称或缓存路径冲突。")
        reserved.add(name)
        remaining[name] = {
            "type": "http", "behavior": "classical", "format": "yaml",
            "url": f"{origin}/v2/rules/{key}.yaml", "path": path,
            "interval": 300, "proxy": "DIRECT",
            "header": {"Authorization": [f"Bearer {token}"]},
        }
    profile["rule-providers"] = remaining
    profile["rules"] = _place([_rewrite(rule, changes, reserved) for rule in local], slots, targets)
    if "sub-rules" in profile:
        subs = profile["sub-rules"]
        if not isinstance(subs, dict) or not all(
            isinstance(rows, list) and all(isinstance(r, str) for r in rows) for rows in subs.values()
        ):
            raise ValueError("本机子规则格式无效。")
        profile["sub-rules"] = {
            key: [_rewrite(r, changes, reserved) for r in rows] for key, rows in subs.items()
        }
    return profile
