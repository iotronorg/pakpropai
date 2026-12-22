import logging
from django.db.models.signals import pre_save
from django.dispatch import receiver

logger = logging.getLogger(__name__)

HOT_THRESHOLD = 70  # score at which a lead is considered "hot"


@receiver(pre_save, sender='leads.Lead')
def record_score_change(sender, instance, **kwargs):
    """
    Before saving a Lead, compare the new score against the DB value.
    If it changed, create a LeadScoreHistory entry after the save completes.
    Uses pre_save to capture old value, then defers the write via post_save.
    """
    if not instance.pk:
        return  # new record — no history yet

    try:
        old, old_agent = sender.objects.values_list('score', 'assigned_agent_id').get(pk=instance.pk)
    except sender.DoesNotExist:
        return

    if old_agent != instance.assigned_agent_id:          # FBG-006: lead.assigned after the save
        instance._agent_changed_from = old_agent

    if old != instance.score:
        # Stash on the instance so post_save can read it without a second query
        instance._score_changed_from = old


@receiver(pre_save, sender='leads.Lead')
def _noop_post_save_hook(sender, instance, **kwargs):
    pass


from django.db.models.signals import post_save

@receiver(post_save, sender='leads.Lead')
def write_score_history(sender, instance, created, **kwargs):
    if created:
        return
    old = getattr(instance, '_score_changed_from', None)
    if old is None:
        return
    from .models import LeadScoreHistory
    LeadScoreHistory.objects.create(
        lead=instance,
        old_score=old,
        new_score=instance.score,
        reason='AI rescored' if not getattr(instance, '_score_actor', None) else 'manual override',
        changed_by=getattr(instance, '_score_actor', None),
    )
    instance._score_changed_from = None

    # Hot lead: score just crossed HOT_THRESHOLD — alert assigned agent immediately
    if old < HOT_THRESHOLD <= instance.score and instance.assigned_agent_id:
        _fire_hot_lead_alert(instance)


def _fire_hot_lead_alert(lead) -> None:
    """Send an instant WhatsApp alert to the assigned agent when a lead goes hot."""
    try:
        from .assignment import working_agent
        agent = working_agent(lead)                       # never the client's number to somebody who left
        if not agent or not agent.user or not agent.user.phone:
            return
        from apps.notifications.delivery import enqueue_whatsapp_text
        from .privacy import phone_text
        city   = lead.city_interest or 'Not specified'
        intent = lead.get_intent_display() if lead.intent else 'Not specified'
        msg = (
            f"🔥 *Hot Lead Alert!*\n\n"
            f"Lead *{phone_text(lead)}* just scored *{lead.score}/100* — they're ready to convert.\n\n"
            f"📍 City: {city}\n"
            f"🎯 Intent: {intent}\n\n"
            "Follow up NOW before the moment passes! ⚡"
        )
        # T-1022a: outbox; one alert per threshold crossing (the save that crossed it).
        stamp = lead.last_scored_at.isoformat() if lead.last_scored_at else str(lead.score)
        enqueue_whatsapp_text(agent.user.phone.lstrip('+'), msg,
                              key=f'hot_lead:{lead.pk}:{stamp}', organization=lead.organization)
        logger.info(f"Hot lead alert queued for lead={lead.id} score={lead.score} agent={agent.id}")
    except Exception as exc:
        logger.warning(f"Hot lead WA alert failed for lead {lead.id}: {exc}")


# ── FBG-006: realtime events ─────────────────────────────────────────────────

@receiver(post_save, sender='leads.Lead')
def emit_lead_events(sender, instance, created, **kwargs):
    from apps.core import realtime
    try:
        if created:
            realtime.emit(instance.organization_id, 'lead.created',
                          {'lead_id': str(instance.pk), 'source': instance.source, 'score': instance.score},
                          users=realtime.lead_users(instance))
        changed = instance.__dict__.pop('_agent_changed_from', 'unchanged')
        if (created and instance.assigned_agent_id) or (changed != 'unchanged' and instance.assigned_agent_id):
            realtime.lead_event(instance, 'lead.assigned', {'agent_id': instance.assigned_agent_id})
    except Exception:
        logger.warning('lead realtime event failed', exc_info=True)


@receiver(post_save, sender='leads.Appointment')
def emit_viewing_changed(sender, instance, created, **kwargs):
    from apps.core import realtime
    try:
        lead = instance.lead
        agent_user = instance.agent.user_id if instance.agent_id else None
        realtime.emit(lead.organization_id, 'viewing.changed',
                      {'appointment_id': str(instance.pk), 'lead_id': str(lead.pk), 'status': instance.status,
                       'scheduled_at': instance.scheduled_at.isoformat() if instance.scheduled_at else None,
                       'created': created},
                      users=[agent_user] + realtime.lead_users(lead))
    except Exception:
        logger.warning('viewing realtime event failed', exc_info=True)
