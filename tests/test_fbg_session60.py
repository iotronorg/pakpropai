"""Session 60: notifications per organization (UG-022), failed Stripe payments (KI-150), reports that
really run (KI-151)."""
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.billing.models import OrgSubscription, WebhookEvent
from apps.notifications.models import Notification
from apps.organizations.models import OrganizationMembership as M
from apps.reports.models import Report
from apps.reports.tasks import generate_report_task
from tests.factories import make_developer, make_live_property, make_membership, make_org, make_user

_LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
INBOX = '/api/v1/notifications/'
MARK = '/api/v1/notifications/mark-read/'


@override_settings(CACHES=_LOCMEM)
class WorkspaceNotificationsTest(TestCase):
    """UG-022: ``?organization=`` leaves out the person's other workspaces, and nothing else."""

    def setUp(self):
        self.user = make_user(role='client')
        self.a, self.b, self.left, self.agency = (make_org(n) for n in ('A', 'B', 'Left', 'Agency'))
        make_membership(self.user, self.a, role=M.Role.TEAM_MANAGER)
        make_membership(self.user, self.b, role=M.Role.VIEWER)
        make_membership(self.user, self.left, role=M.Role.VIEWER)
        M.objects.filter(user=self.user, organization=self.left).update(is_active=False)
        for title, org in (('in A', self.a), ('in B', self.b), ('personal', None), ('left', self.left),
                           ('as a buyer', self.agency)):
            Notification.objects.create(user=self.user, title=title, message='m', organization=org)
        self.c = APIClient()
        self.c.force_authenticate(self.user)

    def titles(self, **params):
        r = self.c.get(INBOX, params)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.data['count'], len(r.data['results']))
        return {n['title'] for n in r.data['results']}, r.data['unread_count']

    def test_each_workspace_has_its_own(self):
        self.assertEqual(self.titles(organization=self.a.pk), ({'in A', 'personal', 'left', 'as a buyer'}, 4))
        self.assertEqual(self.titles(organization=self.b.pk), ({'in B', 'personal', 'left', 'as a buyer'}, 4))

    def test_every_notification_is_in_some_workspace(self):
        seen = self.titles(organization=self.a.pk)[0] | self.titles(organization=self.b.pk)[0]
        self.assertEqual(seen, self.titles()[0])

    def test_without_the_parameter_everything_as_before(self):
        self.assertEqual(self.titles()[1], 5)
        self.assertEqual(len(self.titles(organization='')[0]), 5)

    def test_unread_and_counts_follow(self):
        Notification.objects.filter(title__in=('in B', 'personal')).update(is_read=True)
        self.assertEqual(self.titles(organization=self.a.pk, unread='true'), ({'in A', 'left', 'as a buyer'}, 3))

    def test_mark_all_leaves_the_other_workspace_unread(self):
        r = self.c.post(MARK, {'organization': str(self.a.pk)}, format='json')
        self.assertEqual(r.data['marked_read'], 4)
        self.assertEqual(list(Notification.objects.filter(is_read=False).values_list('title', flat=True)), ['in B'])
        self.assertEqual(self.c.post(MARK, {}, format='json').data['marked_read'], 1)

    def test_a_foreign_organization_shows_only_what_is_the_callers(self):
        other = make_user(role='client')
        Notification.objects.create(user=other, title='not mine', message='m', organization=self.agency)
        self.assertEqual(self.titles(organization=self.agency.pk)[0], {'personal', 'left', 'as a buyer'})

    def test_a_bad_id_is_refused(self):
        for r in (self.c.get(INBOX, {'organization': 'x'}), self.c.post(MARK, {'organization': 'x'}, format='json')):
            self.assertEqual(r.status_code, 400)
            self.assertIn('organization', r.json()['error_info']['fields'])
        self.assertEqual(Notification.objects.filter(is_read=True).count(), 0)

    def test_schema(self):
        from drf_spectacular.generators import SchemaGenerator
        s = SchemaGenerator().get_schema(public=True)
        params = {p['name'] for p in s['paths']['/api/v1/notifications/']['get']['parameters']}
        self.assertIn('organization', params)
        self.assertLessEqual({'event', 'path', 'entity', 'organization_id'},
                             set(s['components']['schemas']['NotificationItem']['properties']))


