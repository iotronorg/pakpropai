"""
Index for newest-first search (KI-134, owner decision 2026-11-30): a search with
no criteria besides the market is shown newest first, and
``ORDER BY listed_at_key() DESC, id`` walks this index instead of sorting every
match (100k listings: 238 → 45 ms end to end, the query itself 0.07 ms).
Built CONCURRENTLY so writes to ``properties`` are not blocked, which needs
``atomic = False`` (as 0034/0039). Run it on a direct DB connection.
"""
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models
from django.db.models.functions import Cast, Coalesce, Extract

# Frozen copy of apps.properties.models.listed_at_key() (a migration must not change with the model).
KEY = Cast(Extract(Coalesce('published_at', 'created_at'), 'epoch') * 1000, models.BigIntegerField())


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ('properties', '0051_duplicate_clusters'),
    ]

    operations = [
        AddIndexConcurrently(
            model_name='property',
            index=models.Index(KEY.desc(), models.F('id').asc(), name='prop_newest_idx'),
        ),
    ]
