from django.db import migrations


def seed(apps, schema_editor):
    Policy = apps.get_model("routing", "Policy")
    Release = apps.get_model("routing", "Release")
    for n, name in enumerate(
        ["DIRECT", "REJECT", "OpenAI", "FACEIT", "Discord", "YouTube", "Google", "GitHub", "Pinterest"], 1
    ):
        Policy.objects.create(key=name.lower(), target=name, priority=n * 10)
    Release.objects.create(summary="初始空规则集", snapshot=[], enabled_count=0)


class Migration(migrations.Migration):
    dependencies = [("routing", "0001_initial")]
    operations = [migrations.RunPython(seed, reverse_code=migrations.RunPython.noop)]
