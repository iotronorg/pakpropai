"""
Merging a duplicate lead into the one that is kept (FBG-162).

Everything on the duplicate moves to the kept lead before the duplicate is deleted.
Most relations to ``Lead`` are ``on_delete=CASCADE``, so a relation forgotten here is
deleted without a word: ``MOVED`` must name every one (``tests/test_lead_merge.py``
compares it with the model). Call inside a transaction, with both leads locked.
"""
from __future__ import annotations

from django.utils import timezone

from .models import Lead, LeadActivity, LeadOffer

# Reverse relation → name of its count in the audit event.
MOVED = {
    'messages': 'messages',
    'enquiries': 'enquiries',
    'appointments': 'visits',
    'tasks': 'tasks',
    'offers': 'offers',
    'activities': 'activities',
    'score_history': 'score_history',
    'saved_listings': 'saved_listings',
    'campaign_recipients': 'campaign_recipients',
    'referral_links': 'referral_links',
    'voice_calls': 'voice_calls',
    'syndication_submissions': 'syndication_submissions',
}
SUPERSEDED = 'Accepted on a duplicate lead; withdrawn when the leads were merged.'


def _offers(primary: Lead, secondary: Lead, user) -> int:
    """
    One accepted offer per lead and listing (``lead_offer_one_accepted``): where both leads have
    one, the kept lead's stands and the duplicate's becomes ``withdrawn``, with a note saying why.
    """
    taken = primary.offers.filter(status=LeadOffer.Status.ACCEPTED, property__isnull=False).values('property_id')
    clash = list(secondary.offers.filter(status=LeadOffer.Status.ACCEPTED, property_id__in=taken))
    now = timezone.now()
    for offer in clash:
        offer.status, offer.decided_at = LeadOffer.Status.WITHDRAWN, now
        offer.decision_note = f'{SUPERSEDED} {offer.decision_note}'.strip()[:300]
        offer.save(update_fields=['status', 'decided_at', 'decision_note', 'updated_at'])
        LeadActivity.objects.create(
            lead=primary, actor=user, action=LeadActivity.ActionType.OFFER,
            notes=f'Offer withdrawn: {offer.currency} {offer.amount:,}. {SUPERSEDED}',
            meta={'offer': str(offer.pk), 'status': offer.status, 'property': str(offer.property_id)})
    return len(clash)


def _saved_listings(primary: Lead, secondary: Lead) -> None:
    """A listing kept on both leads stays once; its note is not lost if the kept lead has none."""
    mine = {row.property_id: row for row in primary.saved_listings.all()}
    for row in secondary.saved_listings.filter(property_id__in=list(mine)):
        keep = mine[row.property_id]
        if row.note and not keep.note:
            keep.note = row.note
            keep.save(update_fields=['note'])
        row.delete()


def _campaigns(primary: Lead, secondary: Lead) -> None:
    """One row per campaign: the one that was sent, so nobody gets the campaign twice."""
    mine = {row.campaign_id: row for row in primary.campaign_recipients.all()}
    for row in secondary.campaign_recipients.filter(campaign_id__in=list(mine)):
        keep = mine[row.campaign_id]
        sent = row.DeliveryStatus.SENT
        (keep if row.delivery_status == sent and keep.delivery_status != sent else row).delete()


def _referrals(primary: Lead, secondary: Lead) -> None:
    """One link per organization and lead: a second one keeps working as an organization's link."""
    secondary.referral_links.filter(org_id__in=primary.referral_links.values('org_id')).update(lead=None)


def move_everything(primary: Lead, secondary: Lead, user) -> dict[str, int]:
    """Re-point every row of ``secondary`` to ``primary``; returns the counts for the audit event."""
    withdrawn = _offers(primary, secondary, user)
    _saved_listings(primary, secondary)
    _campaigns(primary, secondary)
    _referrals(primary, secondary)
    counts = {name: getattr(secondary, relation).update(lead=primary) for relation, name in MOVED.items()}
    return {**counts, 'offers_withdrawn': withdrawn}
