"""
Session 45 Arabic review (AI specialist review, owner-authorised 2026-12-01; KI-091 / T-5013b).

The reviewed spellings from 0004 stand. Added: the transliterated forms UAE users commonly type for
three seeded communities and Sharjah (appended when missing; admin aliases kept). Reverse removes only these.
"""
from django.db import migrations

AR_ALIASES = {
    'ae/dubai/dubai/jumeirah-village-circle': ['جميرا فيليج سيركل', 'جي في سي'],
    'ae/dubai/dubai/business-bay': ['بزنس باي'],
    'ae/dubai/dubai/downtown-dubai': ['داون تاون'],
    'ae/sharjah/sharjah': ['مدينة الشارقة'],
}


def forward(apps, schema_editor):
    from apps.locations.services import normalise
    Location = apps.get_model('locations', 'Location')
    for path, names in AR_ALIASES.items():
        node = Location.objects.filter(path=path).first()
        if node is None:
            continue
        have = {normalise(a) for a in node.aliases or []} | {normalise(node.name)}
        add = [n for n in names if normalise(n) not in have]
        if add:
            Location.objects.filter(pk=node.pk).update(aliases=list(node.aliases or []) + add)


def backward(apps, schema_editor):
    Location = apps.get_model('locations', 'Location')
    for path, names in AR_ALIASES.items():
        node = Location.objects.filter(path=path).first()
        if node is not None and node.aliases:
            Location.objects.filter(pk=node.pk).update(aliases=[a for a in node.aliases if a not in names])


class Migration(migrations.Migration):
    dependencies = [('locations', '0006_seed_us_ca_places')]
    operations = [migrations.RunPython(forward, backward)]
