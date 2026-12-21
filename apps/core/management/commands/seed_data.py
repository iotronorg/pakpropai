"""
Management command: python manage.py seed_data

Creates a minimal, reproducible local dev dataset:
  - platform staff: one account per platform role (super, ops, AI, compliance, billing, support)
  - one organization (Bahria Developments) with a member for each organization role
  - 2 client users (for WhatsApp flow testing)
  - 5 properties and 10 leads, in that organization

Every account gets the password in ``SEED_PASSWORD`` (listed in docs/DEMO_ACCOUNTS.md), so the
command refuses to run unless DEBUG is on.

Safe to run multiple times: existing accounts are completed (missing password, email, membership),
and a password somebody changed is kept. OTP login works too: codes are logged at WARNING level.
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone


SEED_PASSWORD = 'Seed-Login-2026'      # local development only; public in the repository
ORG_SLUG = 'demo-bahria-developments'

PHONES = {
    'admin':     '+923000000001',
    'agent':     '+923000000002',
    'developer': '+923000000003',
    'client':    '+923000000004',
    'client2':   '+923000000005',
}

# (phone, platform role, name, email); the super admin is PHONES['admin'].
PLATFORM_STAFF = [
    ('+923000000011', 'ops_admin',        'Operations Admin', 'ops@pakprop.local'),
    ('+923000000012', 'ai_admin',         'AI Admin',         'ai@pakprop.local'),
    ('+923000000013', 'compliance_admin', 'Compliance Admin', 'compliance@pakprop.local'),
    ('+923000000014', 'billing_admin',    'Billing Admin',    'billing@pakprop.local'),
    ('+923000000015', 'support_admin',    'Support Admin',    'support@pakprop.local'),
]

# (phone, organization role, account type, name, email); the owner is PHONES['developer'] and the agent
# PHONES['agent']. Only a 'developer' account can be handed the ownership, so the org admin is one.
ORG_STAFF = [
    ('+923000000021', 'org_admin',     'developer', 'Usman Tariq',  'orgadmin@bahriadev.local'),
    ('+923000000022', 'team_manager',  'client',    'Hina Raza',    'teammanager@bahriadev.local'),
    ('+923000000023', 'sales_manager', 'client',    'Bilal Sheikh', 'salesmanager@bahriadev.local'),
    ('+923000000024', 'crm_operator',  'client',    'Nadia Iqbal',  'crm@bahriadev.local'),
    ('+923000000025', 'viewer',        'client',    'Omar Farooq',  'viewer@bahriadev.local'),
]


class Command(BaseCommand):
    help = 'Seed local dev database with test users, an organization, properties, and leads.'

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('seed_data creates accounts with a published password: it only runs with DEBUG on.')

        from apps.users.models import User
        from apps.agents.models import Agent
        from apps.organizations.membership import ensure_membership, set_owner
        from apps.organizations.models import Organization
        from apps.properties.models import Property
        from apps.leads.models import Lead

        self.stdout.write(self.style.MIGRATE_HEADING('\n── Seeding RealTron AI local dev data ──\n'))

        # ── Platform staff ─────────────────────────────────────────────────────
        # Same access as `createsuperuser`: the platform console and the Django admin panel.
        admin = self._make_user(User, PHONES['admin'], 'admin', 'RealTron Admin', 'admin@pakprop.local',
                                is_staff=True, is_superuser=True, platform_role='super_admin')
        # Also upgrades an admin seeded by an older run.
        if (admin.platform_role, admin.is_staff, admin.is_superuser) != ('super_admin', True, True):
            admin.platform_role, admin.is_staff, admin.is_superuser = 'super_admin', True, True
            admin.save(update_fields=['platform_role', 'is_staff', 'is_superuser'])
            self.stdout.write(f"  {self.style.SUCCESS('set')}     platform_role=super_admin on {PHONES['admin']}")
        for phone, platform_role, name, email in PLATFORM_STAFF:
            self._make_user(User, phone, 'admin', name, email, platform_role=platform_role)

        # ── Organization and client users ──────────────────────────────────────
        agent_user = self._make_user(User, PHONES['agent'], 'agent', 'Ahmed Khan', 'ahmed@pakprop.local')
        dev_user   = self._make_user(User, PHONES['developer'], 'developer', 'Bahria Developments',
                                     'info@bahriadev.local')
        client     = self._make_user(User, PHONES['client'], 'client', 'Ali Hassan', 'ali@pakprop.local')
        client2    = self._make_user(User, PHONES['client2'], 'client', 'Sara Malik', 'sara@pakprop.local')

        org, created = Organization.objects.get_or_create(slug=ORG_SLUG, defaults={
            'name': 'Bahria Developments', 'org_type': Organization.OrgType.DEVELOPER,
            'country': 'PK', 'city': 'Lahore', 'email': 'info@bahriadev.local', 'phone': PHONES['developer'],
            'is_verified': True, 'operational_mode': Organization.OperationalMode.PRODUCTION,
        })
        self._log('Organization', org.name, created)
        if created:                                  # later runs keep an ownership that was transferred
            set_owner(org, dev_user)
        for phone, org_role, account_type, name, email in ORG_STAFF:
            member = self._make_user(User, phone, account_type, name, email)
            ensure_membership(member.pk, org.pk, role=org_role)

        # ── Agent profile ──────────────────────────────────────────────────────
        agent_profile, created = Agent.objects.get_or_create(
            user=agent_user,
            defaults={
                'organization':    org,
                'employment_type': Agent.EmploymentType.INTERNAL,
                'name':            'Ahmed Khan',
                'agent_type':      Agent.AgentType.INDIVIDUAL,
                'phone':           PHONES['agent'],
                'email':           'ahmed@pakprop.local',
                'bio':             'Senior property consultant with 8 years in Lahore real estate.',
                'years_experience': 8,
                'languages':       ['Urdu', 'English', 'Punjabi'],
                'specializations': ['residential_buy', 'plots', 'residential_rent'],
                'cities':          ['Lahore', 'Islamabad'],
                'areas':           ['DHA Phase 5', 'DHA Phase 6', 'Bahria Town', 'Gulberg III', 'F-7'],
                'primary_city':    'Lahore',
                'is_verified':     True,
                'is_active':       True,
                'is_featured':     True,
                'verified_at':     timezone.now(),
                'verified_by':     admin,
                'total_leads':     10,
                'total_listings':  5,
                'closed_deals':    3,
                'rating':          4.5,
            }
        )
        self._log('Agent profile', 'Ahmed Khan', created)
        if agent_profile.organization_id is None:    # seeded by an older run, without an organization
            agent_profile.organization = org
            agent_profile.employment_type = Agent.EmploymentType.INTERNAL
            agent_profile.save(update_fields=['organization', 'employment_type'])   # the signal adds the membership

        # ── Developer org profile ──────────────────────────────────────────────
        dev_org, created = Agent.objects.get_or_create(
            user=dev_user,
            defaults={
                'name':                'Bahria Developments',
                'agent_type':          Agent.AgentType.AGENCY,
                'phone':               PHONES['developer'],
                'email':               'info@bahriadev.local',
                'company_name':        'Bahria Developments Pvt Ltd',
                'designation':         'Head Office',
                'bio':                 'Leading real estate developer operating in major cities of Pakistan.',
                'years_experience':    15,
                'languages':           ['Urdu', 'English'],
                'specializations':     ['new_projects', 'plots', 'residential_buy'],
                'cities':              ['Lahore', 'Islamabad', 'Rawalpindi', 'Karachi'],
                'areas':               ['Bahria Town Lahore', 'Bahria Phase 8', 'Bahria Enclave'],
                'primary_city':        'Lahore',
                'registration_number': 'SECP-2009-12345',
                'ntn_number':          '1234567-8',
                'website':             'https://bahriadevelopments.local',
                'is_verified':         True,
                'is_active':           True,
                'is_featured':         True,
                'verified_at':         timezone.now(),
                'verified_by':         admin,
            }
        )
        self._log('Developer org profile', 'Bahria Developments', created)

        # ── Properties ─────────────────────────────────────────────────────────
        properties_data = [
            {
                'title':               '5 Marla House — DHA Phase 5, Lahore',
                'description':         '3-bedroom, 2-bathroom house in prime DHA Phase 5 location. Near commercial area.',
                'city':                'Lahore',
                'location':            'DHA Phase 5, Block L',
                'size_value':          5,
                'price':           25_000_000,
                'category':            Property.Category.RESIDENTIAL,
                'furnished_status':    Property.FurnishedStatus.UNFURNISHED,
                'construction_status': Property.ConstructionStatus.READY,
                'legal_status':        Property.LegalStatus.VERIFIED,
                'ai_score':            82,
                'risk_level':          Property.RiskLevel.LOW,
                'assigned_agent':      agent_profile,
            },
            {
                'title':               '10 Marla Plot — Bahria Town Lahore',
                'description':         'Residential plot in Bahria Town, sector C. All utilities available.',
                'city':                'Lahore',
                'location':            'Bahria Town, Sector C',
                'size_value':          10,
                'price':           18_000_000,
                'category':            Property.Category.LAND,
                'furnished_status':    None,
                'construction_status': None,
                'legal_status':        Property.LegalStatus.VERIFIED,
                'ai_score':            75,
                'risk_level':          Property.RiskLevel.LOW,
                'assigned_agent':      agent_profile,
            },
            {
                'title':               '2 Marla Commercial Shop — Gulberg III, Lahore',
                'description':         'Ground floor commercial shop on MM Alam Road with high foot traffic.',
                'city':                'Lahore',
                'location':            'Gulberg III, MM Alam Road',
                'size_value':          2,
                'price':           35_000_000,
                'category':            Property.Category.COMMERCIAL,
                'furnished_status':    None,
                'construction_status': Property.ConstructionStatus.READY,
                'legal_status':        Property.LegalStatus.UNVERIFIED,
                'ai_score':            65,
                'risk_level':          Property.RiskLevel.MEDIUM,
                'assigned_agent':      agent_profile,
            },
            {
                'title':               '1 Kanal House — F-7/2, Islamabad',
                'description':         'Fully furnished luxury house in F-7. 5 bedrooms, servant quarters, garden.',
                'city':                'Islamabad',
                'location':            'F-7/2',
                'size_value':          20,
                'price':           80_000_000,
                'category':            Property.Category.RESIDENTIAL,
                'furnished_status':    Property.FurnishedStatus.FURNISHED,
                'construction_status': Property.ConstructionStatus.READY,
                'legal_status':        Property.LegalStatus.VERIFIED,
                'ai_score':            91,
                'risk_level':          Property.RiskLevel.LOW,
                'assigned_agent':      agent_profile,
            },
            {
                'title':               '5 Marla House — Bahria Phase 8, Rawalpindi (UC)',
                'description':         'Under construction 3-bed house. Possession in 12 months. Installments available.',
                'city':                'Rawalpindi',
                'location':            'Bahria Phase 8, Block C',
                'size_value':          5,
                'price':           12_000_000,
                'category':            Property.Category.RESIDENTIAL,
                'furnished_status':    Property.FurnishedStatus.UNFURNISHED,
                'construction_status': Property.ConstructionStatus.UNDER_CONSTRUCTION,
                'legal_status':        Property.LegalStatus.PENDING,
                'ai_score':            58,
                'risk_level':          Property.RiskLevel.MEDIUM,
                'assigned_agent':      dev_org,
            },
        ]

        created_properties = []
        for data in properties_data:
            data.update(listing_owner_type=Property.ListingOwnerType.ORGANIZATION, organization=org)
            # Older runs made these private listings of the two seed users: move them to the organization.
            Property.objects.filter(
                title=data['title'], organization__isnull=True, owner__in=[agent_user, dev_user],
                listing_owner_type=Property.ListingOwnerType.CLIENT,
            ).update(listing_owner_type=Property.ListingOwnerType.ORGANIZATION, organization=org, owner=None)
            prop, created = Property.objects.get_or_create(
                title=data['title'],
                defaults=data,
            )
            self._log('Property', prop.title[:50], created)
            created_properties.append(prop)

        # ── Leads ──────────────────────────────────────────────────────────────
        leads_data = [
            # client leads
            {'user': client,  'intent': Lead.Intent.BUY,    'status': Lead.Status.WARM,      'score': 78, 'city_interest': 'Lahore',     'budget_min': 15_000_000, 'budget_max': 30_000_000, 'notes': 'Interested in DHA Phase 5. Wants 5 marla house.'},
            {'user': client,  'intent': Lead.Intent.INVEST,  'status': Lead.Status.QUALIFIED, 'score': 85, 'city_interest': 'Lahore',     'budget_min': 10_000_000, 'budget_max': 20_000_000, 'notes': 'Looking for plot investment in Bahria Town.'},
            {'user': client2, 'intent': Lead.Intent.RENT,    'status': Lead.Status.NEW,       'score': 42, 'city_interest': 'Islamabad',  'budget_min': 80_000,     'budget_max': 150_000,    'notes': 'Needs 3-bed furnished house in F-7 or F-8.'},
            {'user': client2, 'intent': Lead.Intent.BUY,     'status': Lead.Status.COLD,      'score': 21, 'city_interest': 'Rawalpindi', 'budget_min': 8_000_000,  'budget_max': 15_000_000, 'notes': 'Inquired about Bahria Phase 8. Went cold.'},
            # extra leads without assigned agent (unassigned pool)
            {'user': admin,   'intent': Lead.Intent.SELL,    'status': Lead.Status.NEW,       'score': 55, 'city_interest': 'Lahore',     'budget_min': None,        'budget_max': None,        'notes': 'Wants to sell 10 marla property in Johar Town.'},
            {'user': admin,   'intent': Lead.Intent.LOAN,    'status': Lead.Status.WARM,      'score': 60, 'city_interest': 'Karachi',    'budget_min': 5_000_000,  'budget_max': 10_000_000, 'notes': 'Asking about Apna Ghar scheme eligibility.'},
            {'user': admin,   'intent': Lead.Intent.TAX,     'status': Lead.Status.QUALIFIED, 'score': 70, 'city_interest': 'Islamabad',  'budget_min': None,        'budget_max': None,        'notes': 'Overseas Pakistani, asking about 7E tax.'},
            {'user': admin,   'intent': Lead.Intent.BUY,     'status': Lead.Status.NEW,       'score': 35, 'city_interest': 'Lahore',     'budget_min': 20_000_000, 'budget_max': 50_000_000, 'notes': 'High budget buyer, looking for 1 kanal in DHA.'},
            {'user': client,  'intent': Lead.Intent.INVEST,  'status': Lead.Status.NEW,       'score': 48, 'city_interest': 'Karachi',    'budget_min': 5_000_000,  'budget_max': 12_000_000, 'notes': 'Interested in commercial investment in Karachi.'},
            {'user': client2, 'intent': Lead.Intent.BUY,     'status': Lead.Status.WARM,      'score': 65, 'city_interest': 'Lahore',     'budget_min': 10_000_000, 'budget_max': 18_000_000, 'notes': 'Wants a plot, Bahria or DHA. Flexible on location.'},
        ]

        for i, data in enumerate(leads_data):
            assigned = agent_profile if i < 4 else None
            key = {'user': data['user'], 'intent': data['intent'], 'city_interest': data['city_interest']}
            # Older runs made these leads without an organization.
            Lead.objects.filter(**key, notes=data['notes'], organization__isnull=True).update(organization=org)
            Lead.objects.get_or_create(
                **key,
                defaults={
                    'organization':   org,
                    'assigned_agent': assigned,
                    'status':         data['status'],
                    'score':          data['score'],
                    'budget_min':     data['budget_min'],
                    'budget_max':     data['budget_max'],
                    'notes':          data['notes'],
                },
            )

        lead_count = Lead.objects.count()
        self.stdout.write(f"  Leads: {lead_count} total in database")

        # ── Summary ────────────────────────────────────────────────────────────
        self.stdout.write(self.style.SUCCESS('\n── Seed complete ──'))
        self.stdout.write(f'\nPassword for every account: {SEED_PASSWORD} (kept if it was changed)')
        self.stdout.write('Full list: docs/DEMO_ACCOUNTS.md\n\nPlatform (/admin):')
        self.stdout.write(f"  super_admin       {PHONES['admin']}")
        for phone, platform_role, *_ in PLATFORM_STAFF:
            self.stdout.write(f'  {platform_role:<17} {phone}')
        self.stdout.write(f'\nOrganization {org.name} (/w/{org.pk}):')
        self.stdout.write(f"  owner             {PHONES['developer']}")
        self.stdout.write(f"  agent             {PHONES['agent']}")
        for phone, org_role, *_ in ORG_STAFF:
            self.stdout.write(f'  {org_role:<17} {phone}')
        self.stdout.write(f"\nClients (/client):  {PHONES['client']}, {PHONES['client2']}")
        self.stdout.write('\nOTP codes are printed in the Django server log (search for "OTP for").\n')

    def _make_user(self, User, phone, role, name, email, **extra):
        user, created = User.objects.get_or_create(
            phone=phone,
            defaults={'name': name, 'role': role, 'email': email, 'is_active': True,
                      'is_phone_verified': True, **extra},
        )
        # Complete an account seeded by an older run; never replace a password or email somebody set.
        changed = []
        if not user.password or not user.has_usable_password():     # '' counts as usable in Django
            user.set_password(SEED_PASSWORD)
            changed.append('password')
        if not user.email:
            user.email = email
            changed.append('email')
        if not user.is_phone_verified:
            user.is_phone_verified = True
            changed.append('is_phone_verified')
        if user.role == 'user':                      # not a role: older runs wrote it for clients
            user.role = role
            changed.append('role')
        if changed:
            user.save(update_fields=changed)
        self._log('User', f"{name} ({extra.get('platform_role') or role}) {phone}", created)
        return user

    def _log(self, kind, label, created):
        if created:
            self.stdout.write(f"  {self.style.SUCCESS('created')} {kind}: {label}")
        else:
            self.stdout.write(f"  {self.style.WARNING('exists')}  {kind}: {label}")
