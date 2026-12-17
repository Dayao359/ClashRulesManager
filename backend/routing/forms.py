import json

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from .models import Device, Policy, Rule
from .releases import COLUMNS


class SetupForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["username"]


class WindowsDeviceForm(forms.ModelForm):
    policies = forms.ModelMultipleChoiceField(
        label="同步策略组", queryset=Policy.objects.all(), widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Device
        fields = ["name"]
        widgets = {"name": forms.TextInput(attrs={"placeholder": "例如：书房电脑", "autofocus": True})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial["policies"] = list(Policy.objects.values_list("pk", flat=True))


class ImportForm(forms.Form):
    content = forms.CharField(label="规则内容", max_length=512_000,
                              widget=forms.Textarea(attrs={"rows": 11, "spellcheck": "false"}))

    def clean_content(self):
        text = self.cleaned_data["content"]
        if text.startswith("["):
            try:
                data = json.loads(text)
            except (ValueError, RecursionError) as exc:
                raise ValidationError("JSON 格式有误。") from exc
            allowed = {"policy", *COLUMNS}
            for i, row in enumerate(data, 1):
                if not (
                    isinstance(row, dict) and set(row) <= allowed
                    and all(isinstance(row.get(k), str) for k in ("kind", "value", "policy"))
                    and isinstance(row.get("note", ""), str)
                    and isinstance(row.get("enabled", True), bool)
                    and type(row.get("position", 100)) is int
                ):
                    raise ValidationError(f"第 {i} 条数据不符合规则导出格式。")
            return data

        result = []
        for i, line in enumerate(text.splitlines(), 1):
            if not line.strip() or line.strip().startswith("#"):
                continue
            parts = [x.strip() for x in line.split(",")]
            if len(parts) != 3 or parts[0].upper() not in Rule.Kind.values:
                raise ValidationError(f"第 {i} 行应为 匹配类型,匹配内容,策略标识。")
            result.append({"kind": parts[0].upper(), "value": parts[1], "policy": parts[2].lower()})
        return result
