"""Use the V2 display names in the preview without renaming legacy policy targets."""
from django.contrib import admin
from django.db.models import Case, CharField, F, Value, When

from routing.admin import ReleaseAdmin, RuleAdmin
from routing.models import Policy, Release, Rule

from .layouts import current


def labels(request):
    if not hasattr(request, "_dispatch_labels"):
        request._dispatch_labels = {g["key"]: g for g in current().groups}
    return request._dispatch_labels


def caption(policy, groups):
    group = groups.get(policy.key)
    if not group:
        return policy.target + "（未加入调度）"
    return group["name"] + ("（已归档）" if group["archived"] else "")


class PolicyFilter(admin.RelatedFieldListFilter):
    def field_choices(self, field, request, model_admin):
        groups = labels(request)
        return [(obj.pk, caption(obj, groups)) for obj in Policy.objects.all()]


admin.site.unregister(Rule)


@admin.register(Rule)
class PreviewRuleAdmin(RuleAdmin):
    list_display = tuple("display_group" if column == "policy" else column
                         for column in RuleAdmin.list_display)
    list_filter = (("policy", PolicyFilter), "kind", "enabled")

    def get_queryset(self, request):
        groups = labels(request)
        return super().get_queryset(request).annotate(group_name=Case(*[
            When(policy__key=g["key"], then=Value(g["name"] + ("（已归档）" if g["archived"] else "")))
            for g in groups.values()
        ], default=F("policy__target"), output_field=CharField()))

    @admin.display(description="策略组")
    def display_group(self, obj):
        return obj.group_name

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if db_field.name == "policy":
            groups = labels(request)
            field.label_from_instance = lambda obj: caption(obj, groups)
        return field

    def page(self, request, template, title, **kwargs):
        if template == "routing/preview.html":
            groups = labels(request)
            order = {k: i for i, k in enumerate(groups)}
            active = [r for r in kwargs["matches"] if r.policy.key in groups
                      and not groups[r.policy.key]["archived"]]
            for row in active:
                row.policy.target = groups[row.policy.key]["name"]
            kwargs["matches"] = sorted(active, key=lambda row: order[row.policy.key])
        return super().page(request, template, title, **kwargs)


# Keep legacy issuers and old policy edit forms off the standalone site.
site = admin.AdminSite(name="admin")
site.site_header = site.site_title = "Clash Rules Manager · V2 试运行"
site.site_url = None
site.register(Rule, PreviewRuleAdmin)
site.register(Release, ReleaseAdmin)
