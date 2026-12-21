# FBG-148 (backend session 51): listings the team keeps for a lead.

import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('leads', '0032_unified_messages_delivery'),
        ('properties', '0054_image_content_checks'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='LeadListing',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('note', models.CharField(blank=True, max_length=300)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('added_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                               related_name='+', to=settings.AUTH_USER_MODEL)),
                ('lead', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name='saved_listings', to='leads.lead')),
                ('property', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                               related_name='saved_for_leads', to='properties.property')),
            ],
            options={
                'db_table': 'lead_saved_listings',
                'ordering': ['-created_at', 'pk'],
                'constraints': [models.UniqueConstraint(fields=('lead', 'property'),
                                                        name='lead_saved_listing_unique')],
            },
        ),
    ]
