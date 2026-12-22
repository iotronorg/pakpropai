"""
Room in the background workers for everyone else (QA-BE-051).

The worker that answers WhatsApp has few processes (two in production), shared by every organization. A turn on an
organization's own AI provider takes as long as that server takes, so two messages to one slow server stopped the
answers of all organizations. In every worker container at least one process stays free of such work: the others are
handed out as slots (Redis keys that expire, so a killed worker gives its slot back).

A WhatsApp task asks for its slot first (``turn``) and goes back to the queue for a few seconds when there is none.
Any other call that finds no slot is refused with ``busy`` and uses the caller's usual fallback.
"""
from __future__ import annotations

import logging
import socket
import threading
import uuid
from contextlib import contextmanager

from django.conf import settings
from django.core.cache import cache

from .backends.errors import ProviderError

logger = logging.getLogger(__name__)

WAIT_STEP_S, WAIT_MAX_S = 5, 120
_held = threading.local()


def _key(n: int) -> str:
    return f'ai:own:worker:{socket.gethostname()}:{n}'


def _take() -> tuple[str, str] | None:
    token, ttl = uuid.uuid4().hex, int(settings.AI_OWN_WORKER_LIMIT_S * 2 + 60)     # voice note + answer
    try:
        for n in range(settings.AI_OWN_WORKER_CALLS):
            if cache.add(_key(n), token, ttl):
                return _key(n), token
    except Exception:  # noqa: BLE001 - no Redis: answer without the limit rather than lose the message
        logger.warning('ai.worker_room: slots unavailable; continuing without one', exc_info=True)
        return '', token
    return None


def _give_back(slot) -> None:
    key, token = slot
    if not key:
        return
    try:
        if cache.get(key) == token:            # not one that expired and is somebody else's now
            cache.delete(key)
    except Exception:  # noqa: BLE001 - it expires by itself
        logger.warning('ai.worker_room: slot not given back', exc_info=True)


@contextmanager
def slot():
    """One slot of this worker for the block; ``ProviderError('busy')`` when all are taken."""
    if getattr(_held, 'on', False):
        yield
        return
    taken = _take()
    if taken is None:
        raise ProviderError('busy')
    _held.on = True
    try:
        yield
    finally:
        _held.on = False
        _give_back(taken)


def _needs_slot(phone: str, phone_number_id: str) -> bool:
    from apps.whatsapp.automation import ai_replies_to
    from apps.whatsapp.numbers import org_for_number

    from . import providers
    try:
        org = org_for_number(phone_number_id)
        return org is not None and providers.active(org) is not None and ai_replies_to(phone, org)
    except Exception:  # noqa: BLE001 - the task has its own handling of a failing database
        return False


@contextmanager
def turn(task, phone: str, phone_number_id: str, waited: int):
    """
    Around a WhatsApp task. Yields False when the message was put back in the queue: the task must do nothing.
    After ``WAIT_MAX_S`` it runs without a slot, and the client gets the usual "try again" answer.
    """
    if not phone or not _needs_slot(phone, phone_number_id):
        yield True
        return
    context = slot()
    try:
        context.__enter__()
    except ProviderError:
        yield not (waited < WAIT_MAX_S and _put_back(task, waited))
        return
    try:
        yield True
    finally:
        context.__exit__(None, None, None)


def _put_back(task, waited: int) -> bool:
    request = task.request
    try:
        task.apply_async(args=request.args, kwargs={**(request.kwargs or {}), 'waited': waited + WAIT_STEP_S},
                         countdown=WAIT_STEP_S, retries=request.retries or 0)
    except Exception:  # noqa: BLE001 - answering late beats losing the message
        logger.warning('ai.worker_room: message not put back; answering without a slot', exc_info=True)
        return False
    return True
