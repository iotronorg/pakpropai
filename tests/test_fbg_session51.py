"""FBG-136…156 — gaps closed in backend session 51 (frontend sessions 52–63)."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.leads.models import Appointment, CRMContact, ConversationMessage, Lead, LeadListing, LeadOffer
from apps.organizations.models import OrganizationMembership as M
from apps.properties.models import Property
from tests.factories import (make_agent, make_developer, make_lead, make_live_property, make_membership,
                             make_org, make_property, make_scan, make_user)

V1 = '/api/v1'


def api(user=None, org=None):
    c = APIClient()
    if user is not None:
        c.force_authenticate(user)
    if org is not None:
        c.credentials(HTTP_X_ORGANIZATION_ID=str(org.pk))
    return c


def admin(role=None):
    return make_user(role='admin', platform_role=role, is_staff=True)


def schema():
    from drf_spectacular.generators import SchemaGenerator
    return SchemaGenerator().get_schema(public=True)


# ── FBG-136: scans linked to no request ───────────────────────────────────────

class UnlinkedScansTest(TestCase):
    def test_verification_none(self):
        dev, org = make_developer()
        linked, _ = make_scan(make_property(org=org), dev)
        from apps.verification.models import DocumentScan
        loose = DocumentScan.objects.create()
        r = api(admin('super_admin')).get(f'{V1}/verification/documents/?verification=none')
        self.assertEqual(r.status_code, 200)
        self.assertEqual([row['id'] for row in r.data['results']], [loose.pk])
        self.assertNotIn(linked.pk, [row['id'] for row in r.data['results']])


# ── FBG-137: funnel per period, nested ───────────────────────────────────────

class FunnelPeriodTest(TestCase):
    def test_steps_nested_over_the_period(self):
        from apps.leads import pipeline
        dev, org = make_developer()
        pipeline.first_stage(org)                                  # default stages
        won = pipeline.stages(org)[-1]
        won.kind = 'won'
        won.save()
        a, b, c, d = (make_lead(make_user(), org) for _ in range(4))
        Lead.objects.filter(pk=a.pk).update(status='qualified')
        Appointment.objects.create(lead=b, scheduled_at=timezone.now())
        LeadOffer.objects.create(lead=c, organization=org, amount=100, currency='PKR')
        Lead.objects.filter(pk=d.pk).update(stage=won)             # won without an offer still counts below
        old = make_lead(make_user(), org)
        Lead.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=90))
        r = api(dev, org).get(f'{V1}/reports/funnel/')
        self.assertEqual(r.status_code, 200)
        steps = {s['key']: s['count'] for s in r.data['period']['steps']}
        self.assertEqual(steps, {'leads': 4, 'qualified': 4, 'viewing': 3, 'offer': 2, 'won': 1})
        self.assertEqual(r.data['period']['steps'][0]['pct_of_previous'], 100.0)
        self.assertIn('stages', r.data)                            # the legacy all-time stages stay
        self.assertEqual(api(dev, org).get(f'{V1}/reports/funnel/?from=bad').status_code, 400)


# ── FBG-138: listing performance limited to the active organization ──────────

class ListingScopeTest(TestCase):
    def test_own_listing_elsewhere_left_out(self):
        from apps.reports.listing_performance import scope_q
        org, other = make_org(), make_org(name='Other')
        user, agent = make_agent(org=org)
        mine_here = make_property(org=org, listed_by_agent=agent)
        mine_elsewhere = make_property(owner=user)
        q = Property.objects.filter(scope_q(user, org, manager=False))
        self.assertIn(mine_here, q)
        self.assertNotIn(mine_elsewhere, q)
        self.assertIn(mine_elsewhere, Property.objects.filter(scope_q(user, None, manager=False)))
        self.assertNotIn(make_property(org=other), Property.objects.filter(scope_q(user, org, manager=True)))


# ── FBG-139 / 140: AI usage for viewers; stop state ──────────────────────────

class AIUsageViewerTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        self.viewer = make_user(role='developer')
        make_membership(self.viewer, self.org, role=M.Role.VIEWER)

    def test_viewer_reads_costs_and_tokens(self):
        for path in ('ai/costs/', 'ai/token-usage/'):
            self.assertEqual(api(self.viewer, self.org).get(f'{V1}/{path}').status_code, 200, path)
        agent, _ = make_agent(org=self.org)
        self.assertEqual(api(agent, self.org).get(f'{V1}/ai/costs/').status_code, 403)

    def test_budget_says_when_stopped(self):
        from apps.ai import kill_switch
        r = api(self.viewer, self.org).get(f'{V1}/ai/token-budget/')
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.data['stopped'])
        kill_switch.stop(reason='test', organization=self.org)
        r = api(self.viewer, self.org).get(f'{V1}/ai/token-budget/')
        self.assertEqual(r.data['stopped']['scope'], 'organization')


# ── FBG-141: bot activity per organization and period; calendar months ───────

class BotReportOrgTest(TestCase):
    def test_org_reader_sees_own_org_with_handoffs(self):
        from apps.leads.models import LeadActivity
        from apps.whatsapp.models import WhatsAppSession
        dev, org = make_developer()
        other_dev, other = make_developer(org_name='Other')
        client = make_user()
        lead = make_lead(client, org)
        WhatsAppSession.objects.create(phone=client.phone, user=client, organization=org)
        WhatsAppSession.objects.create(phone='+15550001', organization=other)
        LeadActivity.objects.create(lead=lead, action='handover', meta={'requested': True})
        LeadActivity.objects.create(lead=lead, action='handover', meta={'from': 'AI', 'to': str(dev.pk)})
        r = api(dev, org).get(f'{V1}/reports/bot/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['organization_id'], str(org.pk))
        self.assertEqual(r.data['total_sessions'], 1)
        self.assertEqual((r.data['period']['handoffs_requested'], r.data['period']['taken_over']), (1, 1))
        self.assertEqual(len(r.data['period']['daily']), 30)
        agent, _ = make_agent(org=org)
        self.assertEqual(api(agent, org).get(f'{V1}/reports/bot/').status_code, 403)

    def test_handoff_request_recorded(self):
        from apps.leads.models import LeadActivity
        from apps.whatsapp import control
        from apps.whatsapp.models import WhatsAppSession
        dev, org = make_developer()
        client = make_user()
        lead = make_lead(client, org)
        session = WhatsAppSession.objects.create(phone=client.phone, user=client, organization=org)
        with patch('apps.whatsapp.control.session_lead', return_value=lead):
            control.request_handoff(session)
        self.assertTrue(LeadActivity.objects.filter(lead=lead, action='handover', meta__requested=True).exists())

    def test_wa_token_months_each_once(self):
        from apps.reports.analytics_engine import compute_wa_token_usage
        dev, org = make_developer()
        with patch('apps.reports.analytics_engine.timezone.now',
                   return_value=timezone.datetime(2026, 3, 31, tzinfo=timezone.get_current_timezone())):
            months = [m['period'] for m in compute_wa_token_usage(org)['monthly']]
        self.assertEqual(months, ['2025-10', '2025-11', '2025-12', '2026-01', '2026-02', '2026-03'])


# ── FBG-142 / 143: reports and CSV exports ────────────────────────────────────

class ReportsAndExportsTest(TestCase):
    def setUp(self):
        cache.clear()
        self.dev, self.org = make_developer()

    def test_mine_has_organization_and_filter(self):
        c = api(self.dev, self.org)
        r = c.post(f'{V1}/reports/generate/', {'report_type': 'leads_csv'}, format='json')
        self.assertEqual(r.status_code, 202)
        rows = c.get(f'{V1}/reports/mine/').data
        self.assertEqual(rows[0]['organization_id'], str(self.org.pk))
        self.assertTrue(rows[0]['download'].endswith('/download/'))
        self.assertEqual(c.get(f'{V1}/reports/mine/?organization=none').data, [])
        self.assertEqual(c.get(f'{V1}/reports/mine/?organization=bad').status_code, 400)

    def test_bad_filters_refused_at_start(self):
        c = api(self.dev, self.org)
        r = c.post(f'{V1}/reports/generate/', {'report_type': 'leads_csv', 'created_after': 'not-a-day',
                                               'status': 'nope'}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(set(r.data['error_info']['fields']), {'created_after', 'status'})

    def test_phone_written_as_is(self):
        from apps.reports.exports import _safe
        self.assertEqual(_safe('+923001234567'), '+923001234567')
        self.assertEqual(_safe('=HYPERLINK("x")'), '\'=HYPERLINK("x")')
        self.assertEqual(_safe('+1 (555) =x'), "'+1 (555) =x")
        self.assertEqual(_safe(-5), '-5')

    def test_failed_report_notifies_with_target(self):
        from apps.notifications.models import Notification
        from apps.reports.models import Report
        from apps.reports.tasks import generate_report_task
        report = Report.objects.create(user=self.dev, organization=self.org, report_type='tax_advisory')
        with patch('apps.reports.tasks._build_content', side_effect=RuntimeError('boom')):
            generate_report_task(str(report.pk))
        n = Notification.objects.filter(user=self.dev, event='report.failed').first()
        self.assertIsNotNone(n)
        self.assertEqual(n.path, f'/w/{self.org.pk}/reports')

    def test_exports_have_their_own_limit(self):
        from apps.core.throttles import ReportGenerateThrottle
        from rest_framework.test import APIRequestFactory
        from rest_framework.request import Request
        from rest_framework.parsers import JSONParser
        raw = APIRequestFactory().post('/x', {'report_type': 'leads_csv'}, format='json')
        raw.user = self.dev
        req = Request(raw, parsers=[JSONParser()])
        req.user = self.dev
        t = ReportGenerateThrottle()
        t.allow_request(req, None)
        self.assertEqual(t.scope, 'report_export')


# ── FBG-144: a listing takes only its organization's agents ──────────────────

class AssignedAgentOrgTest(TestCase):
    def test_other_orgs_agent_refused(self):
        dev, org = make_developer()
        _, mine = make_agent(org=org, is_active=True)
        _, theirs = make_agent(org=make_org(name='Other'))
        prop = make_property(org=org, owner=dev)
        c = api(dev, org)
        r = c.patch(f'{V1}/properties/{prop.pk}/', {'assigned_agent': theirs.pk}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data['error_info']['field_codes']['assigned_agent'], 'agent_other_organization')
        r = c.patch(f'{V1}/properties/{prop.pk}/', {'assigned_agent': mine.pk}, format='json')
        self.assertEqual(r.status_code, 200, r.data)


# ── FBG-145 / 146: price type, sizes, licence codes ──────────────────────────

class FactsAndCodesTest(TestCase):
    def test_moderation_facts(self):
        from types import SimpleNamespace

        from apps.moderation.views import ModerationDetailSerializer
        p = make_property(price_type='per_year', purpose='rent_long', size_value=850, size_unit='sqft')
        facts = ModerationDetailSerializer().get_facts(SimpleNamespace(listing=p))
        self.assertEqual((facts['price_type'], facts['size_value'], facts['size_unit']), ('per_year', 850.0, 'sqft'))

    def test_licence_problem_codes_in_envelope(self):
        from rest_framework.exceptions import ValidationError

        from apps.core.errors import _field_codes
        from apps.markets.licensing import problems
        p = make_property(country='AE', currency='AED')
        Property.objects.filter(pk=p.pk).update(market_id='AE')
        p.refresh_from_db()
        with self.settings(LICENCE_REQUIRED_MARKETS=['AE']):
            out = problems(p)
        self.assertEqual(out['attributes.rera_permit_number'].code, 'licence.permit_required')
        exc = ValidationError(out)
        self.assertEqual(_field_codes(exc, exc.detail)['attributes.rera_permit_number'], 'licence.permit_required')

    def test_search_summary_has_size_parts(self):
        from apps.properties.listing_search import summary
        s = summary(make_property(size_value=10, size_unit='marla'))
        self.assertEqual((s['size_value'], s['size_unit']), (10.0, 'marla'))


# ── FBG-147: words → criteria ────────────────────────────────────────────────

class SearchParseTest(TestCase):
    def test_parse(self):
        dev, org = make_developer()
        model = {'location': 'DHA Phase 6, Lahore', 'purpose': 'buy', 'min_bedrooms': 3, 'max_price': 50_000_000,
                 'not_understood': ['near my office'], 'junk': 'x'}
        with patch('apps.ai.llm.complete_json', return_value=model) as m:
            r = api(dev, org).post(f'{V1}/search/parse/', {'text': '3 bed house in DHA 6 under 5 crore'},
                                   format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['criteria']['bedrooms']['min'], 3)
        self.assertEqual(r.data['criteria']['purpose'], 'sale')
        self.assertEqual(r.data['not_understood'], ['near my office'])
        self.assertEqual(m.call_args.args[0], 'search.parse')

    def test_prompt_takes_the_market(self):
        import apps.ai.search_parse  # noqa: F401
        from apps.ai import llm
        from apps.ai.prompts import market_vars
        for country in ('PK', 'AE', 'GB'):
            text = llm.render('search.parse', {'text': 'x', 'fields': '{}'}, country=country).text
            self.assertIn(f"usual unit here is {market_vars(country)['area_unit']}", text)

    def test_model_unavailable(self):
        from apps.ai.llm import LLMUnavailable
        dev, org = make_developer()
        with patch('apps.ai.llm.complete_json', side_effect=LLMUnavailable('down')):
            r = api(dev, org).post(f'{V1}/search/parse/', {'text': 'flat in Lahore'}, format='json')
        self.assertEqual(r.status_code, 503)
        self.assertEqual(api().post(f'{V1}/search/parse/', {'text': 'x'}, format='json').status_code, 401)


# ── FBG-148: hits with photo and lister; codes; a lead's kept listings ───────

class SearchHitsAndKeptListingsTest(TestCase):
    def test_hit_has_slug_lister_and_codes(self):
        make_live_property(title='Flat', city='Lahore', purpose='sale', price=10_000_000, bedrooms=3,
                           country='PK', currency='PKR', price_type='total')
        r = api().post(f'{V1}/search/', {'market': 'PK', 'location': {'free_text': 'Lahore'}, 'purpose': 'sale',
                                         'price': {'max': 20_000_000}}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        hit = r.data['results'][0]
        self.assertTrue(hit['listing']['slug'])
        self.assertIn('lister', hit['listing'])
        self.assertIn('image', hit['listing'])
        self.assertEqual(len(hit['reason_codes']), len(hit['reasons']))
        self.assertIn('within_budget', [c['code'] for c in hit['reason_codes']])

    def test_keep_list_remove(self):
        dev, org = make_developer()
        lead = make_lead(make_user(), org)
        listing = make_live_property(title='Kept')
        c = api(dev, org)
        r = c.post(f'{V1}/leads/{lead.pk}/listings/', {'property': str(listing.pk), 'note': 'Good fit'},
                   format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(c.post(f'{V1}/leads/{lead.pk}/listings/', {'property': str(listing.pk)},
                                format='json').status_code, 200)
        rows = c.get(f'{V1}/leads/{lead.pk}/listings/').data
        self.assertEqual((len(rows), rows[0]['note'], rows[0]['listing']['title']), (1, 'Good fit', 'Kept'))
        hidden = make_property(org=make_org(name='Other'), status='draft')
        self.assertEqual(c.post(f'{V1}/leads/{lead.pk}/listings/', {'property': str(hidden.pk)},
                                format='json').status_code, 400)
        self.assertEqual(c.delete(f'{V1}/leads/{lead.pk}/listings/{listing.pk}/').status_code, 204)
        self.assertFalse(LeadListing.objects.exists())
        stranger, _ = make_developer(org_name='Stranger')
        self.assertEqual(api(stranger).get(f'{V1}/leads/{lead.pk}/listings/').status_code, 404)


# ── FBG-149: narrative language ──────────────────────────────────────────────

class NarrativeLanguageTest(TestCase):
    def test_language_reaches_the_prompt_and_checks(self):
        from apps.ai import comparison_narrative as N
        comparison = {'items': [{'id': 'a', 'price': {'amount': 100, 'currency': 'PKR'}},
                                {'id': 'b', 'price': {'amount': 200, 'currency': 'PKR'}}]}
        reply = {'sentences': [{'text': 'القائمة A سعرها ١٠٠ والقائمة B سعرها ٢٠٠.', 'cells': ['A.price', 'B.price']},
                               {'text': 'القائمة A هي الأفضل.', 'cells': ['A.price']}]}
        with patch('apps.ai.llm.complete_json', return_value=reply) as m:
            out = N.narrative(comparison, country='PK', lang='ar')
        self.assertEqual(m.call_args.args[1]['language'], 'Modern Standard Arabic')
        self.assertEqual(len(out['sentences']), 1)                 # Arabic digits read; "the best" refused
        self.assertEqual(out['left_out'], [{'problems': ['judgement_or_advice']}])
        self.assertEqual(out['language'], 'ar')

    def test_bad_lang_refused(self):
        dev, org = make_developer()
        a, b = make_live_property(), make_live_property()
        r = api(dev).get(f'{V1}/compare/narrative/?ids={a.pk},{b.pk}&lang=fr')
        self.assertIn(r.status_code, (400, 403))                  # 403 when the feature is off


# ── FBG-150 / 151: investment return with a loan; scenarios and codes ────────

class InvestmentReturnTest(TestCase):
    def test_principal_repaid_and_costs_counted(self):
        from apps.properties import investment as I
        r = I.calculate({'price': 5_000_000, 'monthly_rent': 30_000, 'country': 'ZZ', 'currency': 'XXX',
                         'down_payment_pct': 30, 'interest_rate_pct': 15, 'tenure_years': 10, 'holding_years': 5,
                         'purchase_costs': 100_000, 'appreciation_pct': [0, -5]})
        flat, fall = r['scenarios']
        self.assertEqual(flat['principal_repaid'], 3_500_000 - flat['loan_balance_at_end'])
        self.assertGreater(flat['principal_repaid'], 1_000_000)
        self.assertEqual(flat['total_return'],
                         flat['cash_flow_total'] + flat['price_change'] + flat['principal_repaid'] - 100_000)
        self.assertGreater(flat['roi_pct'], -100)                  # was −134 % (s60)
        self.assertLess(fall['value_at_end'], 5_000_000)           # FBG-151: a fall is a scenario
        self.assertEqual(r['disclaimer_code'], 'investment.disclaimer')

    def test_payments_stop_after_tenure(self):
        from apps.properties import investment as I
        r = I.calculate({'price': 1_000_000, 'monthly_rent': 5_000, 'country': 'ZZ', 'currency': 'XXX',
                         'down_payment_pct': 50, 'interest_rate_pct': 5, 'tenure_years': 2, 'holding_years': 4,
                         'purchase_costs': 0, 'appreciation_pct': [0], 'vacancy_pct': 0, 'maintenance_pct': 0,
                         'annual_property_tax': 0})
        s = r['scenarios'][0]
        payment = next(f['value'] for f in r['figures'] if f['name'] == 'monthly_loan_payment')
        self.assertAlmostEqual(s['cash_flow_total'], 60_000 * 4 - payment * 12 * 2, delta=24)
        self.assertEqual(s['loan_balance_at_end'], 0)
        self.assertIn('loan_paid_off', [n['code'] for n in r['note_codes']])

    def test_growth_limits(self):
        from apps.properties import investment as I
        with self.assertRaises(I.InvestmentError):
            I.calculate({'price': 1, 'monthly_rent': 1, 'country': 'ZZ', 'currency': 'XXX',
                         'appreciation_pct': [-51]})


# ── FBG-152: pending actions ─────────────────────────────────────────────────

class PendingActionTest(TestCase):
    def test_fields_and_refusal_status(self):
        from apps.ai.models import PendingAction
        dev, org = make_developer()
        action = PendingAction.objects.create(
            conversation_key='x', organization=org, user=dev, tool='book_viewing', side_effect='write',
            args='{}', args_hash='h', prompt='Book it?\n\nTuesday 10:00\n\nReply *YES* to confirm or *NO* to cancel.',
            expires_at=timezone.now() + timedelta(minutes=5))
        c = api(dev)
        row = c.get(f'{V1}/pending-actions/').data
        row = (row.get('results') if isinstance(row, dict) else row)[0]
        self.assertEqual((row['organization_id'], row['question'], row['summary']),
                         (str(org.pk), 'Book it?', 'Tuesday 10:00'))
        PendingAction.objects.filter(pk=action.pk).update(status='expired')
        r = c.post(f'{V1}/pending-actions/{action.pk}/decline/')
        self.assertEqual(r.status_code, 409)
        self.assertEqual((r.data['status'], r.data['error_info']['code']), ('expired', 'action_not_pending'))


# ── FBG-153: copilot suggestions ─────────────────────────────────────────────

class CopilotSourcesTest(TestCase):
    def setUp(self):
        from apps.whatsapp.models import WhatsAppSession
        self.dev, self.org = make_developer()
        self.client_user = make_user()
        self.session = WhatsAppSession.objects.create(phone=self.client_user.phone, user=self.client_user,
                                                      organization=self.org, conversation_mode='AGENT_MANAGED')

    def test_reply_from_the_message_and_none_on_failure(self):
        from apps.whatsapp.copilot_stream import CopilotIntent, CopilotRecommendationEngine as E
        with patch('apps.ai.llm.complete') as m:
            m.return_value.text = '["Yes, it is available.", "Shall I book a visit?"]'
            item = E._ai_response(CopilotIntent('availability'), self.session, self.org, 'Is the flat still free?')
        self.assertEqual(m.call_args.args[1]['last_inbound'], 'Is the flat still free?')
        self.assertEqual(item.payload['suggested_reply'], 'Yes, it is available.')
        with patch('apps.ai.llm.complete', side_effect=RuntimeError('down')):
            self.assertIsNone(E._ai_response(CopilotIntent('x'), self.session, self.org, 'hello'))

    def test_no_cards_without_a_search(self):
        from apps.whatsapp.copilot_stream import CopilotIntent, CopilotRecommendationEngine as E
        make_live_property(org=self.org, ai_score=99)
        self.assertEqual(E._inventory_cards(CopilotIntent('x'), self.org, self.session), [])

    def test_doc_links_by_phone(self):
        from apps.verification.models import DocumentScan
        from apps.whatsapp.copilot_stream import CopilotRecommendationEngine as E
        DocumentScan.objects.create(phone=self.client_user.phone, document_type='other')
        DocumentScan.objects.create(phone='+10000000', document_type='other')
        self.assertEqual(len(E._doc_links(self.session, self.org)), 1)


# ── FBG-155 / 156: contacts and offers ───────────────────────────────────────

class ContactsAndOffersTest(TestCase):
    def setUp(self):
        self.dev, self.org = make_developer()
        self.a, self.b = make_user(name='Aisha'), make_user(name='Bilal')
        self.lead_a = make_lead(self.a, self.org)
        self.lead_b = make_lead(self.b, self.org)
        CRMContact.objects.create(organization=self.org, user=self.a, tags=['vip', 'dha'])
        CRMContact.objects.create(organization=self.org, user=self.b, tags=['vip'])

    def test_last_message_sort_and_tags(self):
        ConversationMessage.objects.create(lead=self.lead_a, direction='inbound', body='hi', channel='whatsapp')
        c = api(self.dev, self.org)
        rows = c.get(f'{V1}/leads/contacts/?ordering=-last_message_at').data['results']
        self.assertEqual(rows[0]['id'], str(self.a.pk))
        self.assertIsNotNone(rows[0]['last_message_at'])
        self.assertIsNone(rows[1]['last_message_at'])
        self.assertEqual(c.get(f'{V1}/leads/contacts/?ordering=name').status_code, 400)
        self.assertEqual(c.get(f'{V1}/leads/contacts/tags/').data,
                         [{'tag': 'vip', 'contacts': 2}, {'tag': 'dha', 'contacts': 1}])
        self.assertEqual(c.get(f'{V1}/leads/{self.lead_a.pk}/').data['contact_id'], str(self.a.pk))

    def test_offer_lead_name(self):
        LeadOffer.objects.create(lead=self.lead_a, organization=self.org, amount=100, currency='PKR')
        rows = api(self.dev, self.org).get(f'{V1}/leads/offers/').data
        rows = rows.get('results', rows) if isinstance(rows, dict) else rows
        self.assertEqual(rows[0]['lead_name'], 'Aisha')


# ── Schema ────────────────────────────────────────────────────────────────────

class Session51SchemaTest(TestCase):
    def test_new_contracts_declared(self):
        s = schema()
        comps, paths = s['components']['schemas'], s['paths']
        for name in ('SalesFunnelPeriod', 'BotReportPeriod', 'ComparisonNarrative', 'InvestmentResult',
                     'SearchParse', 'KeptListing', 'ContactPage', 'ContactTag', 'AIStopState'):
            self.assertIn(name, comps)
        self.assertIn('/api/v1/search/parse/', paths)
        self.assertIn('/api/v1/leads/contacts/tags/', paths)
        self.assertIn('/api/v1/leads/{id}/listings/', paths)
        self.assertIn('stopped', comps['TokenBudgetStatus']['properties'])
        self.assertIn('lead_name', comps['Offer']['properties'])
        self.assertIn('LanguageEnum', comps)                        # existing name kept
