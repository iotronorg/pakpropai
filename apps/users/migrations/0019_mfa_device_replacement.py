"""UX-J12 (owner decision 2026-12-18): the authenticator being moved to, until its first code confirms it."""
import apps.core.crypto
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('users', '0018_role_less_admins_super_admin')]

    operations = [
        migrations.AddField(
            model_name='mfadevice', name='pending_secret',
            field=apps.core.crypto.EncryptedTextField(
                blank=True, null=True, help_text='Secret of a new phone waiting for its first code'),
        ),
        migrations.AddField(
            model_name='mfadevice', name='pending_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
