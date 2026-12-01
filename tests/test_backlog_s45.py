"""Session 45 small fixes: KI-020 (AI interaction rows), KI-059 (WhatsApp OCR through the router)."""
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.ai.models import AIInteraction
from tests.factories import make_client
from tests.test_llm import Fake
from tests.test_runtime import LOCMEM


class InteractionRowsTest(TestCase):
    def test_one_chat_row_per_turn(self):                              # KI-020
        from apps.ai.service import AIServiceManager
        from apps.ai.schemas import IntentResult
        intent = IntentResult(intent='general_query', confidence=0.9)
        AIServiceManager._log_interaction(None, intent, 'hi', 'hello', 5, direct=False)
        self.assertFalse(AIInteraction.objects.exists())               # the model call wrote its own row
        AIServiceManager._log_interaction(None, intent, 'hi', 'hello', 5, direct=True)
        self.assertEqual(list(AIInteraction.objects.values_list('interaction_type', flat=True)), ['chat'])


@override_settings(CACHES=LOCMEM, AI_PROVIDER_ORDER=['gemini', 'openai'])
class WhatsAppOcrRouterTest(TestCase):
    def test_ocr_fails_over_and_records_the_prompt(self):              # KI-059
        cache.clear()
        reply = 'OWNER: Ali Khan | 0.9\nREG_NUMBER: 123 | 0.9\nCONFIDENCE: HIGH\nFLAGS: NONE'
        fakes = {'gemini': Fake('gemini', fail=True), 'openai': Fake('openai', reply=reply)}
        from apps.ai.agent import RealTronAgent
        with patch('apps.ai.llm.make_backend', side_effect=lambda n: fakes[n]):
            out = RealTronAgent().verify_document_image('+923001112223', b'img', 'image/png', caption='fard',
                                                        user=make_client())
        self.assertNotIn("couldn't read", out)
        row = AIInteraction.objects.get(interaction_type='ocr')
        self.assertEqual((row.provider, row.prompt_name), ('openai', 'document.ocr.whatsapp'))


class VerificationStopTest(TestCase):
    def test_stopped_ai_leaves_it_for_manual_review_without_retries(self):   # KI-092
        from apps.ai.llm import AIStopped
        from apps.verification.models import Verification
        from apps.verification.tasks import run_verification_task
        from tests.factories import make_org, make_property
        org = make_org(country='AE')
        v = Verification.objects.create(property=make_property(org=org), requested_by=make_client())
        with patch('apps.ai.scoring.ocr_document', side_effect=AIStopped('stopped')) as ocr:
            run_verification_task.apply(args=[str(v.id), b'img', 'image/png'])
        self.assertEqual(ocr.call_args.kwargs['organization'], org)
        v.refresh_from_db()
        self.assertEqual(v.status, 'pending')
        self.assertIn('stopped', v.notes)


class ComparisonClaimTest(TestCase):                                      # KI-082
    def setUp(self):
        from apps.ai.grounding import Listing
        self.a = Listing(id='a', title='Marina View Apartment', price=1_500_000, currency='AED', size_m2=80)
        self.b = Listing(id='b', title='Downtown Loft Residence', price=2_000_000, currency='AED', size_m2=120)

    def verdict(self, line):
        from apps.ai.grounding import Verdict, _check_comparison
        v = Verdict()
        _check_comparison(line, [self.a, self.b], v)
        return v.violations

    def test_true_and_false_comparisons(self):
        self.assertEqual(self.verdict('Marina View Apartment is cheaper than Downtown Loft Residence.'), [])
        self.assertEqual(self.verdict('Downtown Loft Residence is bigger than Marina View Apartment.'), [])
        self.assertTrue(self.verdict('Downtown Loft Residence is cheaper than Marina View Apartment.'))
        self.assertTrue(self.verdict('Marina View Apartment is larger than Downtown Loft Residence.'))
        self.assertEqual(self.verdict('Both are cheaper than average.'), [])           # nothing to check

    def test_unlabelled_per_period_amount(self):
        from apps.ai.grounding import Listing, Verdict, _check_line
        rent = Listing(id='r', title='Marina Rental Apartment', price=10_000, currency='AED',
                       amounts=[(120_000, 'AED')], basis_amounts=[120_000])
        for line, bad in (('Rent: AED 120,000', True), ('Rent: AED 120,000 per year', False),
                          ('Rent: AED 10,000', False)):
            v = Verdict()
            _check_line(line, [rent], True, v, set(), set(), [], {}, None)
            self.assertEqual(any(x.startswith('price_basis') for x in v.violations), bad, line)


@override_settings(CACHES=LOCMEM, AI_PROVIDER_ORDER=['gemini'])
class ImageContentTest(TestCase):                                         # KI-086
    def setUp(self):
        cache.clear()
        from django.core.files.base import ContentFile
        from apps.properties.models import PropertyImage
        from tests.factories import make_live_property, make_org
        self.p = make_live_property(org=make_org(), status='published')
        with patch('apps.moderation.tasks.review_listing_images.delay'):
            self.img = PropertyImage.objects.create(property=self.p, image=ContentFile(b'\x89PNG...', name='a.png'),
                                                    sha256='a' * 64)

    def run_review(self, reply, fail=False):
        from apps.moderation.images import review_images
        fake = Fake('gemini', reply=reply, fail=fail)
        with patch('apps.ai.llm.make_backend', return_value=fake):
            return review_images([self.img.pk])

    def test_flags_found_send_the_listing_back_to_review(self):
        from apps.moderation.checks import run
        n = self.run_review('{"contact_details": true, "other_portal": false, "not_property": false, '
                            '"unsafe": false, "identifiable_people": false}')
        self.assertEqual(n, 1)
        self.img.refresh_from_db()
        self.assertEqual(self.img.content_flags, ['image_contact_details'])
        self.assertIn('image_contact_details', run(self.p))
        self.p.refresh_from_db()
        self.assertEqual(self.p.status, 'pending_review')
        self.assertEqual(AIInteraction.objects.get().interaction_type, 'image_review')

    def test_clean_image_and_failures(self):
        self.assertEqual(self.run_review('not json', fail=True), 0)
        self.img.refresh_from_db()
        self.assertIsNone(self.img.content_checked_at)                    # retried by the daily sweep
        self.assertEqual(self.run_review('{"contact_details": false}'), 0)
        self.img.refresh_from_db()
        self.assertEqual((self.img.content_flags, bool(self.img.content_checked_at)), ([], True))

    def test_upload_queues_the_check(self):
        from django.core.files.base import ContentFile
        from apps.properties.models import PropertyImage
        with patch('apps.moderation.tasks.review_listing_images.delay') as delay, \
                self.captureOnCommitCallbacks(execute=True):
            img = PropertyImage.objects.create(property=self.p, image=ContentFile(b'x', name='b.png'), sha256='b' * 64)
        delay.assert_called_once_with([str(img.pk)])


class UnreviewedListingsTest(TestCase):
    def test_old_private_listings_are_queued_once(self):                 # KI-086
        from io import StringIO
        from django.core.management import call_command
        from apps.moderation.models import ModerationItem
        from tests.factories import make_live_property
        p = make_live_property(owner=make_client(), status='published')
        call_command('queue_unreviewed_listings', '--apply', stdout=StringIO())
        call_command('queue_unreviewed_listings', '--apply', stdout=StringIO())
        self.assertEqual(ModerationItem.objects.filter(listing_id=p.pk, status='open').count(), 1)
        p.refresh_from_db()
        self.assertEqual(p.status, 'published')
