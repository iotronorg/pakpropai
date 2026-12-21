"""KI-166: the organization role, not the account type, decides who adds a listing in the workspace."""
from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.organizations.membership import change_role, remove_member, set_owner
from apps.organizations.models import Organization
from apps.properties.lifecycle import can_manage
from apps.properties.models import Property
from tests.factories import make_agent, make_client, make_developer, make_membership, make_property, make_user
from tests.test_fbg_scoping import api
from tests.test_runtime import LOCMEM

URL = '/api/v1/properties/'
BODY = {'title': 'New flat', 'city': 'Lahore', 'location': 'DHA', 'price': 100, 'category': 'residential',
        'size_value': 5, 'size_unit': 'marla', 'status': 'draft'}
STAFF = ('org_admin', 'team_manager', 'sales_manager', 'crm_operator')


@override_settings(CACHES=LOCMEM)
class StaffCreateListingTest(TestCase):
    def setUp(self):
        cache.clear()
        self.owner, self.org = make_developer()

    def member(self, role, account='client', org=None):
        user = make_user(role=account)
        return user, make_membership(user, org or self.org, role=role)

    def create(self, user, org=None, **extra):
        return api(user, org).post(URL, {**BODY, **extra}, format='json')

    def test_client_accounts_with_a_listing_role_create_edit_and_publish(self):
        for role in STAFF + ('agent', 'freelance_agent'):
            with self.subTest(role=role):
                user, _ = self.member(role)
                r = self.create(user, self.org)
                self.assertEqual(r.status_code, 201, r.content)
                p = Property.objects.get(pk=r.json()['id'])
                self.assertEqual((p.organization_id, p.listing_owner_type, p.owner_id),
                                 (self.org.pk, 'organization', user.pk))
                c = api(user, self.org)
                self.assertEqual(c.get(f'{URL}{p.pk}/').status_code, 200)
                r = c.patch(f'{URL}{p.pk}/', {'title': f'Flat {role}'}, format='json')
                self.assertEqual(r.status_code, 200, r.content)
                r = c.get(f'{URL}{p.pk}/transitions/')
                self.assertTrue({'published', 'pending_review'} & set(r.json()['allowed']), r.content)
                to = 'published' if 'published' in r.json()['allowed'] else 'pending_review'
                r = c.post(f'{URL}{p.pk}/transitions/', {'to': to}, format='json')
                self.assertEqual(r.status_code, 200, r.content)

    def test_without_the_header_the_primary_membership_decides(self):
        user, _ = self.member('crm_operator')
        self.assertEqual(self.create(user).status_code, 201)

    def test_viewers_are_refused_on_any_account(self):
        for account in ('client', 'agent', 'developer'):
            with self.subTest(account=account):
                user, _ = self.member('viewer', account)
                self.assertEqual(self.create(user, self.org).status_code, 403)
        self.assertFalse(Property.objects.exists())

    def test_clients_outsiders_and_former_members_are_refused(self):
        gone, m = self.member('team_manager')
        m.deactivate()
        _, other = make_developer(org_name='Other')
        outsider, _ = self.member('org_admin', org=other)
        for user, org in ((make_client(), None), (make_client(), self.org), (gone, self.org), (gone, None),
                          (outsider, self.org)):
            self.assertEqual(self.create(user, org).status_code, 403)
        self.assertFalse(Property.objects.exists())

    def test_the_named_organization_gets_the_listing(self):
        _, other = make_developer(org_name='Other')
        user, _ = self.member('sales_manager')
        make_membership(user, other, role='viewer')
        self.assertEqual(self.create(user, other).status_code, 403)
        r = self.create(user, self.org, organization=str(other.pk))
        self.assertEqual(Property.objects.get(pk=r.json()['id']).organization_id, self.org.pk)

    def test_agents_are_still_the_listing_agent(self):
        user, agent = make_agent(org=self.org)
        p = Property.objects.get(pk=self.create(user, self.org).json()['id'])
        self.assertEqual((p.listed_by_agent_id, p.owner_id), (agent.pk, None))

    def test_trial_limit_applies(self):
        Organization.objects.filter(pk=self.org.pk).update(plan=Organization.Plan.TRIAL)
        for _ in range(10):
            make_property(org=self.org)
        user, _ = self.member('crm_operator')
        self.assertEqual(self.create(user, self.org).status_code, 403)

    def test_leaving_or_becoming_a_viewer_hands_the_listings_over(self):
        for leave in (lambda m: remove_member(m, actor=self.owner),
                      lambda m: change_role(self.owner, m, 'viewer')):
            user, m = self.member('sales_manager')
            p = Property.objects.get(pk=self.create(user, self.org).json()['id'])
            private = make_property(owner=user)
            leave(m)
            p.refresh_from_db()
            private.refresh_from_db()
            self.assertEqual((p.owner_id, private.owner_id), (self.owner.pk, user.pk))
            self.assertFalse(can_manage(user, p))

    def agent_listing(self):
        user, agent = make_agent(org=self.org)
        p = Property.objects.get(pk=self.create(user, self.org).json()['id'])
        self.assertTrue(can_manage(user, p))
        return user, agent, p

    def assert_handed_over(self, user, p, to=None):
        p = Property.objects.get(pk=p.pk)
        self.assertEqual((p.listed_by_agent_id, p.owner_id), (None, (to or self.owner).pk))
        self.assertFalse(can_manage(user, p))
        self.assertIn(api(user).patch(f'{URL}{p.pk}/', {'title': 'Mine'}, format='json').status_code, (403, 404))

    def test_an_agent_who_is_removed_or_becomes_a_viewer_hands_over(self):
        for leave in (lambda m: remove_member(m, actor=self.owner),
                      lambda m: change_role(self.owner, m, 'viewer')):
            user, _, p = self.agent_listing()
            leave(user.memberships.get(organization=self.org))
            self.assert_handed_over(user, p)

    def test_an_agent_who_moves_to_another_organization_hands_over(self):
        _, other = make_developer(org_name='Other')
        user, agent, p = self.agent_listing()
        agent.organization = other
        agent.save()
        self.assert_handed_over(user, p)

    def test_listings_elsewhere_and_of_colleagues_are_untouched(self):
        _, other = make_developer(org_name='Other')
        user, agent, _ = self.agent_listing()
        _, colleague, theirs = self.agent_listing()
        elsewhere = make_property(org=other, listed_by_agent=agent)
        remove_member(user.memberships.get(organization=self.org), actor=self.owner)
        theirs.refresh_from_db()
        elsewhere.refresh_from_db()
        self.assertEqual((theirs.listed_by_agent_id, elsewhere.listed_by_agent_id), (colleague.pk, agent.pk))

    def test_a_listing_recorded_under_a_colleague_keeps_them_as_owner(self):
        user, agent = make_agent(org=self.org)
        colleague, _ = self.member('sales_manager')
        p = make_property(org=self.org, owner=colleague, listed_by_agent=agent)
        remove_member(user.memberships.get(organization=self.org), actor=self.owner)
        self.assert_handed_over(user, p, to=colleague)

    def test_a_replaced_owner_hands_over_to_the_new_one(self):
        p = make_property(org=self.org, owner=self.owner)
        new = make_user(role='developer')
        set_owner(self.org, new)
        self.assert_handed_over(self.owner, p, to=new)
