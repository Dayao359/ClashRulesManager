from django.core.exceptions import ValidationError as ModelError
from django.db import transaction
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from .models import Policy, Release, Rule
from .releases import import_rules, restore


class ManagerOnly(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_active and user.is_staff and user.is_superuser)


class RuleSerializer(serializers.ModelSerializer):
    policy = serializers.SlugRelatedField(slug_field="key", queryset=Policy.objects.all())

    class Meta:
        model = Rule
        fields = ("id", "kind", "value", "policy", "position", "enabled", "note")
        validators = []  # The model checks uniqueness after normalizing the value.


class RuleViewSet(viewsets.ModelViewSet):
    permission_classes = [ManagerOnly]
    queryset = Rule.objects.select_related("policy")
    serializer_class = RuleSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        key = self.request.query_params.get("policy")
        return qs.filter(policy__key=key) if key else qs

    def handle_exception(self, exc):
        if isinstance(exc, ModelError):
            exc = ValidationError(getattr(exc, "message_dict", None) or exc.messages)
        return super().handle_exception(exc)

    @transaction.atomic
    def update(self, *args, **kwargs):
        return super().update(*args, **kwargs)

    @transaction.atomic
    def destroy(self, *args, **kwargs):
        return super().destroy(*args, **kwargs)

    @action(detail=False, methods=["post"], url_path="import")
    def batch(self, request):
        if not isinstance(request.data, list) or len(request.data) > 2000:
            raise ValidationError("请提交不超过 2000 条规则的 JSON 数组。")
        serializer = self.get_serializer(data=request.data, many=True)
        serializer.is_valid(raise_exception=True)
        rows = [{**r, "policy": r["policy"].key} for r in serializer.validated_data]
        version = import_rules(rows)
        return Response({"version": version.pk, "count": len(rows)}, status=201)


class PolicySerializer(serializers.ModelSerializer):
    class Meta:
        model = Policy
        fields = ("key", "target", "priority")


class PolicyViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [ManagerOnly]
    queryset = Policy.objects.all()
    lookup_field = "key"
    serializer_class = PolicySerializer


class ReleaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Release
        fields = ("id", "summary", "enabled_count", "created")


class ReleaseViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [ManagerOnly]
    queryset = Release.objects.all()
    serializer_class = ReleaseSerializer

    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        if not isinstance(request.data, dict) or request.data.get("confirm") is not True:
            raise ValidationError("请先确认恢复操作。")
        try:
            version = restore(self.get_object())
        except ModelError as exc:
            raise ValidationError(exc.messages) from exc
        return Response({"version": version.pk})
