"""QA-BE-054: the leads list runs the same number of queries however long it is. QA-BE-055: marketplace lists have an order.
QA-BE-060: the same for organizations, viewings, verifications, statistics and submissions."""
import warnings
from datetime import timedelta

from django.core.paginator import UnorderedObjectListWarning
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.marketplace.models import BrokerNetworkPartnership
from apps.whatsapp.models import WhatsAppSession
from tests.factories import make_client, make_developer, make_lead, make_org, make_property, make_user


class ListTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer()
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def lead(self, *ages):
        user = make_client()
        lead = make_lead(user, self.org)
        sessions = [WhatsAppSession.objects.create(user=user, organization=self.org, phone=user.phone) for _ in ages]
        for s, age in zip(sessions, ages):
            WhatsAppSession.objects.filter(pk=s.pk).update(last_message_at=timezone.now() - timedelta(hours=age))
        return lead, sessions

    def get(self):
        with CaptureQueriesContext(connection) as queries:
            r = self.client.get('/api/v1/leads/')
        self.assertEqual(r.status_code, 200, r.content)
        return {row['id']: row['wa_session_id'] for row in r.data['results']}, len(queries)

    def test_leads_list_has_constant_queries_and_the_right_session(self):
        with_session, (latest,) = self.lead(1)
        none, _ = self.lead()
        foreign = WhatsAppSession.objects.create(user=none.user, organization=make_org(), phone=none.user.phone)
        self.get()                                       # warm caches
        rows, few = self.get()
        self.assertEqual(rows, {str(with_session.pk): str(latest.pk), str(none.pk): None})
        self.assertNotIn(str(foreign.pk), rows.values())
        for _ in range(6):
            self.lead(2)
        rows, many = self.get()
        self.assertEqual((len(rows), many), (8, few))

    def test_marketplace_lists_have_an_order(self):
        for days in range(3):
            p = BrokerNetworkPartnership.objects.create(developer_org=self.org, broker_agent=make_user(role='agent'))
            BrokerNetworkPartnership.objects.filter(pk=p.pk).update(invited_at=timezone.now() - timedelta(days=days))
        for name in ('listings', 'partnerships', 'submissions', 'ledger'):
            with self.subTest(name), warnings.catch_warnings():
                warnings.simplefilter('error', UnorderedObjectListWarning)     # what paging an unordered list raises
                r = self.client.get(f'/api/v1/marketplace/{name}/')
                self.assertEqual(r.status_code, 200, r.content)
                if name == 'partnerships':
                    invited = [x['invited_at'] for x in r.data['results']]
                    self.assertEqual((len(invited), invited), (3, sorted(invited, reverse=True)))


class ConstantQueriesTest(TestCase):
    """Each list with 2 rows and with 8: the same number of queries."""

    def setUp(self):
        self.owner, self.org = make_developer()
        self.admin = make_user(role='admin', platform_role='super_admin')

    def check(self, path, add, rows, user=None):
        client = APIClient()
        client.force_authenticate(user or self.owner)

        def ask():
            client.get(path)
            with CaptureQueriesContext(connection) as queries:
                r = client.get(path)
            self.assertEqual(r.status_code, 200, r.content)
            return len(rows(r.data)), len(queries)
        for _ in range(2):
            add()
        n, few = ask()
        for _ in range(6):
            add()
        self.assertEqual(ask(), (n + 6, few), path)

    def test_organizations(self):
        self.check('/api/v1/organizations/', lambda: make_developer(org_name='X'), lambda d: d['results'], self.admin)

    def test_organization_rows_are_right(self):
        make_lead(make_client(), self.org)
        make_property(org=self.org)
        ownerless = make_org(name='Nobody')
        client = APIClient()
        client.force_authenticate(self.admin)
        rows = {r['id']: r for r in client.get('/api/v1/organizations/').data['results']}
        mine = rows[str(self.org.pk)]
        self.assertEqual((mine['admin_phone'], mine['agent_count'], mine['lead_count'], mine['property_count']),
                         (self.owner.phone, 0, 1, 1))
        self.assertEqual((rows[str(ownerless.pk)]['admin_phone'], rows[str(ownerless.pk)]['lead_count']), (None, 0))

    def test_viewings(self):
        from apps.leads.models import Appointment
        self.check('/api/v1/leads/appointments/', lambda: Appointment.objects.create(
            lead=make_lead(make_client(), self.org), scheduled_at=timezone.now()), lambda d: d['results'])

    def test_verifications(self):
        from apps.verification.models import DocumentScan, Verification

        def add():
            v = Verification.objects.create(property=make_property(org=self.org), requested_by=self.owner)
            for kind in ('cnic', 'cnic', 'other'):
                scan = DocumentScan.objects.create(document_type=kind, phone=self.owner.phone)
                getattr(v, 'document_scans').add(scan)
        self.check('/api/v1/verification/queue/', add, lambda d: d['results'], self.admin)
        client = APIClient()
        client.force_authenticate(self.admin)
        row = client.get('/api/v1/verification/queue/').data['results'][0]
        self.assertEqual((row['document_count'], sorted(row['document_types'])), (3, ['cnic', 'other']))

    def test_recent_conversations(self):
        from apps.leads.models import ConversationMessage
        self.check('/api/v1/organizations/me/ai-stats/', lambda: ConversationMessage.objects.create(
            lead=make_lead(make_client(), self.org), direction='inbound', channel='whatsapp', body='hi'),
            lambda d: d['recent_conversations'])

    def test_whatsapp_conversations_nobody_answered(self):
        from apps.whatsapp.models import WhatsAppSession
        self.check('/api/v1/whatsapp/history/', lambda: WhatsAppSession.objects.create(
            phone=(person := make_client()).phone.lstrip('+'), user=person, organization=self.org),
            lambda d: d['results'])

    def test_the_window_from_an_old_message(self):
        from apps.leads.models import ConversationMessage
        from apps.whatsapp.control import read_last_inbound, window_open
        from apps.whatsapp.models import WhatsAppSession
        wrote, silent = (WhatsAppSession.objects.create(phone=p, organization=self.org) for p in ('92300111', '92300222'))
        ConversationMessage.objects.create(session=wrote, direction='inbound', channel='whatsapp', body='hi')
        read_last_inbound([wrote, silent])
        with self.assertNumQueries(0):
            self.assertEqual((window_open(wrote), window_open(silent)), (True, False))

    def test_a_photo_without_a_file_does_not_fail_the_list(self):
        from apps.properties.models import PropertyImage
        PropertyImage.objects.create(property=make_property(org=self.org), image='')
        client = APIClient()
        client.force_authenticate(self.owner)
        r = client.get('/api/v1/properties/')
        self.assertEqual((r.status_code, r.data['results'][0]['primary_image']), (200, None))
