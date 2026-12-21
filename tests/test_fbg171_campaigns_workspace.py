"""FBG-171: campaigns for the workspace screens (SCR-ORG-096…098).

``campaigns.manage`` = owner and org admin of the organization the request names (membership),
or a legacy developer's own organization. Everyone else is refused with ``campaigns.forbidden``;
refused status changes and bad schedules carry stable codes.
"""
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.campaigns.campaign_manager import TemplateInfo
from apps.campaigns.models import Campaign
from apps.organizations.models import OrganizationMembership as M
from tests.factories import make_agent, make_developer, make_membership, make_org, make_user
from tests.test_campaigns import connect_whatsapp

_LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
URL = '/api/v1/campaigns/'


def client_for(user, org=None):
    c = APIClient()
    c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


@override_settings(CACHES=_LOCMEM)
class CampaignWorkspaceScopeTest(TestCase):
    def setUp(self):
        self.owner, self.org = make_developer()
        self.org_admin = make_user(role='client')
        make_membership(self.org_admin, self.org, role=M.Role.ORG_ADMIN)
        self.campaign = Campaign.objects.create(organization=self.org, created_by=self.owner,
                                                name='Spring', meta_template_name='spring_offer')
        connect_whatsapp(self.org)

    def code(self, r):
        return r.json()['error_info']['code']

    # ── who may manage ─────────────────────────────────────────────────────
    def test_org_admin_by_membership_manages_campaigns(self):
        c = client_for(self.org_admin, self.org)
        r = c.get(URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual([row['id'] for row in r.data['results']], [str(self.campaign.id)])
        r = c.post(URL, {'name': 'New', 'meta_template_name': 'hello', 'audience_filter': 'warm'}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        made = Campaign.objects.get(pk=r.data['id'])
        self.assertEqual((made.organization, made.created_by, made.status),
                         (self.org, self.org_admin, Campaign.Status.DRAFT))
        self.assertEqual(c.get(f'{URL}{self.campaign.id}/progress/').status_code, 200)
        with patch('apps.campaigns.tasks.dispatch_campaign_to_recipients') as task:
            task.delay = MagicMock()
            r = c.post(f'{URL}{self.campaign.id}/send/')
        self.assertEqual(r.status_code, 200, r.data)
        task.delay.assert_called_once_with(str(self.campaign.id))

    def test_org_admin_without_the_header_uses_the_primary_membership(self):
        self.assertEqual(client_for(self.org_admin).get(URL).status_code, 200)

    def test_legacy_developer_without_the_header_still_works(self):
        r = client_for(self.owner).get(URL)
        self.assertEqual(r.data['count'], 1)

    def test_other_roles_are_refused_with_a_code(self):
        manager = make_user(role='client')
        make_membership(manager, self.org, role=M.Role.TEAM_MANAGER)
        agent_user, _ = make_agent(org=self.org)
        for user in (manager, agent_user, make_user(role='client')):
            c = client_for(user)
            for method, path in (('get', URL), ('post', URL), ('get', f'{URL}{self.campaign.id}/'),
                                 ('post', f'{URL}{self.campaign.id}/send/'),
                                 ('get', f'{URL}{self.campaign.id}/progress/'),
                                 ('get', f'{URL}templates/')):
                r = getattr(c, method)(path, {'name': 'x'} if method == 'post' else None, format='json')
                self.assertEqual(r.status_code, 403, (user.pk, method, path))
                self.assertEqual(self.code(r), 'campaigns.forbidden')
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, Campaign.Status.DRAFT)

    def test_header_for_another_org_gives_that_orgs_scope_only(self):
        other_owner, other = make_developer(org_name='Other')
        Campaign.objects.create(organization=other, created_by=other_owner, name='Theirs')
        make_membership(self.org_admin, other, role=M.Role.AGENT)       # agent there, admin here
        self.assertEqual(self.code(client_for(self.org_admin, other).get(URL)), 'campaigns.forbidden')
        r = client_for(self.org_admin, self.org).get(URL)
        self.assertEqual([row['name'] for row in r.data['results']], ['Spring'])

    def test_no_access_to_another_orgs_campaign(self):
        other_owner, other = make_developer(org_name='Other')
        theirs = Campaign.objects.create(organization=other, created_by=other_owner, name='Theirs')
        c = client_for(self.org_admin, self.org)
        self.assertEqual(c.get(f'{URL}{theirs.id}/').status_code, 404)
        self.assertEqual(c.post(f'{URL}{theirs.id}/send/').status_code, 404)
        self.assertEqual(c.get(f'{URL}{theirs.id}/progress/').status_code, 404)

    # ── templates ──────────────────────────────────────────────────────────
    def test_templates_for_org_admin_by_membership(self):
        tpl = TemplateInfo(name='spring_offer', language='en', category='MARKETING',
                           body_preview='Hi {{1}}', components=[])
        with patch('apps.campaigns.campaign_manager.MetaTemplateFetcher.list_templates',
                   return_value=[tpl]) as fetch:
            r = client_for(self.org_admin, self.org).get(f'{URL}templates/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data[0]['name'], 'spring_offer')
        self.assertEqual(fetch.call_args.args[0], self.org)

    def test_platform_admin_outside_an_org_gets_no_templates(self):
        r = client_for(make_user(role='admin')).get(f'{URL}templates/')
        self.assertEqual((r.status_code, r.data), (200, []))

    # ── coded refusals ─────────────────────────────────────────────────────
    def test_status_and_schedule_refusals_are_coded(self):
        c = client_for(self.org_admin, self.org)
        cid = self.campaign.id
        self.assertEqual(self.code(c.post(f'{URL}{cid}/cancel/')), 'campaigns.not_cancellable')
        self.assertEqual(self.code(c.post(f'{URL}{cid}/schedule/', {}, format='json')),
                         'campaigns.schedule_required')
        self.assertEqual(self.code(c.post(f'{URL}{cid}/schedule/', {'scheduled_at': 'soon'}, format='json')),
                         'campaigns.schedule_invalid')
        past = (timezone.now() - timezone.timedelta(hours=1)).isoformat()
        self.assertEqual(self.code(c.post(f'{URL}{cid}/schedule/', {'scheduled_at': past}, format='json')),
                         'campaigns.schedule_past')

        self.campaign.status = Campaign.Status.SENT
        self.campaign.save()
        for method, path, code in (('post', f'{URL}{cid}/send/', 'campaigns.not_sendable'),
                                   ('post', f'{URL}{cid}/schedule/', 'campaigns.not_schedulable'),
                                   ('patch', f'{URL}{cid}/', 'campaigns.not_editable'),
                                   ('delete', f'{URL}{cid}/', 'campaigns.not_deletable')):
            r = getattr(c, method)(path, {'name': 'x'} if method == 'patch' else None, format='json')
            self.assertEqual((r.status_code, self.code(r)), (400, code), path)
            self.assertTrue(r.json()['detail'])

    def test_send_without_own_number_is_409(self):
        org2 = make_org(name='No number')
        admin2 = make_user(role='client')
        make_membership(admin2, org2, role=M.Role.OWNER)
        camp = Campaign.objects.create(organization=org2, created_by=admin2, name='x')
        r = client_for(admin2, org2).post(f'{URL}{camp.id}/send/')
        self.assertEqual((r.status_code, self.code(r)), (409, 'whatsapp.not_configured'))
