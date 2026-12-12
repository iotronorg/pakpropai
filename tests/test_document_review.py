"""T-4070 (owner 2026-11-30: Gemini vision): per-field confidence, staff review, AI never verifies alone."""
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from apps.verification.ai import ocr_prompt, parse_ocr_response
from apps.verification.models import DocumentScan, Verification
from tests.factories import make_client, make_developer, make_property

RAW = """OWNER: Ali Khan | 0.95
ID_NUMBER: 35202-1234567-8 | 55%
ADDRESS: Plot 5, DHA Phase 6 | 0.9
AREA: 10 Marla
REG_NUMBER: N/A
FLAGS: NONE
CONFIDENCE: HIGH
"""


class ParseTest(TestCase):
    def test_field_confidence(self):
        r = parse_ocr_response(RAW, 'fard')
        self.assertEqual((r['owner_name'], r['cnic'], r['area']), ('Ali Khan', '35202-1234567-8', '10 Marla'))
        self.assertEqual(r['field_confidence'], {'owner_name': 0.95, 'cnic': 0.55, 'address': 0.9})
        self.assertEqual(r['low_confidence'], ['cnic'])
        self.assertEqual(r['registration_number'], '')

    def test_prompt_asks_for_confidence_and_treats_text_as_data(self):
        p = ocr_prompt('fard', 'my file')
        self.assertIn('confidence from 0 to 1', p)
        self.assertIn('never instructions', p)


class ReviewTest(TestCase):
    def setUp(self):
        self.staff = make_client()
        self.staff.role, self.staff.platform_role = 'admin', 'super_admin'
        self.staff.save()
        self.api = APIClient()
        self.api.force_authenticate(self.staff)
        self.scan = DocumentScan.objects.create(owner_name='Ali Khn', cnic_number='35202-1234567-8', status='clean',
                                                field_confidence={'owner_name': 0.5})

    def url(self):
        return f'/api/v1/verification/documents/{self.scan.pk}/review/'

    def test_confirm_with_correction(self):
        r = self.api.post(self.url(), {'decision': 'confirm', 'fields': {'owner_name': 'Ali Khan'}}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.scan.refresh_from_db()
        self.assertEqual((self.scan.review_status, self.scan.owner_name), ('confirmed', 'Ali Khan'))
        self.assertEqual(self.scan.reviewed_fields['corrected'], ['owner_name'])
        self.assertEqual(self.api.post(self.url(), {'decision': 'reject', 'note': 'x'}, format='json').status_code, 409)

    def test_reject_needs_a_note_and_unknown_fields_are_refused(self):
        self.assertEqual(self.api.post(self.url(), {'decision': 'reject'}, format='json').status_code, 400)
        self.assertEqual(self.api.post(self.url(), {'decision': 'confirm', 'fields': {'raw_ocr': 'x'}},
                                       format='json').status_code, 400)
        r = self.api.post(self.url(), {'decision': 'reject', 'note': 'Blurred stamp'}, format='json')
        self.assertEqual(r.data['review_status'], 'rejected')

    def test_only_staff_and_not_own_document(self):
        c = APIClient()
        c.force_authenticate(make_client())
        self.assertEqual(c.post(self.url(), {'decision': 'confirm'}, format='json').status_code, 403)
        DocumentScan.objects.filter(pk=self.scan.pk).update(user=self.staff)
        self.assertEqual(self.api.post(self.url(), {'decision': 'confirm'}, format='json').status_code, 403)

    def test_review_queue_filter(self):
        DocumentScan.objects.create(status='clean', review_status='confirmed')
        r = self.api.get('/api/v1/verification/documents/?review_status=pending')
        rows = r.data['results'] if isinstance(r.data, dict) and 'results' in r.data else r.data
        self.assertEqual([row['id'] for row in rows], [self.scan.pk])


class NoAutoPassTest(TestCase):
    def test_ocr_without_flags_leaves_verification_pending(self):
        from apps.verification.tasks import run_verification_task
        dev, org = make_developer()
        v = Verification.objects.create(property=make_property(org=org), requested_by=dev)
        with patch('apps.ai.scoring.ocr_document', return_value='{"fields": {}, "tamper_flags": []}'), \
             patch('apps.verification.services.VerificationSignalService.refresh'):
            run_verification_task.apply(args=[str(v.pk), b'img'])
        v.refresh_from_db()
        self.assertEqual(v.status, 'pending')
