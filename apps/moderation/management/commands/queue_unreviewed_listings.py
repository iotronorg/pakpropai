"""
KI-086: private people's listings published before moderation existed (T-2014) were never reviewed.

    python manage.py queue_unreviewed_listings            # dry run: counts
    python manage.py queue_unreviewed_listings --apply    # open a review item for each (they stay public)

A listing stays visible while it waits; a moderator approves it or takes it down as usual. Repeatable:
listings with an open or approved item are skipped.
"""
from django.core.management.base import BaseCommand

from apps.moderation.models import ModerationItem
from apps.properties.models import Property


def unreviewed():
    reviewed = ModerationItem.objects.filter(status__in=[ModerationItem.Status.OPEN, ModerationItem.Status.APPROVED])
    return (Property.objects.filter(status=Property.Status.PUBLISHED,
                                    listing_owner_type=Property.ListingOwnerType.CLIENT)
            .exclude(pk__in=reviewed.values('listing_id')))


class Command(BaseCommand):
    help = 'Queue never-reviewed private listings for moderation (KI-086).'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, apply=False, **options):
        from apps.moderation.services import open_item
        rows = list(unreviewed().order_by('created_at'))
        if not apply:
            self.stdout.write(f'{len(rows)} published private listings were never reviewed (dry run).')
            return
        for p in rows:
            open_item(p, ModerationItem.Reason.REVIEW)
        self.stdout.write(f'{len(rows)} listings queued for review; they stay public meanwhile.')
