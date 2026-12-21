"""
KI-084: delete data-export files that older versions uploaded to Cloudinary (``gdpr_exports/``).

    python manage.py purge_cloudinary_exports            # dry run: counts only
    python manage.py purge_cloudinary_exports --apply    # delete at Cloudinary, clear the URL, mark expired

Exports have been stored encrypted in our own database since KI-066, so nothing a person can still
download is lost. Safe to repeat ("not found" counts as deleted). check_release warns while any remain.
"""
from django.core.management.base import BaseCommand

from apps.compliance.cloud_files import CloudFileError, delete, parse
from apps.compliance.models import DataExportRequest


def cloudinary_exports():
    return [r for r in DataExportRequest.objects.exclude(file_url='').only('id', 'file_url')
            if parse(r.file_url) is not None]


class Command(BaseCommand):
    help = 'Delete old data-export files at Cloudinary (KI-084).'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Delete (default: dry run)')

    def handle(self, *args, apply=False, **options):
        rows = cloudinary_exports()
        if not apply:
            self.stdout.write(f'{len(rows)} export files at Cloudinary (dry run; add --apply to delete).')
            return
        done = failed = 0
        for row in rows:
            try:
                delete(row.file_url)
            except CloudFileError as exc:
                failed += 1
                self.stderr.write(f'export {row.id}: {exc}')
                continue
            DataExportRequest.objects.filter(pk=row.pk).update(file_url='', status=DataExportRequest.Status.EXPIRED)
            done += 1
        self.stdout.write(f'{done} deleted, {failed} failed.')
