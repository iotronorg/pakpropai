"""FBG-075: the number of existing invitations. FBG-068: stored provisioning errors could quote an access token."""
from django.db import migrations
from django.db.models import OuterRef, Subquery

TEXT = 'Provisioning failed. Run it again to see the reason.'


def forward(apps, schema_editor):
    Invite = apps.get_model('organizations', 'OrganizationInvite')
    User = apps.get_model('users', 'User')
    Invite.objects.filter(phone='', invitee__isnull=False).update(
        phone=Subquery(User.objects.filter(pk=OuterRef('invitee_id')).values('phone')[:1]))
    Record = apps.get_model('organizations', 'OrgProvisioningRecord')
    Record.objects.exclude(error_detail='').update(error_detail=TEXT)


class Migration(migrations.Migration):

    dependencies = [('organizations', '0031_fbg_session47'), ('users', '0016_user_locale_time_zone')]

    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
