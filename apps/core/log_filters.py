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


def mask_personal(text: str) -> str:
    if not text:
        return text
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
