"""
Async Celery tasks for the AI app — security alerting, admin notifications,
and fire-and-forget token usage recording.
"""
import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    ignore_result=True,
    max_retries=3,
    default_retry_delay=10,
    queue='default',
)
def record_token_usage(
    org_id: str,
    tokens_in: int,
    tokens_out: int,
    model: str = 'llm',
    intent: str | None = None,
    cache_hit: bool = False,
) -> None:
    """Fire-and-forget: write TokenUsageRecord without blocking the WA response path."""
    try:
        from apps.ai.models import TokenUsageRecord
        from apps.organizations.models import Organization
        org = Organization.objects.get(id=org_id)
        TokenUsageRecord.objects.create(
            org=org,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            model=model,
            intent=intent,
            cache_hit=cache_hit,
        )
    except Exception as exc:
        logger.error('record_token_usage failed org=%s: %s', org_id, exc)


@shared_task(ignore_result=True, max_retries=2, default_retry_delay=10)
def alert_security_violation(phone: str, organization_id: str, violation_type: str) -> None:
    """
    Dispatched by GuardrailEngine on HIGH/CRITICAL violations.
    Notifies all active admin users via the standard notify_user pipeline
    (WhatsApp + in-app notification record).
    """
    from apps.notifications.services import notify_platform_admins
    title, message = security_alert_text(phone, organization_id, violation_type)
    # FBG-131: super and ops admins (was the first 10 admins of any platform role); the row opens the
    # security events page and names the organization
    sent = notify_platform_admins(
        SECURITY_ALERT_ROLES, title=title, message=message, event='security.guardrail_violation',
        path=SECURITY_ALERT_PATH, entity=('organization', organization_id) if organization_id else None)
    if not sent:
        logger.warning("alert_security_violation: no platform admin notified")


SECURITY_ALERT_ROLES = ('ops_admin',)
SECURITY_ALERT_PATH = '/admin/system/security'


def security_alert_text(phone: str, organization_id: str, violation_type: str) -> tuple[str, str]:
    """Title and message of a guardrail alert (shared with the synchronous fallback in ``guardrails``)."""
    title = f"Security alert: {violation_type.replace('_', ' ')}"
    message = (
        f"Guardrail blocked a {violation_type} attempt.\n"
        f"Phone: {phone or 'unknown'}\n"
        f"Organization: {organization_id or 'none'}\n"
        "Open Admin → System → Security for details."
    )
    return title, message


@shared_task(name='apps.ai.tasks.purge_pending_actions', ignore_result=True)
def purge_pending_actions() -> int:
    """Expire/retire PendingAction rows (T-2012)."""
    from apps.ai.confirmation import purge
    return purge()


@shared_task(name='apps.ai.tasks.purge_ai_traces', ignore_result=True)
def purge_ai_traces() -> int:
    """Delete AITrace rows past retention (T-2011)."""
    from apps.ai.tracing import purge
    return purge()


@shared_task(bind=True, ignore_result=True, max_retries=5, default_retry_delay=300, queue='default')
def embed_org_knowledge_task(self, org_id: str, source: str, market: str) -> None:
    """
    T-4040d: embed the passages an org admin just uploaded. The text is already searchable
    (full-text); vectors that cannot be made now are retried, and `ingest_knowledge
    --embed-pending` catches whatever is still missing after the retries.
    """
    from apps.ai import knowledge_store as K
    from apps.organizations.models import Organization
    org = Organization.objects.filter(pk=org_id).first()
    if org is None:
        return
    chunks = K.pending_for(organization=org, source=source, market=market)
    if not chunks:
        return
    stats = K.embed_pending(chunks)
    if stats.get('pending_embedding'):
        try:
            raise self.retry()
        except self.MaxRetriesExceededError:
            logger.warning('embed_org_knowledge: %d passages left without vectors org=%s',
                           stats['pending_embedding'], org_id)


@shared_task(bind=True, ignore_result=True, max_retries=5, default_retry_delay=300, queue='default')
def reembed_org_knowledge_task(self, org_id: str) -> None:
    """ADR-115: after a provider change the organization's passages need vectors of the new model.
    Text search covers them meanwhile."""
    from apps.ai import knowledge_store as K
    from apps.organizations.models import Organization
    org = Organization.objects.filter(pk=org_id).first()
    if org is None:
        return
    if K.embed_pending(K.outdated(org)).get('pending_embedding'):
        try:
            raise self.retry()
        except self.MaxRetriesExceededError:
            logger.warning('reembed_org_knowledge: passages left without vectors org=%s', org_id)
