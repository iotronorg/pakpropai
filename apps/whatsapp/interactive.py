"""
Inbound interactive replies (FBG-012). Meta sends a tapped reply button as
``{type: interactive, interactive: {type: button_reply, button_reply: {id, title}}}``, a list
choice as ``list_reply`` and a template quick reply as ``{type: button, button: {text, payload}}``.
They are read as the text the person chose, so the AI service and its pending confirmations
(``yes``/``no``) work unchanged. Ids ``yes``/``confirm``/``no``/``cancel`` map to those words.
"""
from __future__ import annotations

ID_WORDS = {'yes': 'yes', 'confirm': 'yes', 'ok': 'yes', 'no': 'no', 'cancel': 'no'}


def as_text(message: dict) -> dict:
    kind = message.get('type')
    reply = None
    if kind == 'interactive':
        inner = message.get('interactive') or {}
        reply = inner.get('button_reply') or inner.get('list_reply') or {}
        text = ID_WORDS.get(str(reply.get('id', '')).lower()) or reply.get('title') or reply.get('id') or ''
    elif kind == 'button':
        inner = message.get('button') or {}
        reply = inner
        text = ID_WORDS.get(str(inner.get('payload', '')).lower()) or inner.get('text') or inner.get('payload') or ''
    else:
        return message
    out = {**message, 'type': 'text', 'text': {'body': str(text)[:1000]}, '_interactive': reply}
    return out
