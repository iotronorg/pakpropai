"""Market tasks."""
import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=1800, ignore_result=True)
def import_ecb_fx_rates(self):
    """KI-081 / T-5104: the ECB daily reference rates (retried for a few hours if the ECB is down)."""
    from .fx_ecb import FxImportError, import_ecb
    try:
        return import_ecb()
    except FxImportError as exc:
        logger.warning('fx.ecb failed: %s', exc)
        raise self.retry(exc=exc)

