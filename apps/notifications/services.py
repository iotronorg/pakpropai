import logging

from django.db import transaction

from apps.whatsapp.client import get_wa_client

logger = logging.getLogger(__name__)


def send_whatsapp_otp(phone: str, code: str) -> None:
    """Synchronous OTP send (global credentials). Never logs the code (KI-033)."""
    try:
        get_wa_client(None).send_otp(phone, code)
    except Exception as exc:
        logger.error("OTP WhatsApp send failed for %s: %s", phone, exc)
        raise


_EVENT_PREF_FIELD = {
    'lead_updates':          'lead_updates',
    'appointment_reminders': 'appointment_reminders',
    'deal_updates':          'deal_updates',
    'report_ready':          'report_ready',
    'saved_searches':        'saved_searches',
    'marketing':             'marketing',
}


def notify_user(
    user,
    title: str,
    message: str,
    send_whatsapp: bool = True,
    event_type: str = 'lead_updates',
    send_email: bool = False,
    path: str = '',
    event: str = '',
    entity: tuple | None = None,
    organization=None,
) -> bool:
    """
    Create a Notification record (the in-app inbox) and deliver it by WhatsApp and/or
    email as the user's preferences allow. ``path`` is the page the email links to.
    ``event`` names the cause (e.g. ``enquiry.new``) so delivery can be measured.
    Never raises; False means it failed (the caller may retry).
    FBG-007: ``entity`` is ``(type, id)`` of the object a click opens and ``organization``
    the organization it belongs to; both, with ``path``, are kept on the row, and the new
    row is pushed to the recipient's open dashboards (``notification.created``).
    """
    try:
        from .models import Notification, UserNotificationPreference

        prefs, _ = UserNotificationPreference.objects.get_or_create(user=user)

        # Resolve whether WhatsApp delivery is permitted by user preferences
        channel_allowed = prefs.whatsapp_enabled
        event_field = _EVENT_PREF_FIELD.get(event_type, 'lead_updates')
        event_allowed = getattr(prefs, event_field, True)

        deliver = send_whatsapp and channel_allowed and event_allowed
        with transaction.atomic():
            n = Notification.objects.create(
                user=user,
                title=title,
                message=message,
                event=event[:40],
                channel=Notification.Channel.WHATSAPP,
                path=(path or '')[:300],
                entity_type=str(entity[0])[:30] if entity else '',
                entity_id=str(entity[1])[:64] if entity else '',
                organization=organization,
            )
            from apps.core import realtime
            realtime.to_user(user, 'notification.created',
                             {'id': str(n.pk), 'event': n.event, 'title': title, 'path': n.path},
                             org_id=getattr(organization, 'pk', None))
            # The inbox is the in-app channel: it is delivered when this commits.
            from apps.core.metrics import observe_delivery
            transaction.on_commit(lambda: observe_delivery(n.event, 'in_app', n.created_at))
            if deliver:
                # Transactional outbox (ADR-014): the delivery commits with the row.
                from .delivery import enqueue_notification
                enqueue_notification(n)

        if prefs.push_enabled and event_allowed:            # T-4100: FCM, after the row commits
            from .push import configured
            if configured():
                from .tasks import send_push
                transaction.on_commit(lambda: send_push.delay(str(n.pk), path))

        if send_email and prefs.email_enabled and event_allowed:
            from .delivery import enqueue_email
            enqueue_email(user, title, message, key=f'email:{n.pk}', event_type=event_type, path=path,
                          event=n.event)

        if send_whatsapp and not deliver:
            from apps.core.metrics import delivery_failed
            delivery_failed(n.event, 'whatsapp', 'preferences')
            n.status = Notification.Status.FAILED
            n.error  = 'Blocked by user notification preferences'
            n.save(update_fields=['status', 'error'])
            logger.debug(
                f"notify_user: delivery skipped for {getattr(user, 'phone', '?')} "
                f"(channel_allowed={channel_allowed}, event={event_type}={event_allowed})"
            )
        return True
    except Exception as exc:
        logger.warning(f"notify_user failed for {getattr(user, 'phone', '?')}: {exc}")
        return False


# ── FBG-131: alerts for platform staff ────────────────────────────────────────

ALERT_LIMIT = 25


def platform_admins(*roles: str):
    """Active platform admins whose ``platform_role`` is ``super_admin`` or one of ``roles``. An admin account
    with no platform role is a legacy full admin and is included (as ``core.permissions.platform_roles``)."""
    from django.contrib.auth import get_user_model
    from django.db.models import Q
    return (get_user_model().objects.filter(role='admin', is_active=True)
            .filter(Q(platform_role__in=('super_admin',) + roles) | Q(platform_role__isnull=True)
                    | Q(platform_role=''))
            .order_by('pk'))


def notify_platform_admins(roles: tuple, *, title: str, message: str, event: str, path: str = '',
                           entity: tuple | None = None, organization=None, send_whatsapp: bool = True,
                           send_email: bool = False) -> int:
    """Notify the platform admins of ``roles`` (see ``platform_admins``), at most ``ALERT_LIMIT``. Each row
    carries ``event`` (the console localizes by it), ``path`` (what a click opens) and a title. Returns how
    many were written; never raises."""
    sent = 0
    try:
        for admin in platform_admins(*roles)[:ALERT_LIMIT]:
            sent += bool(notify_user(admin, title=title, message=message, event=event, path=path, entity=entity,
                                     organization=organization, send_whatsapp=send_whatsapp,
                                     send_email=send_email))
    except Exception:
        logger.error('notify_platform_admins(%s) failed', event, exc_info=True)
    return sent
