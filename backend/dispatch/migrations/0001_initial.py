from django.db import migrations, models
import django.db.models.deletion


def initial_layout(apps, schema_editor):
    policy = apps.get_model("routing", "Policy")
    revision = apps.get_model("dispatch", "Revision")
    groups = [
        dict(key=p.key, name=p.target, priority=p.priority, archived=False, devices=[], aliases={})
        for p in policy.objects.order_by("priority", "key")
    ]
    revision.objects.create(summary="导入策略组，等待分配设备", groups=groups)


class Migration(migrations.Migration):
    initial = True
    dependencies = [("routing", "0003_vergeimport")]
    operations = [
        migrations.CreateModel(
            name="Enrollment",
            fields=[
                ("device", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                               primary_key=True, serialize=False, to="routing.device")),
                ("enabled", models.BooleanField(default=True)),
                ("last_check", models.DateTimeField(null=True)),
                ("last_revision", models.PositiveBigIntegerField(null=True)),
            ],
        ),
        migrations.CreateModel(
            name="Revision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("summary", models.CharField(max_length=300)),
                ("groups", models.JSONField()),
            ],
            options={"ordering": ("-pk",)},
        ),
        migrations.RunPython(initial_layout, reverse_code=migrations.RunPython.noop),
    ]
