"""QA engagement 2026-12-16: personal data in logs (QA-BE-028)."""
import logging

from django.test import SimpleTestCase

from apps.core.log_filters import PersonalDataFilter, install_masking, mask_personal


class MaskPersonalTest(SimpleTestCase):
    def test_phone_numbers_and_emails_are_masked(self):
        self.assertEqual(mask_personal('OTP failed for +923001234567: timeout'), 'OTP failed for +…567: timeout')
        self.assertEqual(mask_personal('phone=923001234567 x'), 'phone=…567 x')
        self.assertEqual(mask_personal('to sana.khan@example.co.uk now'), 'to s***@example.co.uk now')

    def test_ids_and_short_numbers_are_kept(self):
        for text in ('media_id=1234567890123456', 'org 42 lead 1234567', 'price 25000000.50', 'v=1.2.3'):
            self.assertEqual(mask_personal(text), text)


class LogRecordMaskingTest(SimpleTestCase):
    def setUp(self):
        install_masking()
        self.logger = logging.getLogger('apps.qa_logging_probe')
        self.records = []
        handler = logging.Handler()
        handler.addFilter(PersonalDataFilter())
        handler.emit = self.records.append
        self.logger.addHandler(handler)
        self.logger.setLevel(logging.INFO)
        self.addCleanup(self.logger.removeHandler, handler)

    def test_message_masked_on_the_record_itself(self):
        self.logger.warning('OTP delivery failed for %s during password reset.', '+447700900123')
        record = self.records[-1]
        self.assertEqual(record.getMessage(), 'OTP delivery failed for +…123 during password reset.')
        self.assertNotIn('447700900123', record.msg)           # Sentry reads record.msg / args, not the handler

    def test_untouched_records_keep_their_template(self):
        self.logger.info('campaign %s sent to %d people', 'abc', 12)
        record = self.records[-1]
        self.assertEqual((record.msg, record.args), ('campaign %s sent to %d people', ('abc', 12)))

    def test_traceback_text_masked(self):
        try:
            raise ValueError('no account for +923009998877')
        except ValueError:
            self.logger.exception('lookup failed')
        self.assertNotIn('923009998877', self.records[-1].exc_text)


class ConfiguredLoggingMasksTest(SimpleTestCase):
    """The settings' LOGGING installs the masking: any app logger, captured by assertLogs (no filter of ours)."""

    def test_app_logger_output_is_masked(self):
        self.assertTrue(getattr(logging.getLogRecordFactory(), '_realtron_masking', False))
        with self.assertLogs('apps.whatsapp.router', level='WARNING') as logs:
            logging.getLogger('apps.whatsapp.router').warning('lead upsert failed for phone=%s', '923001234567')
        self.assertEqual(logs.records[0].getMessage(), 'lead upsert failed for phone=…567')
