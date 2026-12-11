"""FBG-158 (owner 2026-12-11): FreelanceAgentProfile is retired; copy its licence onto the agent when the
agent has none. The table is kept (read by nothing) so this can be undone; drop it in a later release."""
from django.db import migrations


def copy_licences(apps, schema_editor):
    Agent = apps.get_model('agents', 'Agent')
    Profile = apps.get_model('agents', 'FreelanceAgentProfile')
    for profile in Profile.objects.exclude(license_number='').iterator():
        Agent.objects.filter(user_id=profile.user_id, license_number='').update(
            license_number=profile.license_number.strip()[:100])


class Migration(migrations.Migration):
    dependencies = [('agents', '0016_encrypt_more_fields')]
    operations = [migrations.RunPython(copy_licences, migrations.RunPython.noop)]
