from django import forms
from django.core.exceptions import ValidationError

from routing.models import Device
from routing.validation import key_validator, target_validator

from .layouts import BUILTINS, validate_name


class VersionForm(forms.Form):
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)


class GroupForm(VersionForm):
    key = forms.CharField(label="文件标识", max_length=40, validators=[key_validator],
                          help_text="例如 reddit。保存后固定，改名仍沿用原规则集。")
    name = forms.CharField(label="客户端显示名称", max_length=80, validators=[target_validator])
    priority = forms.IntegerField(label="组顺序", min_value=0, max_value=2147483647, initial=100,
                                  help_text="数字越小，位置越靠前。同序按文件标识排序。")
    devices = forms.ModelMultipleChoiceField(
        label="分配给设备", queryset=Device.objects.filter(enrollment__isnull=False),
        widget=forms.CheckboxSelectMultiple, required=False,
        help_text="不选设备时仅保存策略组。暂停接入的设备恢复后才可拉取。",
    )

    def __init__(self, *args, group=None, **kwargs):
        super().__init__(*args, **kwargs)
        if group:
            self.fields["key"].disabled = True
            self.fields["name"].disabled = group["key"] in BUILTINS

    def clean(self):
        data = super().clean()
        if "key" in data and "name" in data:
            validate_name(data["key"], data["name"])
        return data


class ClientsForm(VersionForm):
    devices = forms.ModelMultipleChoiceField(
        label="允许拉取 V2 配置的设备", queryset=Device.objects.all(),
        widget=forms.CheckboxSelectMultiple, required=False,
        help_text="取消勾选将暂停 V2 下载。设备本身的停用状态始终优先。",
    )


class DeviceForm(VersionForm):
    name = forms.CharField(label="测试设备名称", max_length=80)
    groups = forms.MultipleChoiceField(label="初始策略组", widget=forms.CheckboxSelectMultiple,
                                       required=False)

    def __init__(self, *args, groups, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["groups"].choices = [(g["key"], g["name"]) for g in groups if not g["archived"]]

    def clean_name(self):
        name = self.cleaned_data["name"]
        if Device.objects.filter(name=name).exists():
            raise ValidationError("设备名已存在，请使用新名称。")
        return name
