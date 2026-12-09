from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("assistant_api", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="conversation",
            name="memory_enabled",
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name="conversation",
            name="mode",
            field=models.CharField(default="general", max_length=64),
        ),
        migrations.AddField(
            model_name="conversation",
            name="user_id",
            field=models.CharField(db_index=True, default="local-user", max_length=128),
        ),
        migrations.AddField(
            model_name="message",
            name="embedding",
            field=models.JSONField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="message",
            name="metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="message",
            name="session_id",
            field=models.CharField(blank=True, db_index=True, max_length=128),
        ),
        migrations.AddField(
            model_name="message",
            name="user_id",
            field=models.CharField(db_index=True, default="local-user", max_length=128),
        ),
    ]
