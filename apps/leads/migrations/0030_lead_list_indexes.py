"""FBG-015: lead list indexes. Built CONCURRENTLY (atomic=False): run on a direct DB connection."""
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ('leads', '0029_lead_offers'),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='lead',
            index=models.Index(fields=['organization', 'stage', '-created_at'], name='lead_org_stage_created_idx'),
        ),
        AddIndexConcurrently(
            model_name='lead',
            index=models.Index(fields=['assigned_agent', '-created_at'], name='lead_agent_created_idx'),
        ),
    ]
