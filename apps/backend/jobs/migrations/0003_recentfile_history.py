from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("jobs", "0002_recentfile_pinned")]
    operations = [
        migrations.AddField(
            model_name="recentfile", name="favorite", field=models.BooleanField(db_default=False, default=False)
        ),
        migrations.AddField(model_name="recentfile", name="created_at", field=models.DateTimeField(null=True)),
        migrations.AddField(model_name="recentfile", name="last_opened_at", field=models.DateTimeField(null=True)),
    ]
