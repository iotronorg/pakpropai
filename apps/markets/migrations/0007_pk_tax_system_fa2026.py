"""Session 45 (AI specialist review, 2026-12-01): Section 7E withdrawn by the Finance Act 2026 — update PK's label."""
from django.db import migrations

NEW = 'Pakistan FBR (advance tax 236C/236K, CGT, provincial stamp duty)'
OLD = 'Pakistan FBR (Section 7E CVT, CGT, WHT, Stamp Duty)'


def forward(apps, schema_editor):
    apps.get_model('markets', 'Market').objects.filter(code='PK', tax_system=OLD).update(tax_system=NEW)


def backward(apps, schema_editor):
    apps.get_model('markets', 'Market').objects.filter(code='PK', tax_system=NEW).update(tax_system=OLD)


class Migration(migrations.Migration):
    dependencies = [('markets', '0006_us_ca_schemas_ae_arabic')]
    operations = [migrations.RunPython(forward, backward)]
