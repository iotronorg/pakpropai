import logging
from apps.core.context import get_lead_id, get_organization_id, get_request_id


class TraceContextFilter(logging.Filter):
    """
    Injects organization_id and lead_id from the per-request context vars into
    every LogRecord so that structured log sinks (stdout JSON, Sentry, etc.) can
    correlate entries by tenant and lead without manual field threading.

    Attached to all handlers in the LOGGING config. Returns '-' when a field
    has no value so that log lines are always parseable.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.organization_id = get_organization_id() or '-'
        record.lead_id = get_lead_id() or '-'
        record.request_id = get_request_id() or '-'
        return True


# ── QA-BE-028: personal data out of logs ─────────────────────────────────────
# Phone numbers are this product's main identifier and were written in full by ~35 log calls (and message
# text by a few). Logs cannot follow an erasure request, so numbers and emails are masked where every log
# line starts: the record. stdout, Sentry (which reads records before any handler) and Celery workers all
# see the masked text. ``id=<digits>`` is kept: those are provider ids (Meta media ids), not people.
import re

_PHONE = re.compile(r'(?<![\w.])(?<!id=)\+?\d{10,15}(?![\w.])')
_EMAIL = re.compile(r'([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})')


# ADR-115: provider keys organizations typed in. Nothing should log one; if something does, it stays unreadable.
_SECRET = re.compile(r'\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{20,}|enc1:[A-Za-z0-9_=-]{20,})'
                     r'|(?<=Bearer )[A-Za-z0-9._~+/=-]{12,}')


def mask_personal(text: str) -> str:
    if not text:
        return text
    text = _SECRET.sub('[secret]', text)
    text = _PHONE.sub(lambda m: ('+' if m.group().startswith('+') else '') + '…' + m.group()[-3:], text)
    return _EMAIL.sub(r'\1***@\2', text)


_base_factory = logging.getLogRecordFactory()


def _masked_record(*args, **kwargs):
    record = _base_factory(*args, **kwargs)
    try:
        message = record.getMessage()
    except Exception:                       # a bad format string: leave it to the formatter, as before
        return record
    masked = mask_personal(message)
    if masked != message:                   # untouched otherwise: Sentry groups by the message template
        record.msg, record.args = masked, None
    return record


def install_masking():
    if getattr(logging.getLogRecordFactory(), '_realtron_masking', False):
        return
    _masked_record._realtron_masking = True
    logging.setLogRecordFactory(_masked_record)


class PersonalDataFilter(logging.Filter):
    """Handler filter: installs record masking, and masks traceback text (formatted after the record)."""

    def __init__(self, name=''):
        super().__init__(name)
        install_masking()

    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info and not record.exc_text:
            record.exc_text = mask_personal(logging.Formatter().formatException(record.exc_info))
        elif record.exc_text:
            record.exc_text = mask_personal(record.exc_text)
        return True


# ── QA-BE-035: Sentry events ─────────────────────────────────────────────────
# QA-BE-028 masked log records and exception messages. A Sentry error event also carries the local
# variables of every frame (the SDK's default), and in this product those are phone numbers, client
# message text and document fields: ``include_local_variables`` is off in settings, and every string left
# in the event (breadcrumbs, extra, tags, request) goes through the same masking as the logs.
SENTRY_SCRUB_KEYS = ('password', 'token', 'otp', 'secret', 'api_key', 'credential', 'access_token', 'code', 'cnic',
                     'national_id', 'tax_id', 'ntn')


def _mask_tree(value, depth=0):
    if depth > 12:
        return value
    if isinstance(value, str):
        return mask_personal(value)
    if isinstance(value, dict):
        return {k: _mask_tree(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mask_tree(v, depth + 1) for v in value]
    return value


def sentry_before_send(event, hint=None):
    req = event.get('request') or {}
    body = req.get('data')
    if isinstance(body, dict):
        for key in list(body):
            if any(s in str(key).lower() for s in SENTRY_SCRUB_KEYS):
                body[key] = '[Filtered]'
    for exc in (event.get('exception') or {}).get('values') or []:
        for frame in ((exc.get('stacktrace') or {}).get('frames') or []):
            frame.pop('vars', None)                  # belt and braces: off in settings already
    for thread in (event.get('threads') or {}).get('values') or []:
        for frame in ((thread.get('stacktrace') or {}).get('frames') or []):
            frame.pop('vars', None)
    for key in ('exception', 'logentry', 'message', 'extra', 'breadcrumbs', 'request', 'tags', 'contexts'):
        if key in event:
            event[key] = _mask_tree(event[key])
    return event


def sentry_before_breadcrumb(crumb, hint=None):
    return _mask_tree(crumb)


def sentry_privacy_options() -> dict:
    """The Sentry options that decide what personal data leaves the server (settings and the test use these)."""
    return {
        'send_default_pii': False,                  # also redacts Celery task args in events
        'include_local_variables': False,           # frame locals: phone numbers, message text
        'before_send': sentry_before_send,
        'before_breadcrumb': sentry_before_breadcrumb,
    }
