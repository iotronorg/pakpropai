"""KI-053: the local seed command runs (twice, idempotently)."""
from io import StringIO

from django.core.management import call_command
from django.test import TestCase


class SeedDataTest(TestCase):
    def test_seed_runs_twice(self):
        call_command('seed_data', stdout=StringIO())
        call_command('seed_data', stdout=StringIO())

    def test_seed_admin_is_super_admin(self):
        from apps.users.models import User
        call_command('seed_data', stdout=StringIO())
        admin = User.objects.get(phone='+923000000001')
        self.assertEqual((admin.role, admin.platform_role, admin.is_staff), ('admin', 'super_admin', True))

    def test_seed_upgrades_older_admin(self):
        from apps.users.models import User
        User.objects.create_user(phone='+923000000001', role='admin', is_staff=True, name='RealTron Admin')
        call_command('seed_data', stdout=StringIO())
        self.assertEqual(User.objects.get(phone='+923000000001').platform_role, 'super_admin')
