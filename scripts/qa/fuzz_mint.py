"""Fuzz accounts on the throw-away e2e database (client, org owner, super admin); prints bearer tokens as JSON."""
import json, django
django.setup()
from django.contrib.auth import get_user_model
from rest_framework_simplejwt.tokens import RefreshToken
from apps.organizations.models import Organization, OrganizationMembership
U = get_user_model()
out = {}
def tok(u):
    r = RefreshToken.for_user(u); r['mfa'] = True
    return str(r.access_token)
c, _ = U.objects.get_or_create(phone='+923001110001', defaults={'role': 'client', 'name': 'Fuzz Consumer'})
out['consumer'] = tok(c)
org = Organization.objects.first()
o, _ = U.objects.get_or_create(phone='+923001110002', defaults={'role': 'agent', 'name': 'Fuzz Owner'})
OrganizationMembership.objects.get_or_create(user=o, organization=org, defaults={'role': 'owner', 'is_active': True})
out['owner'] = tok(o); out['owner_org'] = str(org.pk)
a, _ = U.objects.get_or_create(phone='+923001110003', defaults={'role': 'admin', 'name': 'Fuzz Admin', 'is_staff': True})
for f, v in (('platform_role', 'super_admin'),):
    if hasattr(a, f): setattr(a, f, v)
a.save()
out['admin'] = tok(a)
print(json.dumps(out))
