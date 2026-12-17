import json

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_http_methods

from .forms import ImportForm, WindowsDeviceForm
from .mihomo import snippet
from .models import Binding, Device, Policy, Release, Rule
from .preview import preview
from .releases import change_many, import_rules, restore
from .verge import imported_matches, verge_script

admin.site.site_header = "Clash Rules Manager"
admin.site.site_title = "Clash Rules Manager"
admin.site.index_title = gettext_lazy("Home")
admin.site.site_url = None


def status_badge(active):
    return format_html(
        '<span class="crm-status {}">{}</span>',
        "is-active" if active else "is-idle",
        "已启用" if active else "已停用",
    )


class ManagerAdmin(admin.ModelAdmin):
    """A local manager account owns all rules and the per-device credentials."""

    def manager(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    has_module_permission = has_view_permission = has_add_permission = manager
    has_change_permission = has_delete_permission = manager

    @admin.display(description="操作")
    def edit_link(self, obj):
        url = reverse(f"admin:{self.opts.app_label}_{self.opts.model_name}_change", args=(obj.pk,))
        return format_html('<a class="crm-row-action edit" href="{}" aria-label="编辑 {}">编辑</a>', url, obj)

    def route(self, url, view, name):
        def protected(request, *args, **kwargs):
            if not self.manager(request):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return path(url, self.admin_site.admin_view(
            require_http_methods(["GET", "POST"])(protected)
        ), name=name)

    def page(self, request, template, title, **kwargs):
        return render(request, template, {
            **self.admin_site.each_context(request), "title": title, "opts": self.opts, **kwargs,
        })


@admin.register(Policy)
class PolicyAdmin(ManagerAdmin):
    list_description = "按组顺序生成接入配置。数字越小，匹配越靠前。"
    add_label = "添加策略组"
    empty_title = "还没有策略组"
    empty_help = "先添加客户端中已有的策略组，再为它分配规则。"
    fields = ("target", "key", "priority")
    list_display = ("target", "key", "priority", "enabled_count", "edit_link")

    def get_readonly_fields(self, request, obj=None):
        return ("key",) if obj else ()

    def has_delete_permission(self, request, obj=None):
        return False  # historical snapshots reference permanent policy keys

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            active_count=Count("rules", filter=Q(rules__enabled=True))
        )

    @admin.display(description="启用条数")
    def enabled_count(self, obj):
        return obj.active_count


