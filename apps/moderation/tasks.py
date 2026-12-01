from celery import shared_task


@shared_task
def notify_overdue_moderation():
    from .services import notify_overdue
    return notify_overdue()


@shared_task(ignore_result=True)
def review_listing_images(image_ids):
    """KI-086: check new listing photos for contact details, watermarks and unsuitable content."""
    from .images import review_images
    return review_images(image_ids)


@shared_task(ignore_result=True)
def review_unchecked_images(limit: int = 200):
    """Daily sweep for photos not yet checked (provider down at upload, or uploaded before KI-086)."""
    from apps.properties.models import PropertyImage
    from .images import review_images
    ids = list(PropertyImage.objects.filter(content_checked_at__isnull=True).exclude(sha256='')
               .order_by('-created_at').values_list('pk', flat=True)[:limit])
    return review_images(ids) if ids else 0
