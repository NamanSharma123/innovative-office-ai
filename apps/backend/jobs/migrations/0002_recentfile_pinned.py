from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("jobs", "0001_initial")]
    operations = [
        migrations.AddField(
            model_name="recentfile", name="pinned", field=models.BooleanField(db_default=False, default=False)
        )
    ]
