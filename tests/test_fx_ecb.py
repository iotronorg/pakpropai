"""KI-081 / T-5104 (owner 2026-11-30): ECB daily reference rates, AED by its peg, PKR flagged."""
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase

from apps.markets import fx_ecb as E
from apps.markets.fx import rates
from apps.markets.models import FxRate

TODAY = __import__('django.utils.timezone', fromlist=['x']).now().date()
SAMPLE = b'''<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
  <gesmes:subject>Reference rates</gesmes:subject>
  <Cube><Cube time="DAY">
    <Cube currency="USD" rate="1.0500"/><Cube currency="GBP" rate="0.8400"/>
    <Cube currency="CAD" rate="1.4700"/><Cube currency="JPY" rate="158.00"/>
  </Cube></Cube>
</gesmes:Envelope>'''.replace(b'DAY', TODAY.isoformat().encode())


class ParseTest(SimpleTestCase):
    def test_parse_and_convert_to_per_usd(self):
        day, per_eur = E.parse(SAMPLE)
        self.assertEqual(day, TODAY)
        usd = E.per_usd(per_eur)
        self.assertEqual(usd['GBP'], Decimal('0.80000000'))
        self.assertEqual(usd['CAD'], Decimal('1.40000000'))
        self.assertEqual(usd['EUR'], Decimal('0.95238095'))
        self.assertNotIn('USD', usd)

    def test_bad_files_are_refused(self):
        for body in (b'not xml', b'<a/>', b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
                                            b'<Cube><Cube time="2026-11-27"><Cube currency="USD" rate="&e;"/></Cube></Cube>'):
            with self.assertRaises(E.FxImportError):
                E.parse(body)


class StoreTest(TestCase):
    def test_import_stores_ecb_and_aed_peg_and_converts(self):
        with mock.patch.object(E, 'fetch', return_value=SAMPLE):
            out = StringIO()
            call_command('import_fx_rates', '--ecb', stdout=out)
        self.assertIn(f'{TODAY} (ECB)', out.getvalue())
        r = rates(['GBP', 'AED', 'PKR'])
        self.assertEqual(FxRate.objects.get(currency='AED').per_usd, Decimal('3.6725'))
        self.assertEqual(FxRate.objects.get(currency='GBP').source, E.SOURCE)
        self.assertEqual(r.convert(367_250, 'AED', 'GBP'), 80_000)
        self.assertIsNone(r.convert(1000, 'PKR', 'GBP'))                 # PKR is not an ECB currency

    def test_reimport_replaces_the_day(self):
        with mock.patch.object(E, 'fetch', return_value=SAMPLE):
            E.import_ecb()
            E.import_ecb()
        self.assertEqual(FxRate.objects.filter(currency='GBP').count(), 1)

    def test_command_reports_download_errors(self):
        with mock.patch.object(E, 'fetch', side_effect=E.FxImportError('ECB download failed (Timeout)')):
            with self.assertRaisesMessage(CommandError, 'ECB download failed'):
                call_command('import_fx_rates', '--ecb')
        with self.assertRaises(CommandError):
            call_command('import_fx_rates')

    def test_scheduled_daily(self):
        from django.conf import settings
        self.assertEqual(settings.CELERY_BEAT_SCHEDULE['import-ecb-fx-rates']['task'],
                         'apps.markets.tasks.import_ecb_fx_rates')
