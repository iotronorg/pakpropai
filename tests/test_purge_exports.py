"""KI-084: old data-export files at Cloudinary are deleted by a command and reported by check_release."""
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from apps.compliance.models import DataExportRequest
from apps.core.release_checks import check_third_party_data
from tests.factories import make_client

URL = 'https://res.cloudinary.com/demo/raw/upload/v1/gdpr_exports/x.json'


class PurgeExportsTest(TestCase):
    def setUp(self):
        self.old = DataExportRequest.objects.create(user=make_client(), status='ready', file_url=URL)
        DataExportRequest.objects.create(user=make_client(), status='ready', file_url='')

    def test_dry_run_then_apply(self):
        self.assertEqual(check_third_party_data()[0].level, 'warn')
        out = StringIO()
        call_command('purge_cloudinary_exports', stdout=out)
        self.assertIn('1 export files', out.getvalue())
        with mock.patch('apps.compliance.management.commands.purge_cloudinary_exports.delete',
                        return_value=True) as d:
            call_command('purge_cloudinary_exports', '--apply', stdout=StringIO())
        d.assert_called_once_with(URL)
        self.old.refresh_from_db()
        self.assertEqual((self.old.file_url, self.old.status), ('', 'expired'))
        self.assertEqual(check_third_party_data()[0].level, 'ok')

    def test_failure_keeps_the_row(self):
        from apps.compliance.cloud_files import CloudFileError
        with mock.patch('apps.compliance.management.commands.purge_cloudinary_exports.delete',
                        side_effect=CloudFileError('x')):
            call_command('purge_cloudinary_exports', '--apply', stdout=StringIO(), stderr=StringIO())
        self.old.refresh_from_db()
        self.assertEqual(self.old.file_url, URL)
