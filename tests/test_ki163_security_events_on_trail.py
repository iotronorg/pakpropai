"""KI-163 (owner 2026-12-14): erasure empties a person's security events. KI-123: they are read from the trail."""
from django.db import connection
from django.test import TestCase
from rest_framework.test import APIClient

from apps.compliance.erasure import RTBFOrchestrator
from apps.core import audit as A
from apps.core.models import AuditEvent
from apps.security.models import ApiSecurityEvent
from tests.factories import make_client, make_developer, make_user

EVENTS = '/api/v1/security/events/'
CHECK = '/api/v1/security/chain-verify/'


def api(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


def admin(role='compliance_admin'):
    return make_user(role='admin', platform_role=role, is_staff=True)


def event(**kw):
    return ApiSecurityEvent.objects.create(**{
        'event_type': 'cross_tenant', 'severity': 4, 'ip_address': '198.51.100.7', 'endpoint': '/api/v1/leads/',
        'http_method': 'GET', 'threat_detail': 'other organization', 'request_id': 'req-1', **kw})


def clear_old_table():
    with connection.cursor() as cur:
        cur.execute('DELETE FROM api_security_events')


class ReaderTest(TestCase):
    def test_every_field_comes_from_the_trail(self):
        e = event(user_id='u1', organization_id='o1')
        clear_old_table()
        r = api(admin()).get(EVENTS).json()
        self.assertEqual((r['count'], r['next'], r['previous']), (1, None, None))
        row = r['results'][0]
        trail = AuditEvent.objects.get(source='security.ApiSecurityEvent')
        self.assertTrue(row.pop('created_at'))
        self.assertEqual(row, {
            'id': str(e.pk), 'event_type': 'cross_tenant', 'event_type_display': 'Cross-Tenant Access',
            'severity': 4, 'severity_display': 'Critical', 'ip_address': '198.51.100.7', 'user_id': 'u1',
            'organization_id': 'o1', 'endpoint': '/api/v1/leads/', 'http_method': 'GET',
            'threat_detail': 'other organization', 'request_id': 'req-1', 'record_hash': trail.record_hash})

    def test_filters_order_and_pages(self):
        event()
        event(event_type='auth_failure', ip_address='2001:DB8:0:0::1', organization_id='o2')
        for _ in range(20):
            event(event_type='jwt_anomaly', ip_address=None)
        c = api(admin())
        self.assertEqual([c.get(EVENTS, q).json()['count'] for q in (
            {}, {'event_type': 'auth_failure'}, {'ip': '198.51.100.7'}, {'org_id': 'o2'}, {'ip': '2001:db8::1'},
            {'ip': '2001:0DB8::0001'})], [22, 1, 1, 1, 1, 1])
        first, second = c.get(EVENTS).json(), c.get(EVENTS, {'page': 2}).json()
        self.assertEqual((len(first['results']), [x['event_type'] for x in second['results']]),
                         (20, ['auth_failure', 'cross_tenant']))
        self.assertIsNone(first['results'][0]['ip_address'])
        self.assertEqual(c.get(EVENTS, {'ip': 'nope'}).status_code, 400)

    def test_readers_are_unchanged(self):
        owner, _ = make_developer()
        for user, status in ((admin('super_admin'), 200), (admin('ops_admin'), 200), (admin(), 200),
                             (admin('support_admin'), 403), (owner, 403), (make_client(), 403)):
            for url in (EVENTS, CHECK):
                self.assertEqual(api(user).get(url).status_code, status, (user.platform_role, url))


class ErasureTest(TestCase):
    def test_an_erased_person_leaves_no_address_or_request_details(self):
        person, other = make_client(phone='+923001234567'), make_client()
        event(user_id=str(person.pk))
        event(threat_detail='payload with 923001234567', ip_address='203.0.113.5')
        event(user_id=str(other.pk), ip_address='192.0.2.1')
        orchestrator = RTBFOrchestrator()
        req = orchestrator.initiate(person.phone, None)
        orchestrator.execute(req)
        self.assertEqual(req.erasure_scope['security_events_redacted'], 2)
        c = api(admin())
        kept, *gone = c.get(EVENTS).json()['results']
        self.assertEqual((kept['ip_address'], kept['threat_detail']), ('192.0.2.1', 'other organization'))
        self.assertEqual(len(gone), 2)
        for row in gone:                                          # what happened stays, who and where does not
            self.assertEqual((row['event_type'], row['severity'], row['ip_address'], row['endpoint'],
                              row['threat_detail'], row['request_id']), ('cross_tenant', 4, None, '', '', ''))
        self.assertEqual(list(ApiSecurityEvent.objects.exclude(user_id=str(other.pk)).values_list(
            'ip_address', 'endpoint', 'threat_detail', 'request_id').distinct().order_by()), [(None, '', '', '')])
        self.assertEqual(ApiSecurityEvent.objects.get(user_id=str(other.pk)).ip_address, '192.0.2.1')
        self.assertTrue(c.get(CHECK).json()['valid'])


class NewestCheckTest(TestCase):
    def tamper(self, seq):
        with connection.cursor() as cur:
            cur.execute('ALTER TABLE audit_events DISABLE TRIGGER USER')
            cur.execute("UPDATE audit_events SET action = 'nothing.happened' WHERE seq = %s", [seq])
            cur.execute('ALTER TABLE audit_events ENABLE TRIGGER USER')

    def test_only_the_newest_rows_are_read(self):
        for _ in range(5):
            event()
        c = api(admin())
        self.assertEqual([(d['valid'], d['records_checked']) for d in (
            c.get(CHECK, {'limit': n}).json() for n in (3, 5, 1000))], [(True, 3), (True, 5), (True, 5)])
        self.tamper(2)
        self.assertTrue(c.get(CHECK, {'limit': 3}).json()['valid'])
        d = c.get(CHECK, {'limit': 4}).json()
        self.assertEqual((d['valid'], d['message']), (False, 'Chain broken at record 2: row changed'))
        self.assertEqual(A.verify().broken_at, 2)

    def test_empty(self):
        self.assertEqual(api(admin()).get(CHECK).json(),
                         {'valid': True, 'message': 'OK — empty log', 'records_checked': 0})
