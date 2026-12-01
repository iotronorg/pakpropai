"""
T-5108: US states and CA provinces with their main cities (each city carries its IANA time zone,
KI-077), and the GB cities the pack knows. Idempotent (get_or_create on path); reverse removes
only seed nodes without children.
"""
import importlib

from django.db import migrations

_seed = importlib.import_module('apps.locations.migrations.0002_seed_locations')

E, C, M, P, AZ = 'America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles', 'America/Phoenix'
# (market, region, [(city, aliases, time zone)])
TREE = [
    ('US', 'New York', [('New York', ['NYC', 'New York City'], E)]),
    ('US', 'California', [('Los Angeles', ['LA'], P), ('San Diego', [], P), ('San Jose', [], P),
                          ('San Francisco', ['SF'], P)]),
    ('US', 'Illinois', [('Chicago', [], C)]),
    ('US', 'Texas', [('Houston', [], C), ('San Antonio', [], C), ('Dallas', [], C), ('Austin', [], C),
                     ('Fort Worth', [], C)]),
    ('US', 'Arizona', [('Phoenix', [], AZ)]),
    ('US', 'Pennsylvania', [('Philadelphia', ['Philly'], E)]),
    ('US', 'Florida', [('Jacksonville', [], E), ('Miami', [], E)]),
    ('US', 'Ohio', [('Columbus', [], E)]),
    ('US', 'North Carolina', [('Charlotte', [], E)]),
    ('US', 'Indiana', [('Indianapolis', [], 'America/Indiana/Indianapolis')]),
    ('US', 'Washington', [('Seattle', [], P)]),
    ('US', 'Colorado', [('Denver', [], M)]),
    ('US', 'Georgia', [('Atlanta', [], E)]),
    ('US', 'Massachusetts', [('Boston', [], E)]),
    ('US', 'Nevada', [('Las Vegas', [], P)]),
    ('US', 'Oregon', [('Portland', [], P)]),
    ('US', 'Tennessee', [('Nashville', [], C), ('Memphis', [], C)]),
    ('CA', 'Ontario', [('Toronto', [], 'America/Toronto'), ('Ottawa', [], 'America/Toronto'),
                       ('Mississauga', [], 'America/Toronto'), ('Hamilton', [], 'America/Toronto'),
                       ('Brampton', [], 'America/Toronto')]),
    ('CA', 'Quebec', [('Montreal', ['Montréal'], 'America/Toronto'), ('Quebec City', ['Québec'], 'America/Toronto')]),
    ('CA', 'British Columbia', [('Vancouver', [], 'America/Vancouver'), ('Surrey', [], 'America/Vancouver'),
                                ('Victoria', [], 'America/Vancouver')]),
    ('CA', 'Alberta', [('Calgary', [], 'America/Edmonton'), ('Edmonton', [], 'America/Edmonton')]),
    ('CA', 'Manitoba', [('Winnipeg', [], 'America/Winnipeg')]),
    ('CA', 'Nova Scotia', [('Halifax', [], 'America/Halifax')]),
    ('GB', 'England', [('Leeds', [], ''), ('Liverpool', [], ''), ('Bristol', [], ''), ('Sheffield', [], '')]),
]


def seed(apps, schema_editor):
    Location = apps.get_model('locations', 'Location')
    for market, region, cities in TREE:
        root = Location.objects.filter(market_id=market, level='country', parent__isnull=True).first()
        if root is None:
            continue
        r = _seed._node(Location, market, root, 'region', region)
        for city, aliases, tz in cities:
            c = _seed._node(Location, market, r, 'city', city, aliases)
            if tz and c.timezone != tz:
                Location.objects.filter(pk=c.pk).update(timezone=tz)


def unseed(apps, schema_editor):
    Location = apps.get_model('locations', 'Location')
    for market, region, cities in TREE:
        for city, _, _ in cities:
            for loc in Location.objects.filter(market_id=market, level='city', name=city, source='seed',
                                               parent__name=region):
                if not Location.objects.filter(parent=loc).exists() and not _used(apps, loc):
                    loc.delete()
        for loc in Location.objects.filter(market_id=market, level='region', name=region, source='seed'):
            if not Location.objects.filter(parent=loc).exists() and not _used(apps, loc):
                loc.delete()


def _used(apps, loc) -> bool:
    Property = apps.get_model('properties', 'Property')
    return Property.objects.filter(location_ref=loc).exists()


class Migration(migrations.Migration):
    dependencies = [
        ('locations', '0005_location_timezone'),
        ('properties', '0053_arabic_search_fold'),
    ]

    operations = [migrations.RunPython(seed, unseed)]
