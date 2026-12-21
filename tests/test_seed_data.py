"""KI-053: the local seed command runs (twice, idempotently); its accounts can log in with their roles."""
import re
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.management.commands import seed_data as seed
from apps.organizations.models import Organization, OrganizationMembership
from apps.users.models import User


def run_seed():
    call_command('seed_data', stdout=StringIO())


def org_accounts():
    return {seed.PHONES['developer']: 'owner', seed.PHONES['agent']: 'agent',
            **{row[0]: row[1] for row in seed.ORG_STAFF}}


def platform_accounts():
    return {seed.PHONES['admin']: 'super_admin', **{row[0]: row[1] for row in seed.PLATFORM_STAFF}}


@override_settings(DEBUG=True)                       # the test runner turns it off
class SeedDataTest(TestCase):
    def test_seed_runs_twice(self):
        run_seed()
        run_seed()

    def test_seed_admin_is_super_admin(self):
        run_seed()
        admin = User.objects.get(phone='+923000000001')
        self.assertEqual((admin.role, admin.platform_role, admin.is_staff), ('admin', 'super_admin', True))

    def test_seed_upgrades_older_admin(self):
        User.objects.create_user(phone='+923000000001', role='admin', is_staff=True, name='RealTron Admin')
        run_seed()
        self.assertEqual(User.objects.get(phone='+923000000001').platform_role, 'super_admin')

    def test_password_passes_the_validators(self):
        validate_password(seed.SEED_PASSWORD)

    def test_every_account_logs_in_with_its_role(self):
        run_seed()
        org = Organization.objects.get(slug=seed.ORG_SLUG)
        clients = {seed.PHONES['client']: None, seed.PHONES['client2']: None}
        expected = {**platform_accounts(), **org_accounts(), **clients}
        self.assertEqual(User.objects.count(), len(expected))
        for phone, role in expected.items():
            for identifier in (phone, User.objects.get(phone=phone).email):
                with self.subTest(identifier=identifier, role=role):
                    cache.clear()                    # login throttles
                    api = APIClient()
                    r = api.post('/api/v1/auth/login/', {'identifier': identifier,
                                                         'password': seed.SEED_PASSWORD}, format='json')
                    self.assertEqual(r.status_code, 200, r.content)
                    me = api.get('/api/v1/auth/me/').json()
                    memberships = [(m['organization_id'], m['role']) for m in me['memberships']]
                    if phone in platform_accounts():
                        self.assertEqual((me['role'], me['platform_role'], memberships), ('admin', role, []))
                    elif phone in clients:
                        self.assertEqual((me['role'], me['platform_role'], memberships), ('client', None, []))
                    else:
                        self.assertEqual((me['platform_role'], memberships), (None, [(str(org.pk), role)]))

    def test_owner_sees_the_organizations_data(self):
        run_seed()
        org = Organization.objects.get(slug=seed.ORG_SLUG)
        self.assertEqual(org.owner.phone, seed.PHONES['developer'])
        api = APIClient()
        api.force_authenticate(org.owner)
        for path, count in (('properties', 5), ('leads', 10)):
            r = api.get(f'/api/v1/{path}/', HTTP_X_ORGANIZATION_ID=str(org.pk))
            self.assertEqual((r.status_code, r.json()['count']), (200, count), path)

    def test_completes_data_of_an_older_run(self):
        from apps.agents.models import Agent
        from apps.leads.models import Lead
        from apps.properties.models import Property
        run_seed()
        agent_user = User.objects.get(phone=seed.PHONES['agent'])
        Property.objects.update(listing_owner_type='client', owner=agent_user, organization=None)
        Lead.objects.update(organization=None)
        Agent.objects.update(organization=None, employment_type='freelance')
        Organization.objects.all().delete()
        User.objects.update(password='!', email='')
        User.objects.filter(role='client').update(role='user')
        run_seed()
        self.assertEqual((Property.objects.count(), Lead.objects.count()), (5, 10))
        self.assertFalse(Property.objects.exclude(listing_owner_type='organization').exists())
        self.assertFalse(Lead.objects.filter(organization=None).exists())
        self.assertFalse(User.objects.filter(role='user').exists())
        self.assertEqual(dict(OrganizationMembership.objects.filter(is_active=True)
                              .values_list('user__phone', 'role')), org_accounts())
        self.assertTrue(all(u.check_password(seed.SEED_PASSWORD) for u in User.objects.all()))

    def test_keeps_a_changed_password(self):
        run_seed()
        owner = User.objects.get(phone=seed.PHONES['developer'])
        owner.set_password('Another-Pass-77')
        owner.save()
        run_seed()
        owner.refresh_from_db()
        self.assertTrue(owner.check_password('Another-Pass-77'))

    @override_settings(DEBUG=False)
    def test_refuses_without_debug(self):
        with self.assertRaises(CommandError):
            run_seed()
        self.assertFalse(User.objects.exists())

    def test_the_record_lists_every_account(self):
        run_seed()
        text = (Path(settings.BASE_DIR) / 'docs/DEMO_ACCOUNTS.md').read_text()
        self.assertIn(f'`{seed.SEED_PASSWORD}`', text)
        rows = dict(re.findall(r'^\| `(\w+)` \|.*?`(\+\d+)`', text, re.M))
        self.assertEqual(rows, {role: phone for phone, role in {**platform_accounts(), **org_accounts()}.items()})
        for user in User.objects.all():
            self.assertIn(f'| {user.name} | `{user.phone}` | `{user.email}` |', text)


class CreateSuperuserTest(TestCase):
    def test_is_a_platform_super_admin(self):
        with mock.patch.dict('os.environ', {'DJANGO_SUPERUSER_PASSWORD': 'Own-Strong-Pass-9'}):
            call_command('createsuperuser', phone='+923001112223', interactive=False, stdout=StringIO())
        user = User.objects.get(phone='+923001112223')
        self.assertEqual((user.role, user.platform_role, user.is_staff, user.is_superuser),
                         ('admin', 'super_admin', True, True))
        self.assertTrue(user.check_password('Own-Strong-Pass-9'))
