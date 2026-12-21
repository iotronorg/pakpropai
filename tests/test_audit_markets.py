"""KI-045 (session 45): property audits for AE, GB, US and CA use their own market rules."""
from django.test import TestCase

from apps.audit.models import AuditBenchmark
from apps.audit.pdf import OrgBrandContext, generate_audit_pdf_bytes
from apps.audit.services import AuditEngine


def run(**kw):
    base = dict(city='Dubai', location='Dubai Marina', property_type='apartment', estimated_value=2_000_000,
                value_currency='AED', area_sqm=100.0)
    base.update(kw)
    return AuditEngine.run(**base)


class MarketAuditTest(TestCase):
    def test_each_market_has_its_own_rules(self):
        cases = {'AE': ('Dubai', 'AED', 'Dubai Land Department'), 'GB': ('London', 'GBP', 'HM Land Registry'),
                 'US': ('New York', 'USD', 'County recorder'), 'CA': ('Toronto', 'CAD', 'Ontario Land Registry')}
        for code, (city, cur, authority) in cases.items():
            with self.subTest(code):
                r = run(city=city, location='Centre', value_currency=cur)
                self.assertEqual(r['market'], code)
                self.assertIn(authority, r['legal_checklist']['registration_authority'])
                text = str(r)
                for pk_word in ('FBR', 'Fard', 'CNIC', 'Marla', 'LDA', 'PLRA', 'NTN'):   # (legacy *_marla keys stay)
                    self.assertNotIn(pk_word, text, (code, pk_word))
                self.assertEqual(r['overview']['value_currency'], cur)
                self.assertGreater(r['financial_analysis']['true_cost_buyer']['total'], 2_000_000)

    def test_taxes_come_from_the_market_calculators(self):
        ae = run()['financial_analysis']['cost_lines']['buyer']
        self.assertEqual(ae[1], {'label': 'Transfer fee and registration', 'amount': 80_000 + 4_200 + 580})
        ad = run(city='Abu Dhabi')['financial_analysis']['cost_lines']['buyer']
        self.assertEqual(ad[1]['amount'], 40_000)                          # 2% in Abu Dhabi
        gb = run(city='London', value_currency='GBP', estimated_value=300_000)
        self.assertEqual(gb['financial_analysis']['tax_table']['transfer_tax'], 5_000)   # 2% of 125-250k
        ca = run(city='Toronto', value_currency='CAD', estimated_value=800_000)
        self.assertEqual(ca['financial_analysis']['loan_to_buy']['down_payment'], 160_000)
        self.assertGreater(ca['financial_analysis']['tax_table']['transfer_tax'], 20_000)  # ON + Toronto LTT

    def test_no_invented_benchmark_and_country_scoped_rows(self):
        AuditBenchmark.objects.update_or_create(country='PK', city='default', location_key='default', defaults=dict(
            price_per_unit_min=1, price_per_unit_max=2, size_unit='marla', currency='PKR', yield_pct=4, appr_pct=8,
            liq_months=4))
        r = run(city='London', value_currency='GBP')                 # GB has no benchmark rows
        self.assertEqual(r['market_analysis']['price_vs_market'], 'UNKNOWN')   # the PK default is not used
        self.assertIsNone(r['financial_analysis']['rental_analysis']['estimated_monthly_rent'])
        self.assertIsNone(r['financial_analysis']['roi_projections']['5_year'])
        r = run(estimated_value=2_500_000)            # seeded AE row: dubai marina 1,800-2,800 AED/sqft, 6% yield
        ma = r['market_analysis']
        self.assertEqual((ma['benchmark_ppm_min'], ma['benchmark_ppm_max']), (19_375, 30_139))   # per m²
        self.assertEqual(ma['price_vs_market'], 'FAIR')                       # 25,000/m² vs 24,757 mid
        self.assertEqual(r['financial_analysis']['rental_analysis']['estimated_monthly_rent'], 12_500)
        self.assertEqual(run(estimated_value=2_000_000)['market_analysis']['price_vs_market'], 'BELOW MARKET')

    def test_fraud_and_pdf(self):
        r = run(description='Urgent: bank details changed, pay to personal account')
        self.assertEqual(r['fraud_indicators']['risk'], 'high')
        self.assertIn(r['scores']['verdict'], ('CAUTION', 'AVOID'))
        for code, cur, city in (('AE', 'AED', 'Dubai'), ('US', 'USD', 'Austin')):
            pdf = generate_audit_pdf_bytes(run(value_currency=cur, city=city), brand_context=OrgBrandContext('Org'))
            self.assertTrue(pdf.startswith(b'%PDF'), code)

    def test_pakistan_unchanged_and_metres_converted(self):
        r = AuditEngine.run(city='Lahore', location='DHA Phase 5', property_type='house', estimated_value=50_000_000,
                            value_currency='PKR', area_sqm=10 * 25.2929)
        self.assertNotIn('market', r)
        self.assertEqual(r['overview']['area_marla'], 10.0)                   # web audits send m² (KI-045)
        self.assertEqual(r['overview']['price_per_marla'], 5_000_000)


class AuditToolMarketTest(TestCase):
    def test_tool_uses_the_agency_market(self):
        from apps.ai._tools_context import _ctx_org
        from apps.ai.tools import _audit_market
        from tests.factories import make_org
        token = _ctx_org.set(make_org(country='AE'))
        try:
            self.assertEqual(_audit_market(''), ('AED', 'AE'))
            self.assertEqual(_audit_market('gbp'), ('GBP', 'GB'))
        finally:
            _ctx_org.reset(token)
        self.assertEqual(_audit_market(''), ('PKR', 'PK'))


class RentPeriodTest(TestCase):
    def test_long_term_rent_needs_a_period_to_publish(self):          # KI-069
        from apps.properties.lifecycle import publish_problems
        from tests.factories import make_property
        p = make_property(purpose='rent_long', price=100_000, price_type='total')
        self.assertIn('price_type', publish_problems(p))
        p.price_type = 'per_month'
        self.assertNotIn('price_type', publish_problems(p))
