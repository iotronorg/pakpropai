"""
T-6020: seed a throwaway database with realistic listings for the load test (NFR-PERF-002: search
p95 ≤ 400 ms at 100k listings).

    python manage.py seed_load_data --confirm-database realtron_load --listings 100000

Refuses unless ``--confirm-database`` names the connected database, ``ENVIRONMENT`` is not
``production``, and the database has no listings other than earlier load-test ones. Listings go
through ``Property.save()``, so reference numbers, sizes, public points, price history and status
transitions are what production would store. Deterministic for a given ``--seed``.

The load-test organizations are named ``Load Test Org NNN`` (``--remove`` deletes them with their
listings and users).
"""
import math
import random
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

MARKET = 'PK'                    # the seeded location tree and the city names below are Pakistan's
ORG_PREFIX = 'Load Test Org '
PHONE_PREFIX = '+92399'          # unused mobile range, so no real person gets a message
CLIENT_PREFIX = '+92398'         # load-test consumers (same unused range)

CITY_WEIGHTS = {'Lahore': 30, 'Karachi': 25, 'Islamabad': 15, 'Rawalpindi': 8, 'Faisalabad': 6,
                'Multan': 5, 'Peshawar': 5, 'Quetta': 3, 'Gujranwala': 3}
# Approximate city centres (the seeded location tree has no coordinates); listings scatter ±0.05°.
CITY_CENTRES = {'Lahore': (31.52, 74.35), 'Karachi': (24.86, 67.01), 'Islamabad': (33.69, 73.05),
                'Rawalpindi': (33.60, 73.04), 'Faisalabad': (31.42, 73.08), 'Multan': (30.16, 71.52),
                'Peshawar': (34.01, 71.58), 'Quetta': (30.18, 66.98), 'Gujranwala': (32.19, 74.19)}
CATEGORY_WEIGHTS = {'residential': 70, 'land': 15, 'commercial': 10, 'industrial': 3, 'hospitality': 2}
RESIDENTIAL_SUBTYPES = {'house': 45, 'apartment': 25, 'upper_portion': 8, 'lower_portion': 8, 'villa': 4,
                        'townhouse': 3, 'penthouse': 2, 'farmhouse': 2, 'studio': 2, 'room': 1}
STATUS_WEIGHTS = {'published': 85, 'draft': 5, 'sold': 4, 'archived': 3, 'expired': 3}


def _pick(rng, weights: dict):
    return rng.choices(list(weights), weights=list(weights.values()))[0]


def _log_uniform(rng, lo, hi):
    return int(math.exp(rng.uniform(math.log(lo), math.log(hi))))


