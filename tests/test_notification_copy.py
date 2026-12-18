"""Notification texts in the recipient's language (UX-AUD-020, 029, 037)."""
import json
import string
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase, TestCase, override_settings

from apps.moderation import services as M
from apps.moderation.models import ModerationItem
from apps.notifications import copy
from apps.notifications.models import Notification
from apps.organizations.models import OrganizationMembership as Membership
from apps.organizations.membership import create_invite
from apps.core.models import OutboxMessage
from apps.properties import lifecycle as lc
from tests.factories import make_client, make_developer, make_lead, make_property


def fields(value):
    parts = value if isinstance(value, tuple) else (value,)
    return {f for p in parts for _, f, _, _ in string.Formatter().parse(p) if f}


class CatalogueTest(SimpleTestCase):
    def test_every_text_in_every_language_with_the_same_fields(self):
        for key, entry in copy.TEXTS.items():
            self.assertEqual(set(entry), set(copy.LANGUAGES), key)
            for lang in copy.LANGUAGES:
                self.assertEqual(fields(entry[lang]), fields(entry['en']), (key, lang))

    def test_every_choice_has_a_label(self):
        for lang in ('ar', 'ur'):
            self.assertEqual(set(copy.REASONS[lang]), set(ModerationItem.ReasonCode.values))
            self.assertEqual(set(copy.ROLES[lang]), set(Membership.Role.values))


class SentTextTest(TestCase):
    def setUp(self):
        self.person = make_client()

    def speaks(self, locale):
        self.person.locale = locale
        self.person.save(update_fields=['locale'])

    def test_language(self):
        for locale, want in (('', 'en'), ('ar', 'ar'), ('ur-PK', 'ur'), ('fr', 'en')):
            self.person.locale = locale
            self.assertEqual(copy.language(self.person), want)

    def test_date_in_words(self):
        at = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(copy.when(self.person, at, ZoneInfo('Asia/Karachi')), 'Sun 20 Dec 2026, 15:00 (Asia/Karachi)')
        self.person.locale = 'ar'
        self.assertNotIn('Dec', copy.when(self.person, at, ZoneInfo('Asia/Karachi')))

    def test_viewing_change(self):
        from datetime import timedelta
        from django.utils import timezone as tz
        from apps.leads.models import Appointment
        from apps.leads.views import AppointmentViewSet
        prop = make_property(title='Corner house')
        appt = Appointment.objects.create(lead=make_lead(self.person), property=prop,
                                          scheduled_at=tz.now() + timedelta(days=2))
        for locale, word in (('', 'Viewing confirmed'), ('ar', copy.TEXTS['viewing.confirmed']['ar'][0])):
            self.speaks(locale)
            appt.lead.user.refresh_from_db()
            AppointmentViewSet._notify_appointment(appt, 'confirmed')
            n = Notification.objects.filter(user=self.person, event='viewing.changed').latest('created_at')
            self.assertEqual(n.title, word)
            self.assertIn('Corner house', n.message)

    def test_listing_decision_names_the_listing(self):
        mod = make_client()
        mod.role, mod.platform_role = 'admin', 'ops_admin'
        mod.save()
        self.speaks('ur')
        p = make_property(owner=self.person, status='draft', title='Corner house')
        lc.transition(p, 'pending_review', actor=self.person)
        p.refresh_from_db()
        M.decide(ModerationItem.objects.get(listing=p).pk, mod, 'reject', seen=M.digest(p), reason_code='price',
                 note='Check it')
        n = Notification.objects.get(user=self.person, event='listing.moderated')
        for part in ('Corner house', p.ref_no, copy.REASONS['ur']['price'], 'Check it'):
            self.assertIn(part, n.message)

    @override_settings(FRONTEND_URL='https://app.example/')
    def test_invite_has_a_link(self):
        dev, org = make_developer()
        self.speaks('ar')
        create_invite(dev, org, self.person, 'viewer')
        text = json.loads(OutboxMessage.objects.filter(kind='whatsapp.text').latest('created_at').payload)['text']
        self.assertIn('https://app.example/account/invites', text)
        self.assertIn(copy.ROLES['ar']['viewer'], text)
