"""KI-080 / T-5106: consented view and search signals (90 days). A new table: rolling-safe."""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('preferences', '0001_saved_searches_and_preferences'),
        ('markets', '0005_fx_rates'),
        ('properties', '0053_arabic_search_fold'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name='preferenceitem',
            name='source',
            field=models.CharField(choices=[('stated', 'Stated'),
                                            ('inferred', 'Inferred from saved and viewed listings and searches')],
                                   max_length=10),
        ),
        migrations.CreateModel(
            name='ActivitySignal',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('kind', models.CharField(choices=[('view', 'Listing viewed'), ('search', 'Search run')], max_length=10)),
                ('criteria', models.JSONField(blank=True, default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('listing', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                              related_name='+', to='properties.property')),
                ('market', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+',
                                             to='markets.market')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='activity_signals',
                                           to=settings.AUTH_USER_MODEL)),
            ],
            options={'db_table': 'preference_activity_signals',
                     'indexes': [models.Index(fields=['user', '-created_at'], name='pref_signal_user_idx')]},
        ),
    ]