class Command(BaseCommand):
    help = 'Seed a throwaway database with N realistic listings for the load test (T-6020).'

    def add_arguments(self, parser):
        parser.add_argument('--confirm-database', required=True,
                            help='Must equal the connected database name.')
        parser.add_argument('--listings', type=int, default=100_000)
        parser.add_argument('--orgs', type=int, default=50)
        parser.add_argument('--agents-per-org', type=int, default=5)
        parser.add_argument('--leads-per-org', type=int, default=400,
                            help='CRM load: leads per org, assigned to its agents; half get an enquiry.')
        parser.add_argument('--skip-listings', action='store_true', help='Only add the CRM data.')
        parser.add_argument('--batch', type=int, default=1000)
        parser.add_argument('--seed', type=int, default=6020)
        parser.add_argument('--remove', action='store_true', help='Delete the load-test data instead.')

    def handle(self, *args, **o):
        self._guard(o['confirm_database'])
        if o['remove']:
            return self._remove()
        if not 1 <= o['listings'] <= 1_000_000 or not 1 <= o['orgs'] <= 1000:
            raise CommandError('--listings 1..1000000, --orgs 1..1000.')
        from apps.markets.services import currency_for_country
        self.currency = currency_for_country(MARKET)
        rng = random.Random(o['seed'])
        places = self._places()
        agents = self._organizations(o['orgs'], o['agents_per_org'])
        amenities = self._amenity_ids()
        done = 0
        started = timezone.now()
        target = 0 if o['skip_listings'] else o['listings']
        while done < target:
            n = min(o['batch'], target - done)
            with transaction.atomic():
                made = [self._listing(rng, places, agents) for _ in range(n)]
                self._finish(rng, made, amenities, started)
            done += n
            self.stdout.write(f'{done}/{target} listings')
        leads = self._crm(rng, agents, o['leads_per_org']) if o['leads_per_org'] else 0
        with connection.cursor() as cur:
            for table in ('properties', 'property_amenities', 'leads', 'enquiries'):
                cur.execute(f'ANALYZE {table}')   # nosec B608 - fixed table names
        self.stdout.write(f'{leads} leads.')
        self.stdout.write(self.style.SUCCESS(f'Seeded {done} listings for {len(agents)} agents.'))

    # ── guards ────────────────────────────────────────────────────────────────

    def _guard(self, name):
        from apps.properties.models import Property
        if (getattr(settings, 'ENVIRONMENT', '') or '').lower() == 'production':
            raise CommandError('Refusing to seed load-test data with ENVIRONMENT=production.')
        if name != connection.settings_dict.get('NAME'):
            raise CommandError('--confirm-database does not name the connected database.')
        foreign = Property.objects.exclude(organization__name__startswith=ORG_PREFIX).exists()
        if foreign:
            raise CommandError('The database has listings that are not load-test data; use an empty database.')

    def _remove(self):
        from apps.agents.models import Agent
        from apps.organizations.models import Organization
        from apps.properties.models import Property
        from apps.users.models import User
        orgs = Organization.objects.filter(name__startswith=ORG_PREFIX)
        n = Property.objects.filter(organization__in=orgs).count()
        with transaction.atomic():
            Property.objects.filter(organization__in=orgs).delete()
            User.objects.filter(phone__startswith=CLIENT_PREFIX).delete()   # their leads and enquiries go too
            users = list(User.objects.filter(phone__startswith=PHONE_PREFIX).values_list('pk', flat=True))
            Agent.objects.filter(user_id__in=users).delete()     # before the orgs: internal agents need one
            orgs.delete()
            User.objects.filter(pk__in=users).delete()
        self.stdout.write(f'Removed {n} listings.')

    # ── reference data ────────────────────────────────────────────────────────

    def _places(self):
        """City → [(location, lat, lng)] from the seeded location tree (localities when there are any)."""
        from apps.locations.models import Location
        out = {}
        for city in Location.objects.filter(market_id=MARKET, level='city', name__in=list(CITY_WEIGHTS)):
            kids = list(Location.objects.filter(path__startswith=city.path + '/').exclude(pk=city.pk))
            c_lat, c_lng = city.latitude or CITY_CENTRES[city.name][0], city.longitude or CITY_CENTRES[city.name][1]
            out[city.name] = [(loc, loc.latitude or c_lat, loc.longitude or c_lng) for loc in (kids or [city])]
        missing = set(CITY_WEIGHTS) - set(out)
        if missing:
            raise CommandError(f'Location tree lacks {sorted(missing)}; run the migrations first.')
        return out

    def _amenity_ids(self):
        from apps.properties.models import Amenity
        return list(Amenity.objects.values_list('pk', flat=True)[:40])

    def _organizations(self, n_orgs, per_org):
        from apps.agents.models import Agent
        from apps.organizations.models import Organization, OrganizationMembership
        from apps.users.models import User
        agents = []
        for i in range(n_orgs):
            org, _ = Organization.objects.get_or_create(
                name=f'{ORG_PREFIX}{i:03d}', defaults={'operational_mode': 'production', 'country': MARKET})
            for j in range(per_org):
                phone = f'{PHONE_PREFIX}{i:03d}{j:04d}'
                user, _ = User.objects.get_or_create(phone=phone, defaults={'role': 'agent'})
                agent, _ = Agent.objects.get_or_create(
                    user=user, defaults={'organization': org, 'name': f'Agent {i:03d}-{j}', 'phone': phone,
                                         'employment_type': 'internal'})
                OrganizationMembership.objects.get_or_create(
                    user=user, organization=org, defaults={'role': 'agent', 'is_active': True})
                agents.append(agent)
        return agents

    # ── CRM: leads and enquiries ──────────────────────────────────────────────

    def _crm(self, rng, agents, per_org):
        """Leads per org on its agents, half with an enquiry on one of the org's listings.

        ``bulk_create`` on purpose: no routing, scoring or notification signals (nothing is sent).
        """
        from apps.enquiries.models import Enquiry
        from apps.leads.models import Lead
        from apps.properties.models import Property
        from apps.users.models import User
        by_org: dict = {}
        for a in agents:
            by_org.setdefault(a.organization_id, []).append(a)
        n_clients = max(1, len(by_org) * per_org // 10)
        existing = set(User.objects.filter(phone__startswith=CLIENT_PREFIX).values_list('phone', flat=True))
        User.objects.bulk_create([User(phone=f'{CLIENT_PREFIX}{i:07d}', role='client')
                                  for i in range(n_clients) if f'{CLIENT_PREFIX}{i:07d}' not in existing],
                                 batch_size=1000)
        clients = list(User.objects.filter(phone__startswith=CLIENT_PREFIX).values_list('pk', flat=True))
        made = 0
        now = timezone.now()
        for org_id, org_agents in by_org.items():
            listings = list(Property.objects.filter(organization_id=org_id, status='published')
                            .values_list('pk', 'title')[:500])
            leads = [Lead(user_id=rng.choice(clients), organization_id=org_id, assigned_agent=rng.choice(org_agents),
                          routing_state='agent_assigned', source=rng.choice(['web', 'whatsapp', 'whatsapp', 'manual']),
                          intent=rng.choice(['buy', 'buy', 'rent', 'invest', 'sell']),
                          status=rng.choice(['new', 'warm', 'qualified', 'cold']),
                          city_interest=rng.choice(list(CITY_WEIGHTS)), budget_currency=self.currency,
                          score=rng.randint(10, 95), is_sandbox=False)   # orgs are live; save() would derive it
                     for _ in range(per_org)]
            Lead.objects.bulk_create(leads, batch_size=1000)
            if listings:
                Enquiry.objects.bulk_create(
                    [Enquiry(user_id=lead.user_id, kind='organization', organization_id=org_id,
                             responder=rng.choice(org_agents).user, listing_id=lst[0], subject=lst[1][:200],
                             lead=lead, consent_version='1', consent_via='api', consented_at=now,
                             last_message_at=now)
                     for lead in leads if rng.random() < 0.5 for lst in [rng.choice(listings)]],
                    batch_size=1000, ignore_conflicts=True)   # one open enquiry per (user, listing)
            made += len(leads)
        return made

    # ── one listing ───────────────────────────────────────────────────────────

    def _listing(self, rng, places, agents):
        from apps.properties.models import Property
        from apps.properties.taxonomy import SUBTYPES
        city = _pick(rng, CITY_WEIGHTS)
        loc, lat, lng = rng.choice(places[city])
        category = _pick(rng, CATEGORY_WEIGHTS)
        subtype = _pick(rng, RESIDENTIAL_SUBTYPES) if category == 'residential' else rng.choice(SUBTYPES[category])
        purpose = 'sale' if category == 'land' or rng.random() < 0.7 else 'rent_long'
        agent = rng.choice(agents)
        p = Property(
            listing_owner_type='organization', organization_id=agent.organization_id, assigned_agent=agent,
            title=f'{subtype.replace("_", " ").title()} in {loc.name}, {city}',
            description=f'{subtype.replace("_", " ")} for {"sale" if purpose == "sale" else "rent"} in {loc.name}.',
            city=city, location=loc.name, location_ref=loc, country=MARKET, market_id=MARKET, currency=self.currency,
            category=category, subtype=subtype, purpose=purpose,
            status=_pick(rng, STATUS_WEIGHTS),
        )
        if category in ('residential', 'hospitality'):
            p.bedrooms = rng.choices([1, 2, 3, 4, 5, 6, 7], weights=[8, 18, 28, 22, 14, 6, 4])[0]
            p.bathrooms = max(1, p.bedrooms - rng.choice([0, 0, 1]))
            p.furnished_status = rng.choice(['furnished', 'unfurnished', 'semi_furnished', None])
        if category == 'residential' and subtype in ('apartment', 'penthouse', 'studio', 'room'):
            p.size_value, p.size_unit = rng.randint(350, 3500), 'sqft'
        elif category == 'land' and subtype == 'agricultural_land':
            p.size_value, p.size_unit = rng.randint(1, 40), 'acre'
        else:
            p.size_value, p.size_unit = rng.choice([3, 5, 7, 8, 10, 12, 20, 40]), 'marla'
        if purpose == 'sale':
            p.price, p.price_type = _log_uniform(rng, 2_500_000, 400_000_000), 'total'
        else:
            p.price, p.price_type = _log_uniform(rng, 15_000, 1_500_000), 'per_month'
        if lat is not None and lng is not None:
            p.latitude = round(float(lat) + rng.uniform(-0.05, 0.05), 6)
            p.longitude = round(float(lng) + rng.uniform(-0.05, 0.05), 6)
        p.save()
        return p

    def _finish(self, rng, made, amenities, now):
        """Spread listing ages over a year and attach amenities, in bulk."""
        from apps.properties.models import ListingAmenity
        ages = [(str(p.pk), now - timedelta(days=rng.uniform(0, 365))) for p in made]
        with connection.cursor() as cur:
            rows = ', '.join(['(%s::uuid, %s::timestamptz)'] * len(ages))
            cur.execute(f'UPDATE properties SET created_at = v.t, updated_at = v.t '   # nosec B608 - placeholders only
                        f'FROM (VALUES {rows}) AS v(id, t) WHERE properties.id = v.id',
                        [x for pair in ages for x in pair])
        if amenities:
            ListingAmenity.objects.bulk_create(
                [ListingAmenity(property_id=p.pk, amenity_id=a)
                 for p in made for a in rng.sample(amenities, rng.randint(0, min(6, len(amenities))))],
                ignore_conflicts=True)
