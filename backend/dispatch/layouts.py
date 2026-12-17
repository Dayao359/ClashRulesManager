"""All writes are transactional. A group layout is separate from rule releases."""
from copy import deepcopy

from django.core.exceptions import ValidationError
from django.db import transaction

from routing.models import Policy
from routing.validation import key_validator, target_validator

from .models import Enrollment, Revision

BUILTINS = {"direct": "DIRECT", "reject": "REJECT"}
RESERVED = {"DIRECT", "REJECT", "REJECT-DROP", "REJECT-TINYGIF", "PASS", "COMPATIBLE", "GLOBAL"}


def current():
    return Revision.objects.first()


def initial(policy):
    return dict(key=policy.key, name=policy.target, priority=policy.priority,
                devices=[], aliases={}, archived=False)


def validate_name(key, name):
    target_validator(name)
    if not name.isprintable() or name.strip() != name or len(name) > 80:
        raise ValidationError("请使用有效的策略组名称。")
    if key in BUILTINS:
        if name != BUILTINS[key]:
            raise ValidationError("内置策略名称不可修改。")
    elif name.upper() in RESERVED:
        raise ValidationError("请避开内核保留的策略名称。")


def publish(revision, groups, summary, *, force=False):
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("策略组变更必须在事务中发布。")
    if current().pk != revision.pk:
        raise ValidationError("已有新版本，请刷新后重试。")
    names, keys = set(), set()
    ids = set(Enrollment.objects.values_list("device_id", flat=True))
    for group in groups:
        key, name = group["key"], group["name"]
        key_validator(key)
        validate_name(key, name)
        if name.casefold() in names or key in keys:
            raise ValidationError("名称或文件标识已被使用，请检查归档组。")
        names.add(name.casefold())
        keys.add(key)
        group["devices"] = sorted(ids.intersection(group["devices"]))
        group["aliases"] = {str(i): group["aliases"][str(i)] for i in group["devices"]
                            if str(i) in group["aliases"]}
        for alias in group["aliases"].values():
            validate_name(key, alias)
    groups.sort(key=lambda group: (group["priority"], group["key"]))
    if not force and groups == revision.groups:
        return revision
    return Revision.objects.create(groups=groups, summary=summary)


def edit(revision, data, *, adding):
    groups = deepcopy(revision.groups)
    key = data["key"]
    if adding:
        if any(g["key"] == key for g in groups):
            raise ValidationError("文件标识已存在，归档组请直接恢复。")
        policy = Policy.objects.filter(key=key).first()
        if policy is None:
            if Policy.objects.filter(target=data["name"]).exists():
                raise ValidationError("该名称已有规则集，请使用对应的文件标识。")
            policy = Policy(key=key, target=data["name"], priority=data["priority"])
            policy.full_clean()
            policy.save()
        group = initial(policy)
        groups.append(group)
    else:
        group = next(g for g in groups if g["key"] == key)
    group.update(name=data["name"], priority=data["priority"],
                 devices=[d.pk for d in data["devices"]])
    return publish(revision, groups, ("新增 " if adding else "更新 ") + group["name"])


def set_access(revision, devices):
    # Import legacy assignments only on explicit first enrollment.
    selected = {d.pk for d in devices}
    groups = deepcopy(revision.groups)
    lookup = {g["key"]: g for g in groups}
    Enrollment.objects.exclude(device_id__in=selected).update(enabled=False)
    for d in devices:
        _, created = Enrollment.objects.update_or_create(device=d, defaults={"enabled": True})
        if not created:
            continue
        for binding in d.bindings.select_related("policy"):
            key = binding.policy.key
            if key not in lookup:
                lookup[key] = initial(binding.policy)
                groups.append(lookup[key])
            group = lookup[key]
            group["devices"].append(d.pk)
            if binding.target and binding.target != binding.policy.target:
                group["aliases"][str(d.pk)] = binding.target
    return publish(revision, groups, "更新接入设备", force=True)


def rollback(revision, target):
    # Preserve later keys in the archive for rule references and future restoration.
    groups = deepcopy(target.groups)
    prior = {g["key"] for g in groups}
    groups.extend({**g, "archived": True} for g in deepcopy(revision.groups) if g["key"] not in prior)
    return publish(revision, groups, f"恢复策略组版本 {target.pk}")


def assigned(revision, device_id):
    return [
        dict(key=g["key"], name=g["aliases"].get(str(device_id), g["name"]), priority=g["priority"])
        for g in revision.groups if not g["archived"] and device_id in g["devices"]
    ]
