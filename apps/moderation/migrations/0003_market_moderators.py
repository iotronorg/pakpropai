"""KI-086 / T-5105: market-scoped moderators. A new table: rolling-safe."""
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('moderation', '0002_queue_waiting_listings'),
        ('markets', '0005_fx_rates'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='MarketModerator',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('market', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='moderators',
                                             to='markets.market')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='moderated_markets',
                                           to=settings.AUTH_USER_MODEL)),
            ],
            options={'db_table': 'moderation_market_moderators'},
        ),
        migrations.AddConstraint(
            model_name='marketmoderator',
            constraint=models.UniqueConstraint(fields=('user', 'market'), name='market_moderator_once'),
        ),
    ]
