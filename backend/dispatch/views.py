from collections import Counter
from copy import deepcopy
from functools import wraps

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from routing.models import Device, Rule

from . import layouts
from .admin import site
from .forms import ClientsForm, DeviceForm, GroupForm
from .models import Enrollment, Revision


def manager(view):
    @admin.site.admin_view
    @require_http_methods(["GET", "POST"])
    @transaction.atomic
    @wraps(view)
    def wrapped(request, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        revision = layouts.current()
        if request.method == "POST" and request.POST.get("revision") != str(revision.pk):
            messages.warning(request, "已有新版本，请核对后重新操作。")
            return redirect("dispatch:board")
        return view(request, revision, **kwargs)
    return wrapped


def page(request, revision, template, title, **kw):
    online = getattr(settings, "DISPATCH_SITE", False)
    return render(request, f"dispatch/{template}.html", {
        **(site if online else admin.site).each_context(request),
        "title": title, "revision": revision.pk, "online": online, **kw,
    })


def done(request, result):
    messages.success(request, f"已保存策略组版本 {result.pk}。")
    return redirect("dispatch:board")


def get_group(revision, key):
    for group in revision.groups:
        if group["key"] == key:
            return group
    raise Http404


@manager
def board(request, revision):
    clients = []
    names = {}
    for device in Device.objects.select_related("enrollment"):
        access = getattr(device, "enrollment", None)
        clients.append(dict(id=device.pk, name=device.name, active=device.active,
                            enabled=bool(access and access.enabled),
                            issued=bool(device.token_hash),
                            last_check=access and access.last_check,
                            last_revision=access and access.last_revision))
        names[device.pk] = device.name
    counts = Counter(Rule.objects.filter(enabled=True).values_list("policy__key", flat=True))
    groups = []
    for group in revision.groups:
        label = []
        for pk in group["devices"]:
            if pk in names:
                alias = group["aliases"].get(str(pk))
                label.append(names[pk] + (f" → {alias}" if alias else ""))
        groups.append(dict(group, builtin=group["key"] in layouts.BUILTINS,
                           device_names=label, rule_count=counts[group["key"]]))
    return page(request, revision, "board", "策略组调度", clients=clients, groups=groups,
                active_groups=[g for g in groups if not g["archived"]],
                archived_groups=[g for g in groups if g["archived"]],
                history=Revision.objects.only("id", "created", "summary")[:15])


@manager
def preview(request, revision, pk):
    device = get_object_or_404(Device, pk=pk)
    enabled = device.active and Enrollment.objects.filter(device=device, enabled=True).exists()
    groups = layouts.assigned(revision, device.pk)
    labels = list(dict.fromkeys(row["name"] for row in groups if row["key"] not in layouts.BUILTINS))
    counts = Counter(Rule.objects.filter(enabled=True).values_list("policy__key", flat=True))
    for row in groups:
        row["count"] = counts[row["key"]]
    return page(request, revision, "preview", device.name, device=device, enabled=enabled,
                labels=labels, groups=groups)


@manager
def issue(request, revision, pk):
    # Only the independent database supports credential rotation. Never rotate
    # on a shared preview or through a link that was opened before the last issue.
    if not getattr(settings, "DISPATCH_SITE", False):
        raise Http404
    device = get_object_or_404(Device, pk=pk, active=True, enrollment__enabled=True)
    issued = device.issued_at.isoformat() if device.issued_at else "new"
    action = "重新签发" if device.token_hash else "签发"
    if request.method == "POST":
        if request.POST.get("issued") != issued:
            messages.warning(request, "凭据状态已变化，请重新核对。")
            return redirect("dispatch:preview", pk)
        token = device.issue_token()
        Enrollment.objects.filter(device=device).update(last_check=None, last_revision=None)
        return page(request, revision, "issued", "V2 凭据已签发", device=device, token=token)
    return page(request, revision, "confirm", action + " V2 凭据", issued=issued,
                description="该凭据仅供这台设备连接 V2，生成后只显示一次。V1 凭据不受影响。",
                details=[device.name] + (["签发后旧 V2 凭据立即失效。"] if device.token_hash else []),
                action_label="确认" + action)


@manager
def edit(request, revision, key=None):
    group = get_group(revision, key) if key else None
    form = GroupForm(request.POST or None, group=group, initial={**(group or {}), "revision": revision.pk})
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                result = layouts.edit(revision, form.cleaned_data, adding=not group)
        except ValidationError as exc:
            form.add_error(None, " ".join(exc.messages))
        else:
            return done(request, result)
    return page(request, revision, "edit", "编辑策略组" if group else "新增策略组",
                form=form, help_text="保存后所选设备可拉取新版本。已有的设备别名优先于显示名称。")


@manager
def clients(request, revision):
    selected = list(Enrollment.objects.filter(enabled=True).values_list("device_id", flat=True))
    form = ClientsForm(request.POST or None, initial={"devices": selected, "revision": revision.pk})
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                result = layouts.set_access(revision, form.cleaned_data["devices"])
        except ValidationError as exc:
            form.add_error(None, " ".join(exc.messages))
        else:
            return done(request, result)
    return page(request, revision, "edit", "管理接入设备", form=form,
                help_text="首次启用时复制这台设备已有的规则集分配。暂停后保留分配，不修改旧版凭据。")


@manager
def new_device(request, revision):
    form = DeviceForm(request.POST or None, groups=revision.groups, initial={"revision": revision.pk})
    if request.method == "POST" and form.is_valid():
        device = Device.objects.create(name=form.cleaned_data["name"])
        token = device.issue_token()
        Enrollment.objects.create(device=device)
        groups = deepcopy(revision.groups)
        for group in groups:
            if group["key"] in form.cleaned_data["groups"]:
                group["devices"].append(device.pk)
        result = layouts.publish(revision, groups, f"接入 {device.name}", force=True)
        return page(request, result, "issued", "测试设备已创建", device=device, token=token)
    return page(request, revision, "edit", "新增测试设备", form=form,
                help_text="只创建 V2 测试设备。无需上传配置或填写机场地址。凭据只显示一次。")


@manager
def toggle(request, revision, key, archive):
    groups = deepcopy(revision.groups)
    group = get_group(revision, key)
    if key in layouts.BUILTINS or group["archived"] == archive:
        raise Http404
    action = "归档" if archive else "恢复"
    if request.method == "POST":
        for row in groups:
            if row["key"] == key:
                row["archived"] = archive
        return done(request, layouts.publish(revision, groups, action + " " + group["name"]))
    affected = Device.objects.filter(pk__in=group["devices"]).values_list("name", flat=True)
    return page(request, revision, "confirm", action + " " + group["name"],
                description=("新清单将移除此组。原有规则和设备分配保留，可随时恢复。"
                             if archive else "新清单将重新包含此组。暂停接入的设备仍无法下载。"),
                details=list(affected), action_label="确认" + action)


@manager
def rollback(request, revision, pk):
    target = get_object_or_404(Revision, pk=pk)
    if request.method == "POST":
        try:
            with transaction.atomic():
                result = layouts.rollback(revision, target)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("dispatch:board")
        return done(request, result)
    names = dict(Device.objects.values_list("id", "name"))
    details = []
    for group in target.groups:
        if not group["archived"]:
            selected = "、".join(names[d] for d in group["devices"] if d in names)
            details.append(group["name"] + " · " + (selected or "未分配设备"))
    return page(request, revision, "confirm", f"恢复策略组版本 {target.pk}",
                description="恢复组名、顺序和分配，归档之后新增的组。设备权限、凭据和规则内容保持现状。",
                details=details, action_label="确认恢复")
