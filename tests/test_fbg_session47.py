"""FBG-063…085 — gaps closed in backend session 47. Meta is always mocked."""
import json
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.compliance import consent
from apps.compliance.models import ConsentRecord, DataExportRequest
from apps.core.models import OutboxMessage
from apps.leads.models import ConversationMessage as CM, CRMContact, Lead
from apps.organizations.models import OrganizationInvite as Invite, OrganizationMembership as M
from apps.users.models import UserSession
from apps.whatsapp import automation, numbers
from apps.whatsapp.history import record
from apps.whatsapp.models import OrgWhatsAppConfig, WhatsAppSession
from apps.whatsapp.optout import opted_out_users
from tests.factories import make_agent, make_client, make_developer, make_lead, make_membership, make_org, make_user
from tests.test_runtime import LOCMEM

V1 = '/api/v1'
PHONE = '+923001112233'


def api(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


@override_settings(CACHES=LOCMEM)
class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer(org=make_org(name='Prime'))
        self.agent_user, self.agent = make_agent(org=self.org, is_active=True)
        self.person = make_user(phone=PHONE, name='Sara Khan')


class ManualLeadTest(Base):                                                    # FBG-065
    def add(self, user=None, **kw):
        return api(user or self.owner, self.org).post(
            f'{V1}/leads/', {'phone': PHONE, 'name': 'Mrs Khan (walk-in)', 'intent': 'buy', **kw}, format='json')

    def test_created_with_typed_name_only(self):
        r = self.add(notes='Came to the office', budget_min=1, budget_max=2, location_interest='Lahore',
                     assigned_agent_id=self.agent.pk)
        self.assertEqual(r.status_code, 201, r.data)
        lead = Lead.objects.get(pk=r.data['id'])
        self.assertEqual((lead.source, lead.organization, lead.assigned_agent, lead.city_interest),
                         ('manual', self.org, self.agent, 'Lahore'))
        self.assertEqual(r.data['name'], 'Mrs Khan (walk-in)')
        for path in ('leads/', f'leads/{lead.pk}/', 'leads/contacts/', f'leads/contacts/{self.person.pk}/',
                     'search/dashboard/?q=Sara', 'leads/?q=Sara', f'leads/{lead.pk}/client-context/'):
            body = api(self.owner, self.org).get(f'{V1}/{path}')
            self.assertNotIn('Sara Khan', body.content.decode(), path)
        self.assertEqual(CRMContact.objects.get(user=self.person).source, 'manual')
        self.person.refresh_from_db()
        self.assertEqual(self.person.name, 'Sara Khan')                      # the account is untouched

    def test_does_not_open_other_chats(self):
        other = make_org(name='Other')
        for org in (other, None):
            WhatsAppSession.objects.all().delete()
            s = WhatsAppSession.objects.create(phone=PHONE[1:], user=self.person, organization=org)
            record(s, direction='inbound', body='secret plan', wa_message_id='w')
            Lead.objects.all().delete()
            CRMContact.objects.all().delete()
            lead = self.add(assigned_agent_id=self.agent.pk).data['id']
            for u in (self.owner, self.agent_user):
                self.assertEqual(api(u, self.org).get(f'{V1}/inbox/whatsapp/{s.pk}/').status_code, 404)
                self.assertNotIn('secret', api(u, self.org).get(f'{V1}/leads/{lead}/messages/').content.decode())

    def test_duplicate_and_roles(self):
        first = self.add().data['id']
        r = self.add()
        self.assertEqual((r.status_code, r.data['error_info']['code'], r.data['lead_id']),
                         (409, 'lead.duplicate', first))
        r = self.add(self.agent_user)                                         # not the agent's lead
        self.assertEqual((r.status_code, r.data['lead_id']), (409, None))
        viewer = make_user(role='agent')
        make_membership(viewer, self.org, role='viewer')
        self.assertEqual(self.add(viewer, phone='+923009998877').status_code, 403)
        self.assertIn(self.add(make_client()).status_code, (400, 403))

    def test_agent_adds_for_self_only(self):
        _, other = make_agent(org=self.org, is_active=True)
        self.assertEqual(self.add(self.agent_user, assigned_agent_id=other.pk).status_code, 403)
        r = self.add(self.agent_user)
        self.assertEqual((r.status_code, r.data['assigned_agent_id']), (201, self.agent.pk))

    def test_validation(self):
        self.assertEqual(self.add(phone='0300').status_code, 400)
        self.assertEqual(self.add(budget_min=5, budget_max=1).status_code, 400)
        self.assertEqual(self.add(assigned_agent_id=999999).status_code, 400)


class InboxTest(Base):                                                         # FBG-063/064
    def test_one_conversation_and_delivery(self):
        lead = make_lead(self.person, self.org, assigned_agent=self.agent)
        s = WhatsAppSession.objects.create(phone=PHONE[1:], user=self.person, organization=self.org)
        record(s, direction='inbound', body='hi', wa_message_id='a')
        record(s, direction='outbound', body='hello', wa_message_id='b')
        CM.objects.filter(wa_message_id='b').update(delivery_status='read', status_at=timezone.now())
        r = api(self.owner, self.org).get(f'{V1}/inbox/whatsapp/{s.pk}/')
        self.assertEqual(r.status_code, 200, r.data)
        row = next(x for x in api(self.owner, self.org).get(f'{V1}/inbox/').data['results'] if str(x['id']) == str(s.pk))
        self.assertEqual(set(r.data), set(row))
        stranger, org2 = make_developer(org=make_org(name='Z'))
        self.assertEqual(api(stranger, org2).get(f'{V1}/inbox/whatsapp/{s.pk}/').status_code, 404)
        rows = {m['body']: m for m in api(self.owner, self.org).get(f'{V1}/leads/{lead.pk}/messages/').data['results']}
        self.assertEqual((rows['hello']['delivery_status'], rows['hi']['delivery_status']), ('read', None))
        self.assertIsNotNone(rows['hello']['status_at'])


class NumberTest(Base):                                                        # FBG-066/070
    def setUp(self):
        super().setUp()
        self.cfg = OrgWhatsAppConfig.objects.create(organization=self.org, phone_number_id='n1', waba_id='w1',
                                                    access_token='tok', is_active=True)

    def meta(self, *ids):
        r = MagicMock(status_code=200)
        r.json.return_value = {'data': [{'id': i} for i in ids]}
        return patch('apps.whatsapp.numbers.requests.get', return_value=r)

    def test_only_confirmed_numbers_receive(self):
        self.assertIsNone(numbers.org_for_number('n1'))
        with self.meta('zzz'), self.assertRaises(numbers.NumberError) as e:
            numbers.confirm(self.org, self.cfg)
        self.assertEqual(e.exception.code, 'whatsapp.number_not_yours')
        with self.meta('n1') as get:
            self.assertTrue(numbers.confirm(self.org, self.cfg))
        self.assertNotIn('tok', get.call_args.args[0] + str(get.call_args.kwargs['params']))
        self.assertEqual(numbers.org_for_number('n1'), self.org)

    def test_two_organizations_cannot_share(self):
        _, org2 = make_developer(org=make_org(name='Two'))
        org2.wa_phone_number_id = 'n1'
        org2.save()
        with self.meta('n1'), self.assertRaises(numbers.NumberError) as e:
            numbers.confirm(self.org, self.cfg)
        self.assertEqual(e.exception.code, 'whatsapp.number_taken')
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.org.wa_phone_number_id = 'n1'
            self.org.save()

    def inbound(self, text='hello'):
        from apps.whatsapp.router import MessageRouter
        self.org.wa_phone_number_id = 'n1'
        self.org.save()
        with patch('apps.whatsapp.router.MessageRouter._send_and_log') as send, \
                patch('apps.ai.service.get_service_manager') as ai:
            ai.return_value.process.return_value = 'AI says hi'
            MessageRouter.route({'id': 'wamid.1', 'from': PHONE[1:], 'type': 'text', 'text': {'body': text}},
                                PHONE[1:], phone_number_id='n1')
        return send, ai

    def test_ai_off_waits_for_team(self):
        OrgWhatsAppConfig.objects.update(ai_enabled=False)
        send, ai = self.inbound()
        ai.return_value.process.assert_not_called()
        send.assert_not_called()
        s = WhatsAppSession.objects.get(phone=PHONE[1:])
        self.assertIsNotNone(s.handoff_requested_at)
        self.assertTrue(CM.objects.filter(session=s, body='hello').exists())

    def test_stop_still_answered(self):
        OrgWhatsAppConfig.objects.update(ai_enabled=False, auto_reply_enabled=False)
        send, _ = self.inbound('STOP')
        send.assert_called_once()

    def test_consent_off_waits(self):
        consent.set_choice(self.person, consent.AI, False)
        self.assertFalse(automation.ai_replies(self.org, self.person))
        _, ai = self.inbound()
        ai.return_value.process.assert_not_called()


class ConsentTest(Base):                                                       # FBG-083/084/085
    def test_choices_and_marketing(self):
        c = api(self.person)
        r = c.get(f'{V1}/compliance/consent/')
        self.assertEqual({x['purpose']: x['is_active'] for x in r.data['results']}['marketing'], True)
        self.assertFalse(opted_out_users().filter(pk=self.person.pk).exists())
        c.post(f'{V1}/compliance/consent/', {'purpose': 'marketing', 'revoke': True}, format='json')
        self.assertTrue(opted_out_users().filter(pk=self.person.pk).exists())
        c.post(f'{V1}/compliance/consent/', {'purpose': 'marketing'}, format='json')
        self.assertFalse(opted_out_users().filter(pk=self.person.pk).exists())

    def test_stop_then_explicit_opt_in(self):
        from apps.whatsapp import optout
        s = WhatsAppSession.objects.create(phone=PHONE[1:], user=self.person, organization=self.org)
        consent.set_choice(self.person, consent.MARKETING, True)
        optout.apply(s, self.person, 'stop')
        self.assertTrue(opted_out_users().filter(pk=self.person.pk).exists())
        self.assertFalse(ConsentRecord.objects.get(user=self.person, purpose='marketing').is_active)
        consent.set_choice(self.person, consent.MARKETING, True)
        self.assertFalse(opted_out_users().filter(pk=self.person.pk).exists())

    def test_analytics_off_not_counted(self):
        from apps.properties import analytics as A
        with patch('apps.properties.analytics.transaction.on_commit') as commit:
            A.record_on_commit(A.SAVES, MagicMock(), self.person)
            commit.assert_called_once()
            consent.set_choice(self.person, consent.ANALYTICS, False)
            A.record_on_commit(A.SAVES, MagicMock(), self.person)
            commit.assert_called_once()

    def test_ai_off_blocks_lead_summary(self):
        lead = make_lead(self.person, self.org, assigned_agent=self.agent)
        consent.set_choice(self.person, consent.AI, False)
        for path in ('summarize', 'suggest-replies'):
            r = api(self.owner, self.org).post(f'{V1}/leads/{lead.pk}/{path}/')
            self.assertEqual((r.status_code, r.data['error_info']['code']), (403, 'ai.consent_off'))

    def test_export_get_lists_own_and_creates_nothing(self):
        DataExportRequest.objects.create(user=make_client())
        r = api(self.person).get(f'{V1}/compliance/export/')
        self.assertEqual((r.status_code, r.data['results']), (200, []))
        mine = DataExportRequest.objects.create(user=self.person)
        self.assertEqual([x['id'] for x in api(self.person).get(f'{V1}/compliance/export/').data['results']],
                         [str(mine.pk)])
        self.assertEqual(DataExportRequest.objects.filter(user=self.person).count(), 1)

    def test_delete_clears_cookies_and_codes(self):
        r = api(self.owner).delete(f'{V1}/compliance/my-data/')
        self.assertEqual((r.status_code, r.data['error_info']['code']), (409, 'account.owns_organization'))
        with patch('apps.compliance.tasks.execute_data_deletion.delay'):
            r = api(self.person).delete(f'{V1}/compliance/my-data/')
        self.assertEqual(r.status_code, 202)
        self.assertEqual(r.cookies['access_token'].value, '')
        self.assertEqual(r.cookies['refresh_token']['max-age'], 0)


class InviteTest(Base):                                                        # FBG-075
    NEW = '+923451234567'

    def invite(self, phone):
        return api(self.owner, self.org).post(f'{V1}/organizations/me/members/', {'phone': phone, 'role': 'agent'},
                                              format='json')

    def test_same_answer_and_no_message_to_unknown(self):
        known, new = self.invite(make_user().phone), self.invite(self.NEW)
        self.assertEqual((known.status_code, new.status_code), (201, 201))
        self.assertEqual(set(known.data), set(new.data))
        self.assertEqual(new.data['invitee_phone'], self.NEW)
        self.assertEqual(OutboxMessage.objects.filter(idempotency_key=f"org_invite:{new.data['id']}").count(), 0)
        self.assertEqual(self.invite(self.NEW).status_code, 409)
        self.assertEqual(self.invite('0345').status_code, 400)

    def test_appears_after_the_number_is_proved(self):
        from apps.users.services import OTPService
        iid = self.invite(self.NEW).data['id']
        user = make_user(phone=self.NEW, role='agent')
        self.assertEqual(api(user).get(f'{V1}/organizations/invites/').data, [])       # typed, not proved
        otp = OTPService.issue(self.NEW, purpose='otp_login')
        r = APIClient().post(f'{V1}/auth/otp/verify/', {'phone': self.NEW, 'code': otp.code}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual([i['id'] for i in api(user).get(f'{V1}/organizations/invites/').data], [iid])
        self.assertEqual(api(user).post(f'{V1}/organizations/invites/{iid}/accept/').status_code, 200)
        self.assertTrue(M.objects.filter(user=user, organization=self.org, is_active=True).exists())

    def test_expired_is_not_claimed_and_revoke_works(self):
        from apps.organizations.membership import claim_invites
        iid = self.invite(self.NEW).data['id']
        Invite.objects.filter(pk=iid).update(expires_at=timezone.now())
        self.assertEqual(claim_invites(make_user(phone=self.NEW)), 0)
        other = self.invite('+923457654321').data['id']
        self.assertEqual(api(self.owner, self.org).delete(f'{V1}/organizations/me/invites/{other}/').status_code, 204)


class SessionsTest(Base):                                                      # FBG-080/085
    def login(self, ua='Firefox'):
        c = APIClient(HTTP_USER_AGENT=ua)
        self.person.set_password('S3cure!pass99')
        self.person.save()
        r = c.post(f'{V1}/auth/login/', {'identifier': PHONE, 'password': 'S3cure!pass99'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        return c

    def test_list_and_end_one(self):
        a, b = self.login('Firefox'), self.login('Safari')
        rows = a.get(f'{V1}/auth/sessions/').data['results']
        self.assertEqual({(x['device'], x['current']) for x in rows}, {('Firefox', True), ('Safari', False)})
        other = next(x for x in rows if not x['current'])
        self.assertEqual(api(make_client()).delete(f"{V1}/auth/sessions/{other['id']}/").status_code, 404)
        self.assertEqual(a.delete(f"{V1}/auth/sessions/{other['id']}/").status_code, 204)
        self.assertEqual(b.get(f'{V1}/auth/me/').status_code, 401)
        self.assertEqual(b.post(f'{V1}/auth/token/refresh/').status_code, 401)
        self.assertEqual(a.get(f'{V1}/auth/me/').status_code, 200)

    def test_end_others_and_refresh_keeps_session(self):
        a, b = self.login(), self.login()
        self.assertEqual(a.post(f'{V1}/auth/token/refresh/').status_code, 200)
        self.assertEqual(UserSession.objects.count(), 2)
        self.assertEqual(a.delete(f'{V1}/auth/sessions/').data['ended'], 1)
        self.assertEqual(b.post(f'{V1}/auth/token/refresh/').status_code, 401)
        self.assertEqual(a.post(f'{V1}/auth/token/refresh/').status_code, 200)

    def test_password_change_reaches_a_renewed_session(self):
        a, b = self.login(), self.login()
        b.post(f'{V1}/auth/token/refresh/')
        r = a.post(f'{V1}/auth/password/change/', {'current_password': 'S3cure!pass99',
                                                   'new_password': 'N3w!pass99word'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(b.post(f'{V1}/auth/token/refresh/').status_code, 401)

    def test_older_session_gets_a_row_at_refresh(self):
        c = APIClient()
        c.cookies['refresh_token'] = str(RefreshToken.for_user(self.person))
        self.assertEqual(c.post(f'{V1}/auth/token/refresh/').status_code, 200)
        self.assertEqual(UserSession.objects.filter(user=self.person).count(), 1)

    def test_closed_account_can_sign_out_and_another_can_sign_in(self):
        a = self.login()
        other = make_client(phone='+923007776655')
        other.set_password('S3cure!pass99')
        other.save()
        self.person.is_active = False
        self.person.save()
        r = a.post(f'{V1}/auth/login/', {'identifier': other.phone, 'password': 'S3cure!pass99'}, format='json')
        self.assertEqual(r.status_code, 200)
        b = APIClient()
        b.cookies['access_token'] = 'broken'
        self.assertEqual(b.post(f'{V1}/auth/logout/').status_code, 200)


class ListingCountryTest(Base):                                                # FBG-071
    def test_country_from_the_organization(self):
        owner, org = make_developer(org=make_org(name='Dubai', country='AE'))
        r = api(owner, org).post(f'{V1}/properties/', {
            'title': 'Flat in Marina', 'description': 'x' * 60, 'city': 'Dubai', 'location': 'Marina',
            'category': 'residential', 'subtype': 'apartment', 'purpose': 'sale', 'price': 1_000_000,
            'size_value': 900, 'size_unit': 'sqft'}, format='json')
        self.assertEqual(r.status_code, 201, json.dumps(r.data, default=str))
        from apps.properties.models import Property
        self.assertEqual(Property.objects.get(pk=r.data['id']).market_id, 'AE')


class MigrationDataTest(Base):                                                 # FBG-068/070/075
    def test_old_rows_are_updated(self):
        import importlib
        from django.apps import apps
        from apps.organizations.models import OrgProvisioningRecord
        rec = OrgProvisioningRecord.objects.create(organization=self.org, error_detail='…?access_token=EAAsecret')
        inv = Invite.objects.create(organization=self.org, invitee=self.person, role='agent', expires_at=timezone.now())
        importlib.import_module('apps.organizations.migrations.0032_fbg_session47_data').forward(apps, None)
        rec.refresh_from_db()
        inv.refresh_from_db()
        self.assertNotIn('EAAsecret', rec.error_detail)
        self.assertEqual(inv.phone, PHONE)
        importlib.import_module('apps.organizations.migrations.0031_fbg_session47').refuse_shared_numbers(apps, None)
