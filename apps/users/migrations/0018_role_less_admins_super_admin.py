"""
SEC-ADM-001 / KI-144 (owner decision 2026-12-12): every admin account without a platform role becomes
``super_admin`` — the access it already had through the role-less fallback, now explicit — so the
fallback can be removed (``apps/core/permissions``). Super admins can lower roles afterwards in the
console. Adds a value only; nothing is deleted. The reverse step does nothing: which accounts were
role-less is in the audit log rows this writes.
"""
from django.db import migrations


def assign_super_admin(apps, schema_editor):
    User = apps.get_model('users', 'User')
    AuditLog = apps.get_model('core', 'AuditLog')
    role_less = list(User.objects.filter(role='admin', platform_role__isnull=True)
                     .values_list('pk', flat=True))
    role_less += list(User.objects.filter(role='admin', platform_role='').values_list('pk', flat=True))
    if not role_less:
        return
    User.objects.filter(pk__in=role_less).update(platform_role='super_admin')
    # One audit row each (no actor: the release did it). Historical models send no signals, so the
    # unified trail's mirror does not copy these rows; the legacy audit log keeps them.
    AuditLog.objects.bulk_create([
        AuditLog(action='config', target_model='User', target_id=str(pk),
                 detail='Platform role none → super_admin (SEC-ADM-001 migration)',
                 before={'platform_role': None}, after={'platform_role': 'super_admin'})
        for pk in role_less])


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0017_fbg_session47'),
        ('core', '0005_backup_runs'),
    ]

    operations = [
        migrations.RunPython(assign_super_admin, migrations.RunPython.noop),
    ]
