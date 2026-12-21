"""
Calendar invites for viewings (T-4100; owner decision 2026-11-30: .ics files).

RFC 5545 text built by hand (no dependency): UTC times, escaped text, lines folded at 75 octets.
The location is the listing's public area, never the exact address (ADR-024). A cancelled
viewing gives ``STATUS:CANCELLED`` with a higher ``SEQUENCE`` so calendars remove it.
"""
from __future__ import annotations

from datetime import timedelta
from datetime import timezone as dt_tz

from django.conf import settings
from django.utils import timezone

PRODID = '-//RealTron//Viewings//EN'


def _esc(text: str) -> str:
    return (str(text or '').replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,')
            .replace('\r\n', '\\n').replace('\n', '\\n'))


def _fold(line: str) -> str:
    out, raw = [], line.encode('utf-8')
    while len(raw) > 75:
        cut = 75 if not out else 74
        while cut and (raw[cut] & 0xC0) == 0x80:     # never split a UTF-8 character
            cut -= 1
        out.append(raw[:cut].decode('utf-8'))
        raw = raw[cut:]
    out.append(raw.decode('utf-8'))
    return '\r\n '.join(out)


def _utc(dt) -> str:
    return dt.astimezone(dt_tz.utc).strftime('%Y%m%dT%H%M%SZ')


def viewing_ics(appt) -> str:
    p = appt.property
    start = appt.scheduled_at
    end = start + timedelta(minutes=appt.duration_minutes or 60)
    title = f'Viewing: {p.title}' if p is not None else 'Property viewing'
    where = ', '.join(x for x in ((p.location if p else ''), (p.city if p else '')) if x)
    cancelled = appt.status in ('cancelled', 'no_show')
    changed = getattr(appt, 'updated_at', None) or timezone.now()
    host = (getattr(settings, 'FRONTEND_URL', '') or 'realtron').split('//')[-1].split('/')[0] or 'realtron'
    lines = [
        'BEGIN:VCALENDAR', 'VERSION:2.0', f'PRODID:{PRODID}', 'CALSCALE:GREGORIAN',
        f"METHOD:{'CANCEL' if cancelled else 'PUBLISH'}",
        'BEGIN:VEVENT',
        f'UID:viewing-{appt.pk}@{host}',
        f'DTSTAMP:{_utc(timezone.now())}',
        f'SEQUENCE:{int(changed.timestamp()) // 60 % 2_000_000_000}',
        f'DTSTART:{_utc(start)}', f'DTEND:{_utc(end)}',
        f'SUMMARY:{_esc(title)}',
        f'LOCATION:{_esc(where)}',
        f"DESCRIPTION:{_esc('Reference ' + (p.ref_no if p is not None and p.ref_no else str(appt.pk)))}",
        f"STATUS:{'CANCELLED' if cancelled else 'CONFIRMED'}",
    ]
    if not cancelled:
        lines += ['BEGIN:VALARM', 'ACTION:DISPLAY', f'DESCRIPTION:{_esc(title)}', 'TRIGGER:-PT1H', 'END:VALARM']
    lines += ['END:VEVENT', 'END:VCALENDAR']
    return '\r\n'.join(_fold(line) for line in lines) + '\r\n'
