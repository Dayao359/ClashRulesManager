from django.db import models


class Enrollment(models.Model):
    """Permission to fetch V2 is independent of any recoverable group layout."""
    device = models.OneToOneField("routing.Device", on_delete=models.CASCADE, primary_key=True)
    enabled = models.BooleanField(default=True)
    last_check = models.DateTimeField(null=True)
    last_revision = models.PositiveBigIntegerField(null=True)


class Revision(models.Model):
    """Immutable group snapshots reference permanent rule keys. No secrets or nodes."""
    created = models.DateTimeField(auto_now_add=True)
    summary = models.CharField(max_length=300)
    groups = models.JSONField()

    class Meta:
        ordering = ("-pk",)
