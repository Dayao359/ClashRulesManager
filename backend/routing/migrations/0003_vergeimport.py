import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("routing", "0002_defaults")]
    operations = [
        migrations.CreateModel(
            name="VergeImport",
            fields=[
                ("release", models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT, primary_key=True,
                    serialize=False, to="routing.release",
                )),
                ("matches", models.JSONField()),
            ],
        ),
    ]