class _Event:
    id, type = 'evt_60', 'invoice.payment_failed'

    class data:
        object = {'customer': 'cus_60'}


@override_settings(CACHES=_LOCMEM)
class StripePaymentFailedTest(TestCase):
    """KI-150: the handler imported a module that does not exist, so the webhook answered 500 for ever."""

    def test_owner_is_told_and_stripe_gets_200(self):
        owner, org = make_developer()
        OrgSubscription.objects.update_or_create(organization=org, defaults={'stripe_customer_id': 'cus_60',
                                                                             'plan': 'basic'})
        with patch('apps.billing.stripe_service.StripeService.construct_webhook_event', return_value=_Event):
            for _ in range(2):                                  # Stripe may deliver twice
                r = APIClient().post('/api/v1/billing/webhook/stripe/', {}, format='json')
                self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(OrgSubscription.objects.get(organization=org).status, OrgSubscription.Status.PAST_DUE)
        self.assertEqual(WebhookEvent.objects.filter(event_id='evt_60').count(), 1)
        n = Notification.objects.get(user=owner, event='billing.payment_failed')
        self.assertEqual((n.organization_id, n.path), (org.pk, f'/w/{org.pk}/billing'))
        self.assertIn('Basic plan', n.message)


@override_settings(CACHES=_LOCMEM)
class ReportsRunTest(TestCase):
    """KI-151: the task itself, only the upload replaced (the old tests replaced the content builder)."""

    def setUp(self):
        self.owner, self.org = make_developer()

    def run_report(self, kind, prop=None, **inputs):
        report = Report.objects.create(user=self.owner, organization=self.org, report_type=kind, property=prop,
                                       content={'input': inputs})
        with patch('cloudinary.uploader.upload', return_value={'secure_url': 'https://x/r.pdf'}) as up:
            generate_report_task(str(report.pk))
        report.refresh_from_db()
        self.assertEqual(report.status, Report.Status.READY, kind)
        pdf = up.call_args.args[0]
        self.assertTrue(pdf.startswith(b'%PDF'))
        return report, pdf

    def test_property_analysis(self):
        prop = make_live_property(org=self.org, price=25_000_000, currency='PKR', size_value=10, size_unit='marla')
        report, pdf = self.run_report('property_analysis', prop)
        self.assertEqual(report.content['overview']['city'], prop.city)
        self.assertIn('Not a valuation', report.content['provenance']['disclaimer'])
        self.assertGreater(len(pdf), 5000)

    def test_property_analysis_in_another_market(self):
        prop = make_live_property(org=self.org, city='Dubai', location='Dubai Marina', price=2_000_000,
                                  currency='AED', country='AE', size_value=1000, size_unit='sqft')
        report, _ = self.run_report('property_analysis', prop)
        self.assertEqual(report.content['financial_analysis']['value_currency'], 'AED')

    def test_a_rental_is_not_valued_from_its_rent(self):
        prop = make_live_property(org=self.org, purpose='rent', price_type='monthly', price=90_000)
        report, _ = self.run_report('property_analysis', prop)
        self.assertEqual(list(report.content), ['error'])

    def test_the_other_kinds(self):
        prop = make_live_property(org=self.org, price=25_000_000, currency='PKR')
        self.run_report('tax_advisory', prop, ownership_type='filer', holding_years=2)
        self.run_report('tax_advisory', None, property_value=25_000_000)
        self.run_report('loan_eligibility', None, monthly_income=500_000, property_value=20_000_000, existing_emis=0)
        self.run_report('fraud_check', prop)
