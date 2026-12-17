import hashlib
import secrets

from django.core.exceptions import ValidationError
from django.db import models, transaction

from .validation import key_validator, normalize, target_validator


class Policy(models.Model):
    key = models.SlugField("文件标识", max_length=40, unique=True, validators=[key_validator],
                           help_text="如 openai。保存后固定，供下载地址和缓存路径使用。")
    target = models.CharField("默认策略组", max_length=80, unique=True, validators=[target_validator])
    priority = models.PositiveIntegerField("组顺序", default=100,
        help_text="小的在前。更改组顺序或名称后，需重新合并设备配置。")

    class Meta:
        ordering = ("priority", "key")
        verbose_name = verbose_name_plural = "策略组"

    def __str__(self):
        return self.target

    def clean(self):
        if self.pk and not Policy.objects.filter(pk=self.pk, key=self.key).exists():
            raise ValidationError("文件标识不能修改。")


class Rule(models.Model):
    class Kind(models.TextChoices):
        DOMAIN = "DOMAIN", "精确域名"
        SUFFIX = "DOMAIN-SUFFIX", "域名后缀"
        KEYWORD = "DOMAIN-KEYWORD", "域名关键词"
        IPV4 = "IP-CIDR", "IPv4 网段"
        IPV6 = "IP-CIDR6", "IPv6 网段"

    policy = models.ForeignKey(Policy, verbose_name="策略组", related_name="rules", on_delete=models.PROTECT)
    kind = models.CharField("匹配类型", choices=Kind.choices, default=Kind.SUFFIX, max_length=20)
    value = models.CharField("匹配内容", max_length=253)
    position = models.PositiveIntegerField("组内顺序", default=100)
    enabled = models.BooleanField("启用", default=True)
    note = models.CharField("备注", blank=True, max_length=200)

    class Meta:
        ordering = ("policy__priority", "policy__key", "position", "id")
        verbose_name = verbose_name_plural = "分流规则"
        constraints = [models.UniqueConstraint(
            fields=("kind", "value"), name="unique_match",
            violation_error_message="此匹配条件已存在，请编辑原规则的策略组。",
        )]

    def __str__(self):
        return f"{self.kind} · {self.value}"

    def clean(self):
        if self.kind and self.value:
            try:
                self.value = normalize(self.kind, self.value)
            except ValidationError as exc:
                raise ValidationError({"value": exc.messages}) from exc

    @transaction.atomic
    def save(self, *args, **kwargs):
        from .releases import publish

        self.full_clean()
        is_new = self._state.adding
        if not is_new and not Rule.objects.filter(pk=self.pk).exists():
            raise ValidationError("原规则已被移除，请刷新页面。")
        super().save(*args, **kwargs)
        publish(f"{'新增' if is_new else '修改'} {self.value}")

    @transaction.atomic
    def delete(self, *args, **kwargs):
        from .releases import publish

        result = super().delete(*args, **kwargs)
        publish(f"删除 {self.value}")
        return result


class Release(models.Model):
    created = models.DateTimeField("发布时间", auto_now_add=True)
    summary = models.CharField("变更", max_length=300)
    snapshot = models.JSONField("规则快照")
    enabled_count = models.PositiveIntegerField("已启用条数")

    class Meta:
        ordering = ("-pk",)
        verbose_name = verbose_name_plural = "规则版本"

    def __str__(self):
        return f"V{self.pk} · {self.summary}"


class VergeImport(models.Model):
    """Keep the original matches even when a shared rule is edited or removed."""

    release = models.OneToOneField(Release, primary_key=True, on_delete=models.PROTECT)
    matches = models.JSONField()


class Device(models.Model):
    name = models.CharField("设备名称", max_length=80, unique=True)
    active = models.BooleanField("允许下载", default=True,
        help_text="停用后拒绝新下载，设备上已有的缓存仍可能生效。")
    token_hash = models.CharField(max_length=64, unique=True, null=True, editable=False)
    issued_at = models.DateTimeField("最近签发", null=True, editable=False)

    class Meta:
        ordering = ("name",)
        verbose_name = verbose_name_plural = "接入设备"

    def __str__(self):
        return self.name

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode("ascii")).hexdigest()

    def issue_token(self):
        from django.utils import timezone

        token = secrets.token_urlsafe(32)
        self.token_hash = self.digest(token)
        self.issued_at = timezone.now()
        self.save(update_fields=["token_hash", "issued_at"])
        return token


class Binding(models.Model):
    device = models.ForeignKey(Device, verbose_name="设备", related_name="bindings", on_delete=models.CASCADE)
    policy = models.ForeignKey(Policy, verbose_name="订阅策略组", on_delete=models.PROTECT)
    target = models.CharField("本机策略组（留空沿用默认名称）", blank=True, max_length=80,
                              validators=[target_validator])
    last_request = models.DateTimeField("最后请求", null=True, editable=False)
    last_revision = models.PositiveBigIntegerField("最近响应版本", null=True, editable=False)

    class Meta:
        ordering = ("policy__priority", "policy__key")
        verbose_name = verbose_name_plural = "设备规则集"
        constraints = [models.UniqueConstraint(fields=("device", "policy"), name="unique_device_policy")]

    def __str__(self):
        return f"{self.policy.key} → {self.target or self.policy.target}"

    def save(self, *args, **kwargs):
        if self.pk and not Binding.objects.filter(
            pk=self.pk, device_id=self.device_id, policy_id=self.policy_id
        ).exists():
            self.last_request = self.last_revision = None
        super().save(*args, **kwargs)