@admin.register(Rule)
class RuleAdmin(ManagerAdmin):
    add_label = "添加规则"
    empty_title = "还没有分流规则"
    empty_help = "添加域名或 IP 网段，选择策略组，再将规则集分配给设备。"
    list_display = ("value", "kind", "policy", "status", "position", "note", "edit_link")
    list_filter = ("policy", "kind", "enabled")
    list_select_related = ("policy",)
    fields = ("kind", "value", "policy", "enabled", "position", "note")
    list_per_page = 30
    search_fields = ("value", "policy__target", "note")
    search_help_text = "按域名、网段、策略组或备注搜索"
    actions = ["enable_rules", "disable_rules"]

    @admin.display(description="状态", ordering="enabled")
    def status(self, rule):
        return status_badge(rule.enabled)

    def get_urls(self):
        return [
            self.route("import/", self.batch, "rule_import"),
            self.route("export/", self.export, "rule_export"),
            self.route("preview/", self.check_match, "rule_preview"),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        return super().changelist_view(request, extra_context={
            "release": Release.objects.first(), **(extra_context or {}),
        })

    @admin.action(description="启用选中规则")
    def enable_rules(self, request, queryset):
        self.message_user(request, f"已启用 {change_many(queryset, True)} 条规则。")

    @admin.action(description="停用选中规则")
    def disable_rules(self, request, queryset):
        self.message_user(request, f"已停用 {change_many(queryset, False)} 条规则。")

    def delete_queryset(self, request, queryset):
        change_many(queryset, None)

    def batch(self, request):
        form = ImportForm(request.POST if request.method == "POST" else None)
        if request.method == "POST" and form.is_valid():
            try:
                release = import_rules(form.cleaned_data["content"])
            except ValidationError as error:
                form.add_error("content", error)
            else:
                self.message_user(request, f"已发布 V{release.pk}，{release.summary}。")
                return redirect("admin:routing_rule_changelist")
        return self.page(request, "routing/import.html", "批量导入规则", form=form,
                         policies=Policy.objects.all())

    def export(self, request):
        release = Release.objects.first()
        response = JsonResponse(release.snapshot if release else [], safe=False,
                                json_dumps_params={"ensure_ascii": False, "indent": 2})
        response["Content-Disposition"] = f'attachment; filename="rules-v{release.pk if release else 0}.json"'
        return response

    def check_match(self, request):
        query = request.POST.get("query", "").strip()
        matches, error = [], ""
        if query:
            try:
                matches = list(preview(query, Rule.objects.filter(enabled=True).select_related("policy")))
            except ValidationError as exc:
                error = " ".join(exc.messages)
        return self.page(request, "routing/preview.html", "匹配预览",
                         query=query, matches=matches, error=error)


class BindingInline(admin.TabularInline):
    model = Binding
    min_num = 1
    extra = 0
    readonly_fields = ("last_request", "last_revision")

    def get_formset(self, request, obj=None, **kwargs):
        return super().get_formset(request, obj, validate_min=True, **kwargs)


@admin.register(Device)
class DeviceAdmin(ManagerAdmin):
    list_description = "为每台设备选择规则集，分别管理下载权限和接入凭据。"
    add_label = "添加设备"
    empty_title = "还没有接入设备"
    empty_help = "添加设备并选择策略组，保存后即可生成专属配置。"
    list_display = ("name", "status", "last_download", "issued_at", "device_actions")
    readonly_fields = ("issued_at", "issue_link")
    inlines = (BindingInline,)
    list_filter = ("active",)
    search_fields = ("name",)
    search_help_text = "搜索设备名称"

    @admin.display(description="允许下载", ordering="active")
    def status(self, device):
        return status_badge(device.active)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(latest=Max("bindings__last_request"))

    @admin.display(description="最近请求", ordering="latest", empty_value="尚无请求")
    def last_download(self, device):
        return device.latest

    @admin.display(description="操作")
    def device_actions(self, device):
        edit = self.edit_link(device)
        if not device.active:
            return edit
        return format_html('{} {}', edit, self.issue_link(device))

    @admin.display(description="接入配置")
    def issue_link(self, device):
        if not device or not device.pk:
            return "先保存设备，然后生成配置。"
        if not device.active:
            return "下载已停用"
        url = reverse("admin:device_issue", args=(device.pk,))
        return format_html('<a class="crm-row-action issue" href="{}">{}</a>', url,
                           "重新签发" if device.token_hash else "生成配置")

    def get_urls(self):
        return [
            self.route("windows/", self.windows, "device_windows"),
            self.route("<int:pk>/issue/", self.issue, "device_issue"),
        ] + super().get_urls()

    @transaction.atomic
    def windows(self, request):
        form = WindowsDeviceForm(request.POST if request.method == "POST" else None)
        if request.method == "POST" and form.is_valid():
            device = form.save()
            bindings = [Binding(device=device, policy=p) for p in form.cleaned_data["policies"]]
            Binding.objects.bulk_create(bindings)
            self.log_addition(request, device, "接入 Windows 设备")
            return self.credentials(request, device, bindings)
        return self.page(request, "routing/windows.html", "接入 Windows", form=form,
                         local=settings.LOCAL_SETUP)

    def credentials(self, request, device, bindings):
        token = device.issue_token()
        config = snippet(bindings, settings.PUBLIC_URL, token)
        script = verge_script(bindings, settings.PUBLIC_URL, token, imported_matches())
        self.log_change(request, device, "签发下载凭据")
        return self.page(request, "routing/device.html", "生成接入配置", device=device,
                         config=config, script=script, bindings=bindings, url=settings.PUBLIC_URL,
                         local=settings.LOCAL_SETUP)

    @transaction.atomic
    def issue(self, request, pk):
        device = get_object_or_404(Device, pk=pk, active=True)
        bindings = list(device.bindings.select_related("policy"))
        if not bindings:
            self.message_user(request, "请先给设备绑定策略组。", messages.WARNING)
            return redirect("admin:routing_device_change", device.pk)
        if request.method == "POST" and request.POST.get("confirm") == "yes":
            expected = device.issued_at.isoformat() if device.issued_at else ""
            if request.POST.get("issued", expected) == expected:
                return self.credentials(request, device, bindings)
            self.message_user(request, "该设备已签发新凭据，请勿重复提交。", messages.WARNING)
            return redirect("admin:device_issue", device.pk)
        return self.page(request, "routing/device.html", "生成接入配置", device=device,
                         bindings=bindings, url=settings.PUBLIC_URL,
                         local=settings.LOCAL_SETUP)


@admin.register(Release)
class ReleaseAdmin(ManagerAdmin):
    list_description = "选择版本查看当时的规则。恢复后仍会保留已有历史。"
    empty_title = "还没有发布版本"
    empty_help = "保存规则后，可在这里查看每次变更。"
    list_display = ("version", "summary", "enabled_count", "created", "restore_link")
    fields = ("summary", "created", "enabled_count", "contents")
    readonly_fields = fields
    actions = None

    def has_change_permission(self, request, obj=None):
        return False

    has_add_permission = has_delete_permission = has_change_permission

    @admin.display(description="版本", ordering="id")
    def version(self, obj):
        return f"V{obj.pk}"

    @admin.display(description="快照内容")
    def contents(self, obj):
        return format_html("<pre>{}</pre>", json.dumps(obj.snapshot, ensure_ascii=False, indent=2))

    @admin.display(description="操作")
    def restore_link(self, obj):
        return format_html('<a class="crm-row-action restore" href="{}">恢复此版本</a>',
                           reverse("admin:release_restore", args=(obj.pk,)))

    def get_urls(self):
        return [self.route("<int:pk>/restore/", self.rollback, "release_restore")] + super().get_urls()

    @transaction.atomic
    def rollback(self, request, pk):
        release = get_object_or_404(Release, pk=pk)
        current = Release.objects.first()
        if request.method == "POST" and request.POST.get("confirm") == str(current.pk):
            version = restore(release)
            self.message_user(request, f"已恢复 V{pk}，当前为 V{version.pk}。")
            return redirect("admin:routing_rule_changelist")
        if request.method == "POST":
            self.message_user(request, "已有新版本发布，请再次核对。", messages.WARNING)
        return self.page(request, "routing/restore.html", "确认恢复规则", release=release, current=current)
