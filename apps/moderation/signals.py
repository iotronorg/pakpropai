from django.db.models.signals import post_save
from django.dispatch import receiver

from django.db import transaction

from apps.properties.models import ListingTransition, PropertyImage


@receiver(post_save, sender=ListingTransition, dispatch_uid='moderation_on_transition')
def _on_transition(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        from .services import on_transition
        on_transition(instance)


@receiver(post_save, sender=PropertyImage, dispatch_uid='moderation_review_image')
def _on_image(sender, instance, created, raw=False, **kwargs):
    if created and not raw and instance.sha256:            # KI-086: sanitised uploads only
        from .tasks import review_listing_images
        transaction.on_commit(lambda: review_listing_images.delay([str(instance.pk)]))
