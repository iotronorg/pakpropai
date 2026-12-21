"""T-6020 — load-test tooling: ``manage.py seed_load_data`` and ``config.settings.loadtest``."""
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings

from apps.enquiries.models import Enquiry
from apps.leads.models import Lead
from apps.organizations.models import Organization
from apps.properties.models import Property
from apps.users.models import User
from tests.factories import make_property

ROOT = Path(__file__).resolve().parent.parent


def seed(**kw):
    out = StringIO()
    args = {'confirm_database': connection.settings_dict['NAME'], 'listings': 40, 'orgs': 2,
            'agents_per_org': 2, 'leads_per_org': 10, 'batch': 15, **kw}
    call_command('seed_load_data', stdout=out, **args)
    return out.getvalue()


class SeedLoadDataTest(TestCase):
    def test_seeds_listings_the_way_production_stores_them(self):
        seed()
        qs = Property.objects.all()
        self.assertEqual(qs.count(), 40)
        self.assertFalse(qs.filter(is_sandbox=True).exists())
        self.assertFalse(qs.exclude(listing_owner_type='organization').exists())
        self.assertFalse(qs.filter(ref_no='').exists())
        self.assertFalse(qs.filter(size_m2__isnull=True).exists())
        self.assertFalse(qs.filter(geo_lat__isnull=True).exists())
        self.assertEqual(set(qs.values_list('market_id', flat=True)), {'PK'})
        self.assertGreater(qs.filter(status='published').count(), 20)
        ages = sorted(qs.values_list('created_at', flat=True))
        self.assertGreater((ages[-1] - ages[0]).days, 30)
        self.assertEqual(Organization.objects.filter(name__startswith='Load Test Org ').count(), 2)
        self.assertEqual(Lead.objects.count(), 20)
        self.assertFalse(Lead.objects.filter(is_sandbox=True).exists())
        self.assertTrue(Enquiry.objects.exists())
        self.assertFalse(User.objects.exclude(phone__startswith='+9239').exists())

    def test_deterministic_for_a_seed(self):
        seed(leads_per_org=0)
        first = list(Property.objects.order_by('ref_no').values_list('title', 'price'))
        call_command('seed_load_data', confirm_database=connection.settings_dict['NAME'], remove=True,
                     stdout=StringIO())
        self.assertFalse(Property.objects.exists())
        self.assertFalse(User.objects.exists())
        seed(leads_per_org=0)
        self.assertEqual(sorted(first, key=str), sorted(Property.objects.values_list('title', 'price'), key=str))

    def test_crm_only_on_existing_listings(self):
        seed(leads_per_org=0)
        seed(skip_listings=True, leads_per_org=5)
        self.assertEqual(Property.objects.count(), 40)
        self.assertEqual(Lead.objects.count(), 10)

    def test_guards(self):
        with self.assertRaisesMessage(CommandError, 'connected database'):
            seed(confirm_database='realtron')
        with override_settings(ENVIRONMENT='production'), self.assertRaisesMessage(CommandError, 'production'):
            seed()
        make_property(title='A real listing')
        with self.assertRaisesMessage(CommandError, 'not load-test data'):
            seed()
        self.assertEqual(Property.objects.count(), 1)


class LoadtestSettingsTest(SimpleTestCase):
    ENV = {'SECRET_KEY': 'x' * 60, 'DEBUG': 'False', 'ALLOWED_HOSTS': 'localhost', 'FRONTEND_URL': 'https://a.example',
           'DATABASE_URL': 'postgres://u:p@localhost:5432/db', 'DJANGO_SETTINGS_MODULE': 'config.settings.loadtest'}
    CODE = ('import django; django.setup(); from django.conf import settings; '
            'r = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]; '
            'print(r["property_search"], r["anon"], settings.DEBUG, settings.SECURE_SSL_REDIRECT)')

    def run_settings(self, environment):
        env = {**os.environ, **self.ENV, 'ENVIRONMENT': environment}
        return subprocess.run([sys.executable, '-c', self.CODE], cwd=ROOT, env=env, capture_output=True,
                              text=True, timeout=60)

    def test_lifts_rate_limits_and_keeps_production_settings(self):
        r = self.run_settings('loadtest')
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(r.stdout.split()[-4:], ['1000000/min', '1000000/min', 'False', 'True'])

    def test_refuses_production(self):
        r = self.run_settings('production')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('must not run in production', r.stderr)
