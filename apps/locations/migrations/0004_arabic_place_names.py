"""
Arabic place matching (T-5012, M5 UAE track, ADR-086).

1. ``match_key`` is now folded for Arabic script (``apps.core.arabic``). Re-derive it for rows
   whose name contains Arabic script (Latin names are unchanged). Batched by id.
2. Arabic aliases for the seeded AE places, appended when missing (idempotent; admin-added
   aliases are kept). The spellings are pending the owner's Arabic copy review (T-5013).

Reverse: removes only the aliases added here; match keys stay folded (harmless for old code,
which compares unfolded keys and so simply misses variant spellings).
"""
from django.db import migrations

AR_ALIASES = {
    'ae': ['الإمارات العربية المتحدة', 'الإمارات'],
    'ae/dubai': ['دبي'],
    'ae/dubai/dubai': ['دبي'],
    'ae/dubai/dubai/dubai-marina': ['دبي مارينا', 'مرسى دبي'],
    'ae/dubai/dubai/downtown-dubai': ['وسط مدينة دبي', 'داون تاون دبي'],
    'ae/dubai/dubai/jumeirah-village-circle': ['قرية جميرا الدائرية'],
    'ae/dubai/dubai/business-bay': ['الخليج التجاري'],
    'ae/abu-dhabi': ['أبوظبي', 'أبو ظبي'],
    'ae/abu-dhabi/abu-dhabi': ['أبوظبي', 'أبو ظبي'],
    'ae/sharjah': ['الشارقة'],
    'ae/sharjah/sharjah': ['الشارقة'],
}
BATCH = 1000


def forward(apps, schema_editor):
    from apps.locations.services import normalise
    Location = apps.get_model('locations', 'Location')
    last = 0
    while True:
        rows = list(Location.objects.filter(pk__gt=last, name__regex='[؀-ۿ]')
                    .order_by('pk').values_list('pk', 'name', 'match_key')[:BATCH])
        if not rows:
            break
        for pk, name, key in rows:
            new = normalise(name)
            if new != key:
                Location.objects.filter(pk=pk).update(match_key=new)
        last = rows[-1][0]
    for path, names in AR_ALIASES.items():
        node = Location.objects.filter(path=path).first()
        if node is None:
            continue
        have = {normalise(a) for a in node.aliases or []} | {normalise(node.name)}
        add = [n for n in names if normalise(n) not in have]
        if add:
            node.aliases = list(node.aliases or []) + add
            Location.objects.filter(pk=node.pk).update(aliases=node.aliases)


def backward(apps, schema_editor):
    Location = apps.get_model('locations', 'Location')
    for path, names in AR_ALIASES.items():
        node = Location.objects.filter(path=path).first()
        if node is not None and node.aliases:
            kept = [a for a in node.aliases if a not in names]
            if kept != node.aliases:
                Location.objects.filter(pk=node.pk).update(aliases=kept)


class Migration(migrations.Migration):

    dependencies = [
        ('locations', '0003_location_geocode'),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
