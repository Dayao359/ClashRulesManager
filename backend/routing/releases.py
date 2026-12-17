"""Rule edits and their complete, immutable publication are one SQLite transaction."""
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Policy, Release, Rule, VergeImport

COLUMNS = ("kind", "value", "position", "enabled", "note")


def publish(summary):
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("发布必须与规则变更处于同一事务。")
    rows = [
        {"policy": item.pop("policy__key"), **item}
        for item in Rule.objects.order_by("policy__key", "position", "id").values("policy__key", *COLUMNS)
    ]
    latest = Release.objects.first()
    if latest and latest.snapshot == rows:
        return latest
    return Release.objects.create(
        snapshot=rows, summary=summary, enabled_count=sum(row["enabled"] for row in rows)
    )


@transaction.atomic
def change_many(queryset, enabled):
    if enabled is None:
        count, _ = queryset.delete()
        label = "删除"
    else:
        count = queryset.exclude(enabled=enabled).update(enabled=enabled)
        label = "启用" if enabled else "停用"
    if count:
        publish(f"批量{label} {count} 条")
    return count


def validated_rows(rows, *, replacing=False):
    policies = Policy.objects.in_bulk(field_name="key")
    seen = set() if replacing else set(Rule.objects.values_list("kind", "value"))
    result = []
    for i, row in enumerate(rows, 1):
        try:
            policy = policies[row["policy"]]
            rule = Rule(policy=policy, **{k: row[k] for k in COLUMNS if k in row})
            rule.full_clean(exclude={"policy"}, validate_constraints=False)
            match = (rule.kind, rule.value)
            if match in seen:
                raise ValidationError("已有相同匹配条件，请先修改原规则。")
            seen.add(match)
        except (KeyError, TypeError) as error:
            raise ValidationError(f"第 {i} 条规则引用了不存在的策略组。") from error
        except ValidationError as error:
            raise ValidationError(f"第 {i} 条规则有误，{' '.join(error.messages)}") from error
        result.append(rule)
    return result


@transaction.atomic
def import_rules(rows):
    if not rows or len(rows) > 2000:
        raise ValidationError("一次导入 1 至 2000 条规则。")
    Rule.objects.bulk_create(validated_rows(rows))
    return publish(f"导入 {len(rows)} 条")


@transaction.atomic
def import_verge_domains(rows, *, expected_version):
    """Explicit imports only. Ordinary edits/imports never suppress a local rule."""
    if Release.objects.first().pk != expected_version:
        raise ValidationError("规则版本已改变，请重新核对迁移内容。")
    if not 1 <= len(rows) <= 2000 or any(
        row.get("kind") not in {Rule.Kind.DOMAIN, Rule.Kind.SUFFIX, Rule.Kind.KEYWORD}
        or row.get("enabled", True) is not True for row in rows
    ):
        raise ValidationError("只能迁移已启用的域名规则。")
    rules = validated_rows(rows)
    matches = [[r.policy.key, r.kind, r.value] for r in rules]
    Rule.objects.bulk_create(rules)
    release = publish(f"从 Clash Verge 迁移 {len(rules)} 条域名规则")
    VergeImport.objects.create(release=release, matches=matches)
    return release


@transaction.atomic
def restore(release):
    rows = validated_rows(release.snapshot, replacing=True)
    Rule.objects.all().delete()
    Rule.objects.bulk_create(rows)
    return publish(f"恢复 V{release.pk}")
