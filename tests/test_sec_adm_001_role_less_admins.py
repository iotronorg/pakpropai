"""SEC-ADM-001 / KI-144 (owner decision 2026-12-12).

Admin accounts with no ``platform_role`` used to pass every ``platform_roles(...)`` check as legacy full
admins. Migration ``users 0018`` gives each of them ``super_admin`` (the access they had, now explicit,
audited) and the fallback is gone: a role-less admin passes no platform check, gets no platform alerts,
and is not listing staff.
"""
from importlib import import_module

from django.apps import apps as django_apps
from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.models import AuditLog
from apps.core.permissions import PlatformAudit, PlatformUsersRead, is_platform_role
from apps.notifications.services import platform_admins
from apps.properties.lifecycle import is_staff
from apps.users.models import User
from tests.factories import make_user

migration = import_module('apps.users.migrations.0018_role_less_admins_super_admin')


class _Req:
    def __init__(self, user):
        self.user = user


class FallbackRemovedTest(TestCase):
    def setUp(self):
        self.role_less = make_user(role='admin', platform_role=None)
        self.blank = make_user(role='admin', platform_role='')
        self.super = make_user(role='admin', platform_role='super_admin')
        self.ops = make_user(role='admin', platform_role='ops_admin')

    def test_permission_classes(self):
        for user in (self.role_less, self.blank):
            self.assertFalse(PlatformAudit().has_permission(_Req(user), None))
            self.assertFalse(PlatformUsersRead().has_permission(_Req(user), None))
            self.assertFalse(is_platform_role(user))
            self.assertFalse(is_platform_role(user, 'ops_admin'))
        self.assertTrue(PlatformAudit().has_permission(_Req(self.super), None))
        self.assertTrue(PlatformAudit().has_permission(_Req(self.ops), None))
        self.assertTrue(is_platform_role(self.ops, 'ops_admin'))
        self.assertFalse(is_platform_role(self.ops))          # super admin only

    def test_endpoints_refuse_a_role_less_admin(self):
        c = APIClient()
        c.force_authenticate(self.role_less)
        self.assertEqual(c.get('/api/v1/auth/users/').status_code, 403)
        c.force_authenticate(self.super)
        self.assertEqual(c.get('/api/v1/auth/users/').status_code, 200)

    def test_alerts_and_listing_staff(self):
        self.assertEqual(set(platform_admins('ops_admin')), {self.super, self.ops})
        self.assertFalse(is_staff(self.role_less))
        self.assertTrue(is_staff(self.ops))


class MigrationTest(TestCase):
    def test_role_less_admins_become_super_admins_with_an_audit_row(self):
        role_less = make_user(role='admin', platform_role=None)
        blank = make_user(role='admin', platform_role='')
        billing = make_user(role='admin', platform_role='billing_admin')
        agent = make_user(role='agent')
        migration.assign_super_admin(django_apps, None)
        for user in (role_less, blank, billing, agent):
            user.refresh_from_db()
        self.assertEqual((role_less.platform_role, blank.platform_role), ('super_admin', 'super_admin'))
        self.assertEqual(billing.platform_role, 'billing_admin')          # an existing role is kept
        self.assertIsNone(agent.platform_role)                            # only admin accounts
        rows = AuditLog.objects.filter(target_model='User', detail__contains='SEC-ADM-001')
        self.assertEqual({r.target_id for r in rows}, {str(role_less.pk), str(blank.pk)})
        self.assertEqual(rows.first().after, {'platform_role': 'super_admin'})

    def test_running_again_changes_nothing(self):
        make_user(role='admin', platform_role=None)
        migration.assign_super_admin(django_apps, None)
        migration.assign_super_admin(django_apps, None)
        self.assertEqual(AuditLog.objects.filter(detail__contains='SEC-ADM-001').count(), 1)
        self.assertFalse(User.objects.filter(role='admin', platform_role__isnull=True).exists())
