"""
What a listing photo shows (KI-086): contact details, another portal's watermark, not a property,
unsafe content, identifiable people. Checked once per image after upload with the vision model.

Results become moderation flags (``checks.run``): a published listing with a new flag goes back to
review like any edit. Without a configured AI provider nothing is checked and nothing is flagged.
"""
from __future__ import annotations

import logging

from django.utils import timezone

logger = logging.getLogger(__name__)

# model answer → moderation flag
FLAGS = {'contact_details': 'image_contact_details', 'other_portal': 'image_other_portal',
         'not_property': 'image_not_property', 'unsafe': 'image_unsafe',
         'identifiable_people': 'image_identifiable_people'}


def review(image) -> list[str]:
    """Ask the vision model about one image; returns moderation flag codes (raises on provider failure)."""
    from apps.ai import llm
    with image.image.open('rb') as f:
        data = f.read()
    mime = 'image/png' if image.image.name.lower().endswith('.png') else 'image/webp' \
        if image.image.name.lower().endswith('.webp') else 'image/jpeg'
    p = image.property
    result = llm.vision('image.review', data, mime, country=p.market_id or p.country or None,
                        organization=p.organization, interaction_type='image_review')
    answer = llm.parse_json(result.text)
    if not isinstance(answer, dict):
        raise ValueError('image review: not a JSON object')
    return sorted(flag for key, flag in FLAGS.items() if answer.get(key) is True)


def review_images(image_ids) -> int:
    """Check the given images; re-run the listing's moderation checks when something was found."""
    from apps.ai import llm
    from apps.properties.models import PropertyImage
    if not llm.any_configured():
        return 0
    found, listings = 0, set()
    for img in PropertyImage.objects.filter(pk__in=list(image_ids), content_checked_at__isnull=True) \
            .select_related('property', 'property__organization'):
        try:
            flags = review(img)
        except llm.AIStopped:
            return found                                     # try again on the next upload or sweep
        except Exception as exc:                             # noqa: BLE001 - one image must not stop the rest
            logger.warning('image review failed for %s: %s', img.pk, type(exc).__name__)
            continue
        PropertyImage.objects.filter(pk=img.pk).update(content_flags=flags, content_checked_at=timezone.now())
        if flags:
            found += 1
            listings.add(img.property_id)
    if listings:
        from apps.properties.models import Property
        from .services import after_edit
        for p in Property.objects.filter(pk__in=listings):
            after_edit(p, None)
    return found


def flags_for(p) -> list[str]:
    from apps.properties.models import PropertyImage
    out = set()
    for flags in PropertyImage.objects.filter(property=p).exclude(content_flags=[]).values_list('content_flags',
                                                                                               flat=True):
        out.update(f for f in flags or () if f in FLAGS.values())
    return sorted(out)
