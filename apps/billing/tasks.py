"""Billing tasks."""
from celery import shared_task


@shared_task(ignore_result=True)
def expire_manual_plans():
    """T-5107: invoice-paid plans past their period and grace go back to trial."""
    from .manual import expire_manual_plans as run
    return run()
