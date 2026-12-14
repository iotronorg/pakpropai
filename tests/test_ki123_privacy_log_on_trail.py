"""KI-123 (privacy log read from the audit trail), KI-164 (keyed subject), KI-165 (sanction IDs match)."""
import hashlib
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from apps.compliance.aml_gateway import AMLScreeningGateway
from apps.compliance.erasure import RTBFOrchestrator, _STEPS
from apps.compliance.models import ComplianceSanctionRecord, PrivacyAuditLog
from apps.core import audit as A
from apps.core.models import AuditEvent
from apps.organizations.models import OrganizationMembership
from tests.factories import make_client, make_developer, make_lead, make_membership, make_org, make_user

LOG = '/api/v1/compliance/privacy-audit/'
RTBF = '/api/v1/compliance/rtbf/'


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def admin(role):
    return make_user(role='admin', platform_role=role, is_staff=True)


class PrivacyLogReaderTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        self.rival, self.rival_org = make_developer(org=make_org(name='Rival'))
        self.boss = admin('compliance_admin')
        self.row = PrivacyAuditLog.objects.create(
            org=self.org, action='export_generated', actor=self.owner, subject_identifier='abc123',
            jurisdiction='PK', regulation='PDPA', details={'n': 1}, is_sensitive=True)
        PrivacyAuditLog.objects.create(org=self.rival_org, action='consent_change', jurisdiction='GDPR')

    def test_every_field_is_the_same_as_in_the_old_table(self):
        row = api(self.boss).get(LOG, {'action': 'export_generated'}).json()[0]
        created = row.pop('created_at')
        self.assertLess(abs((AuditEvent.objects.get(meta__legacy_id=str(self.row.pk)).at
                             - self.row.created_at).total_seconds()), 5)
        self.assertTrue(created)
        self.assertEqual(row, {
            'id': str(self.row.pk), 'action': 'export_generated', 'actor_id': str(self.owner.pk),
            'subject_identifier': 'abc123', 'jurisdiction': 'PK', 'regulation': 'PDPA', 'details': {'n': 1},
            'is_sensitive': True})

    def test_list_and_csv_no_longer_need_the_old_table(self):
        PrivacyAuditLog.objects.all().delete()
        self.assertEqual(len(api(self.boss).get(LOG).json()), 2)
        csv = api(self.boss).get(f'{LOG}export/').content.decode().splitlines()
        self.assertEqual(csv[0], 'id,action,subject_identifier,jurisdiction,regulation,is_sensitive,created_at')
        self.assertEqual(len(csv), 3)
        self.assertTrue(csv[2].startswith(f'{self.row.pk},export_generated,abc123,PK,PDPA,True,'), csv[2])

    def test_filters_and_readers_are_unchanged(self):
        boss = api(self.boss)
        self.assertEqual([r['action'] for r in boss.get(LOG).json()], ['consent_change', 'export_generated'])
        self.assertEqual(len(boss.get(LOG, {'jurisdiction': 'GDPR'}).json()), 1)
        self.assertEqual(len(boss.get(LOG, {'org': str(self.org.pk)}).json()), 1)
        self.assertEqual(boss.get(LOG, {'org': 'x'}).status_code, 400)
        self.assertEqual([r['action'] for r in api(self.owner).get(LOG).json()], ['export_generated'])
        self.assertEqual([r['action'] for r in api(self.owner).get(LOG, {'org': str(self.rival_org.pk)}).json()],
                         ['export_generated'])
        for role in ('ops_admin', 'support_admin', 'billing_admin', 'ai_admin'):
            self.assertEqual(api(admin(role)).get(LOG).status_code, 403, role)
        self.assertEqual(api(make_client()).get(LOG).status_code, 403)

    def test_other_privacy_events_of_the_trail_stay_out(self):
        A.record('whatsapp.opt_out', category='privacy', organization=self.org)
        self.assertEqual(len(api(self.owner).get(LOG).json()), 1)


class ErasureLinkTest(TestCase):
    """The organization follows its erasure requests, also after the colleague who started one is erased."""

    def test_the_request_stays_linked(self):
        owner, org = make_developer(org=make_org(name='Prime'))
        colleague, customer = make_user(role='agent'), make_client()
        make_membership(colleague, org, role=OrganizationMembership.Role.ORG_ADMIN)
        make_lead(customer, org=org)
        req = RTBFOrchestrator().initiate(customer.phone, org, requested_by_user=colleague)
        dict(_STEPS)['audit_events_redacted'](colleague)
        self.assertIsNotNone(AuditEvent.objects.get(action='privacy.erasure_initiated').redacted_at)
        PrivacyAuditLog.objects.all().delete()
        c = api(owner)
        self.assertEqual(c.get(LOG).json()[0]['details'], {'request_id': str(req.id)})
        self.assertEqual([r['id'] for r in c.get(RTBF).data['results']], [str(req.id)])
        self.assertEqual(c.get(f'{RTBF}{req.id}/').status_code, 200)
        rival, _ = make_developer(org=make_org(name='Rival'))
        self.assertEqual(api(rival).get(RTBF).data['count'], 0)
        self.assertEqual(api(rival).get(f'{RTBF}{req.id}/').status_code, 404)
        boss = api(admin('compliance_admin'))
        self.assertEqual(boss.get(RTBF, {'org': str(org.pk)}).data['count'], 1)
        self.assertTrue(A.verify().ok)


class SubjectIdentifierTest(TestCase):
    def test_a_phone_number_cannot_be_recovered_from_the_log(self):                # KI-164
        customer = make_client(phone='+923001234567')
        orchestrator = RTBFOrchestrator()
        req = orchestrator.initiate(customer.phone, None)
        orchestrator.execute(req)
        subjects = set(PrivacyAuditLog.objects.values_list('subject_identifier', flat=True))
        self.assertEqual(len(subjects), 1)                                        # both rows name the same person
        self.assertNotIn(hashlib.sha256(b'+923001234567').hexdigest(), subjects)
        self.assertEqual(len(subjects.pop()), 64)


class SanctionIdTest(TestCase):
    def test_an_id_added_in_the_console_matches_in_screening(self):                # KI-165
        _, org = make_developer()
        with patch('apps.core.models.AuditLog.log'):
            r = api(admin('compliance_admin')).post('/api/v1/compliance/sanctions/', {
                'name': 'Listed Person', 'id_number': ' 4210112345671 ', 'id_type': 'cnic'}, format='json')
        self.assertEqual(r.status_code, 201)
        rec = ComplianceSanctionRecord.objects.get()
        self.assertNotEqual(rec.id_number_hash, hashlib.sha256(b'4210112345671').hexdigest())
        result = AMLScreeningGateway.screen_entity('Someone Else', '4210112345671', 'cnic', org)
        self.assertEqual((result.status, result.matched_records), ('blocked', [rec]))

    def test_one_id_one_hash(self):
        self.assertEqual(len({AMLScreeningGateway._hash_id(v) for v in
                              ('42101-1234567-1', '4210112345671', ' 42101 1234567 1')}), 1)
        self.assertEqual(AMLScreeningGateway._hash_id('ab-123'), AMLScreeningGateway._hash_id('AB123'))
        self.assertEqual(AMLScreeningGateway._hash_id(' - '), '')
