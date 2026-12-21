"""KI-077 / T-5108: a time zone per location node (blank = the market's). Additive: rolling-safe."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('locations', '0004_arabic_place_names'),
    ]

    operations = [
        migrations.AddField(
            model_name='location',
            name='timezone',
            field=models.CharField(blank=True, db_default='', default='', max_length=64,
                                   help_text="IANA zone where it differs from the market (KI-077); inherited by children"),
        ),
    ]
