"""T-4070: staff review of OCR results. Additive columns with DB defaults: rolling-safe."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import apps.core.crypto


class Migration(migrations.Migration):

    dependencies = [
        ('verification', '0009_encrypt_more_fields'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField('documentscan', 'field_confidence', models.JSONField(
            blank=True, default=dict, help_text='Per-field confidence 0-1 from the OCR model')),
        migrations.AddField('documentscan', 'review_status', models.CharField(
            choices=[('pending', 'Waiting for staff review'), ('confirmed', 'Confirmed by staff'),
                     ('rejected', 'Rejected by staff')], db_default='pending', db_index=True, default='pending',
            max_length=10)),
        migrations.AddField('documentscan', 'reviewed_fields', apps.core.crypto.EncryptedJSONField(
            blank=True, default=dict, help_text='Values as confirmed or corrected by staff')),
        migrations.AddField('documentscan', 'reviewed_by', models.ForeignKey(
            blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+',
            to=settings.AUTH_USER_MODEL)),
        migrations.AddField('documentscan', 'reviewed_at', models.DateTimeField(blank=True, null=True)),
        migrations.AddField('documentscan', 'review_note', models.CharField(
            blank=True, db_default='', default='', max_length=500)),
    ]
