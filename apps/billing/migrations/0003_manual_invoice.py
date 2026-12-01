"""T-5107: staff-recorded plan invoices (PK). A new table: rolling-safe."""
import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('billing', '0002_webhook_event'),
        ('organizations', '0029_organization_license_number'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ManualInvoice',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('plan', models.CharField(max_length=30)),
                ('amount', models.DecimalField(decimal_places=2, max_digits=14)),
                ('currency', models.CharField(max_length=3)),
                ('reference', models.CharField(help_text='Bank transfer / receipt reference', max_length=100)),
                ('period_start', models.DateField()),
                ('period_end', models.DateField()),
                ('paid_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('note', models.CharField(blank=True, default='', max_length=500)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('organization', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                   related_name='manual_invoices', to='organizations.organization')),
                ('recorded_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                  related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={'db_table': 'billing_manual_invoices', 'ordering': ['-paid_at']},
        ),
        migrations.AddConstraint(
            model_name='manualinvoice',
            constraint=models.UniqueConstraint(fields=('reference',), name='manual_invoice_reference_once'),
        ),
        migrations.AddConstraint(
            model_name='manualinvoice',
            constraint=models.CheckConstraint(condition=models.Q(('amount__gt', 0)), name='manual_invoice_positive'),
        ),
        migrations.AddConstraint(
            model_name='manualinvoice',
            constraint=models.CheckConstraint(condition=models.Q(('period_end__gt', models.F('period_start'))),
                                              name='manual_invoice_period'),
        ),
    ]
