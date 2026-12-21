# FBG-142 (backend session 51): the organization a report was made in.

import django.db.models.deletion
from django.db import migrations, models


def backfill(apps, schema_editor):
    """CSV exports already record their organization in ``content``; other reports stay null."""
    Report = apps.get_model('reports', 'Report')
    Organization = apps.get_model('organizations', 'Organization')
    known = set(Organization.objects.values_list('pk', flat=True))
    for report in Report.objects.filter(report_type__in=('leads_csv', 'listings_csv')).only('pk', 'content'):
        raw = (report.content or {}).get('organization_id')
        try:
            import uuid
            org_id = uuid.UUID(str(raw))
        except (TypeError, ValueError):
            continue
        if org_id in known:
            Report.objects.filter(pk=report.pk).update(organization_id=org_id)


class Migration(migrations.Migration):

    dependencies = [
        ('organizations', '0032_fbg_session47_data'),
        ('reports', '0003_fbg_session46'),
    ]

    operations = [
        migrations.AddField(
            model_name='report',
            name='organization',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    related_name='reports', to='organizations.organization'),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
