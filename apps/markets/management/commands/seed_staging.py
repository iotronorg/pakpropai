"""
Staging data for one or all launch markets (T-5016).

    python manage.py seed_staging --market AE
    python manage.py seed_staging --market all

Per market: a staging agency (with a firm licence where the market needs one), its owner, an agent
(with a broker licence), and sale and rent listings in the main city, published through the normal
lifecycle rules (so publish checks run). AE adds an Arabic listing with permit and cheques.
Idempotent (keyed on the agency slug and listing titles). Refused when ENVIRONMENT=production.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.markets.readiness import MARKETS

# market → (owner phone, agent phone, city, locality, currency, unit, [(title, purpose, price, price_type, extra)])
DATA = {
    'PK': ('+923005550001', '+923005550002', 'Lahore', 'DHA', 'PKR', 'marla', [
        ('[Staging] 10 marla house, DHA', 'sale', 45_000_000, 'total', {}),
        ('[Staging] 2-bed flat for rent, Gulberg', 'rent_long', 85_000, 'per_month', {}),
    ]),
    'AE': ('+971505550001', '+971505550002', 'Dubai', 'Dubai Marina', 'AED', 'sqft', [
        ('[Staging] 1BR apartment, Dubai Marina', 'sale', 1_650_000, 'total', {'rera_permit_number': '7114213900'}),
        ('[Staging] 2BR apartment for rent, Marina', 'rent_long', 140_000, 'per_year',
         {'rera_permit_number': '7114213901', 'rent_cheques': 4}),
        ('[Staging] شقة غرفتين للإيجار في دبي مارينا', 'rent_long', 150_000, 'per_year',
         {'rera_permit_number': '7114213902', 'rent_cheques': 2}),
    ]),
    'GB': ('+447700555001', '+447700555002', 'London', '', 'GBP', 'sqft', [
        ('[Staging] 2-bed flat, London', 'sale', 550_000, 'total', {'tenure': 'leasehold', 'epc_rating': 'C'}),
        ('[Staging] 1-bed flat to rent, London', 'rent_long', 2_100, 'per_month', {}),
    ]),
    'US': ('+12025550101', '+12025550102', 'New York', '', 'USD', 'sqft', [
        ('[Staging] 2-bed condo, New York', 'sale', 950_000, 'total', {'hoa_fee_monthly': 850}),
        ('[Staging] Studio for rent, New York', 'rent_long', 3_200, 'per_month', {}),
    ]),
    'CA': ('+14165550101', '+14165550102', 'Toronto', '', 'CAD', 'sqft', [
        ('[Staging] 2-bed condo, Toronto', 'sale', 780_000, 'total', {'tenure': 'condominium', 'condo_fee_monthly': 620}),
        ('[Staging] 1-bed condo for rent, Toronto', 'rent_long', 2_500, 'per_month', {}),
    ]),
}
LICENCES = {'AE': ('12345', '45123')}       # (agency ORN, agent BRN) — format-valid test numbers


class Command(BaseCommand):
    help = 'Seed staging data for launch markets (T-5016). Not for production.'

    def add_arguments(self, parser):
        parser.add_argument('--market', action='append', required=True, help='PK, AE, GB, US, CA or all')

    def handle(self, *args, market, **options):
        if getattr(settings, 'ENVIRONMENT', '').lower() == 'production':
            raise CommandError('seed_staging is refused in production.')
        codes = MARKETS if 'all' in [m.lower() for m in market] else [m.upper() for m in market]
        if bad := [c for c in codes if c not in DATA]:
            raise CommandError(f'Unknown market: {", ".join(bad)}')
        for code in codes:
            with transaction.atomic():
                n = self.seed(code)
            self.stdout.write(f'{code}: {n} listings published.')

    def seed(self, code: str) -> int:
        from apps.agents.models import Agent
        from apps.locations.models import Location
        from apps.organizations.membership import set_owner
        from apps.organizations.models import Organization, OrganizationMembership
        from apps.properties import lifecycle as lc
        from apps.properties.models import Property
        from apps.users.models import User

        owner_phone, agent_phone, city, locality, currency, unit, listings = DATA[code]
        orn, brn = LICENCES.get(code, ('', ''))
        owner, _ = User.objects.get_or_create(phone=owner_phone, defaults={'role': 'developer',
                                                                          'name': f'{code} Staging Owner'})
        org, _ = Organization.objects.get_or_create(slug=f'staging-{code.lower()}', defaults={
            'name': f'{code} Staging Agency', 'country': code, 'operational_mode': 'production'})
        if orn and org.license_number != orn:
            org.license_number = orn
            org.save(update_fields=['license_number', 'updated_at'])
        set_owner(org, owner)
        agent_user, _ = User.objects.get_or_create(phone=agent_phone, defaults={'role': 'agent',
                                                                               'name': f'{code} Staging Agent'})
        agent, _ = Agent.objects.get_or_create(user=agent_user, defaults={
            'organization': org, 'name': f'{code} Staging Agent', 'phone': agent_phone,
            'employment_type': 'internal', 'license_number': brn})
        OrganizationMembership.objects.get_or_create(user=agent_user, organization=org, defaults={
            'role': OrganizationMembership.Role.AGENT, 'is_active': True})
        place = (Location.objects.filter(market_id=code, level='locality', name=locality, parent__name=city).first()
                 if locality else None) or Location.objects.filter(market_id=code, level='city', name=city).first()
        published = 0
        for title, purpose, price, price_type, attrs in listings:
            p = Property.objects.filter(organization=org, title=title).first()
            if p is None:
                p = Property.objects.create(
                    title=title, organization=org, listing_owner_type='organization', status='draft',
                    country=code, city=city, location=locality or city, location_ref=place, price=price,
                    price_type=price_type, currency=currency, purpose=purpose, category='residential',
                    size_value=10 if unit == 'marla' else 850, size_unit=unit, bedrooms=2, bathrooms=2,
                    assigned_agent=agent, attributes=attrs, description='Staging listing for end-to-end checks.')
            Property.objects.filter(pk=p.pk).update(is_sandbox=False)
            p.refresh_from_db()
            if p.status != Property.Status.PUBLISHED:
                lc.transition(p, Property.Status.PUBLISHED, actor=owner, system=True)
            published += 1
        return published
