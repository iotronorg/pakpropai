"""T-4100: FCM device registry and the push preference. Additive: rolling-safe."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('notifications', '0006_notification_event_index'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField('usernotificationpreference', 'push_enabled',
                            models.BooleanField(db_default=True, default=True)),
        migrations.CreateModel(
            name='PushDevice',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('token', models.CharField(max_length=512, unique=True)),
                ('platform', models.CharField(choices=[('android', 'Android'), ('ios', 'iOS'), ('web', 'Web')],
                                              max_length=10)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('last_seen_at', models.DateTimeField(auto_now=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='push_devices',
                                           to=settings.AUTH_USER_MODEL)),
            ],
            options={'db_table': 'notification_push_devices',
                     'indexes': [models.Index(fields=['user', 'is_active'], name='push_device_user_idx')]},
        ),
    ]
