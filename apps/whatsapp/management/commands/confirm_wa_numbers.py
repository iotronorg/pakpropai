from django.core.management.base import BaseCommand

from apps.whatsapp import numbers
from apps.whatsapp.models import OrgWhatsAppConfig


class Command(BaseCommand):
    help = ('Ask Meta to confirm the saved WhatsApp number of every active configuration (FBG-070). '
            'Run once after the deploy; a number that is not confirmed receives no messages. Safe to repeat.')

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only list the numbers not confirmed yet')

    def handle(self, *args, **o):
        failed = 0
        rows = (OrgWhatsAppConfig.objects.filter(is_active=True).exclude(phone_number_id='')
                .select_related('organization'))
        for cfg in rows:
            org = cfg.organization
            if org.wa_phone_number_id == cfg.phone_number_id:
                continue
            if o['dry_run']:
                self.stdout.write(f'{org.pk} {org.name}: not confirmed')
                continue
            try:
                numbers.confirm(org, cfg)
                self.stdout.write(f'{org.pk} {org.name}: confirmed')
            except numbers.NumberError as exc:
                failed += 1
                self.stdout.write(f'{org.pk} {org.name}: {exc}')
        self.stdout.write(f'{failed} could not be confirmed.')
