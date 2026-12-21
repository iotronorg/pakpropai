"""T-4080: OSM points of interest. A new table: rolling-safe."""
import django.db.models.deletion
from django.db import migrations, models

KINDS = [('school', 'School'), ('hospital', 'Hospital'), ('metro', 'Metro station'),
         ('train_station', 'Train station'), ('bus_stop', 'Bus stop'), ('mosque', 'Mosque'), ('park', 'Park'),
         ('mall', 'Shopping mall'), ('supermarket', 'Supermarket'), ('airport', 'Airport')]


class Migration(migrations.Migration):

    dependencies = [
        ('geo', '0001_centroid_fallback'),
        ('markets', '0005_fx_rates'),
    ]

    operations = [
        migrations.CreateModel(
            name='PointOfInterest',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('osm_type', models.CharField(max_length=8)),
                ('osm_id', models.BigIntegerField()),
                ('kind', models.CharField(choices=KINDS, max_length=20)),
                ('name', models.CharField(blank=True, default='', max_length=200)),
                ('lat', models.FloatField()),
                ('lng', models.FloatField()),
                ('seen_at', models.DateTimeField(db_index=True)),
                ('market', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+',
                                             to='markets.market')),
            ],
            options={'db_table': 'geo_points_of_interest',
                     'indexes': [models.Index(fields=['market', 'kind', 'lat', 'lng'], name='poi_kind_point_idx')]},
        ),
        migrations.AddConstraint(
            model_name='pointofinterest',
            constraint=models.UniqueConstraint(fields=('osm_type', 'osm_id', 'kind'), name='poi_once'),
        ),
    ]
