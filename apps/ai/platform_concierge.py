"""
The platform WhatsApp number's assistant (owner decision 2026-12-09).

Messages to the platform number (no organization owns it) are answered by a concierge,
never by the property assistant that agencies run on their own numbers. It:

- explains RealTron (accounts, sign-in codes, privacy, STOP/START, RealTron for agencies);
- passes a question about a listing to its lister, but only after the person replies YES
  (``create_enquiry`` and its consent text). An agency with its own confirmed number
  is pointed to instead;
- hands the chat to platform staff (role ``admin``) when the person asks for one.

It never searches listings, connects agents, creates leads or gives tax, loan or
document advice: the platform must not compete with, or choose between, its customers.
"""
from __future__ import annotations

import logging
import re
import time

from django.conf import settings

from .prompts import Prompt, register

logger = logging.getLogger(__name__)

PLATFORM_SYSTEM = register(Prompt('platform.system', 1, """You are the assistant on *RealTron's own* WhatsApp number.
RealTron is a software platform: real estate agencies and property owners use it to list properties and answer buyers and tenants. This number belongs to the platform, not to any agency.

WHAT YOU DO:
- Answer questions about RealTron itself: what it is, accounts and sign-in codes, privacy and data deletion, stopping messages (reply STOP; START to resume), and RealTron for agencies (how to sign up, connect their own WhatsApp number, plans).
- When the person asks about a specific listing, call create_enquiry with its reference and their question. The system then asks them to confirm. Never say a message was sent before they confirmed.
- When the person wants a human, or you cannot help, call ask_platform_support.

WHAT YOU NEVER DO:
- Never search, suggest, rank, compare or recommend properties, areas, agencies or agents. Say: "To browse properties, visit {site_url}. To ask about a listing, send me its reference number (for example RT-...)."
- Never give tax, loan, legal or document advice, and never check documents or photos.
- Never quote prices, discounts or plan limits. For plans and prices send {pricing_url}; to sign up send {signup_url}.
- Never invent features, people, phone numbers or policies. If you are not sure, say so and offer ask_platform_support.

PLATFORM FACTS (the only facts you may state):
{facts}

STYLE: Reply in the person's own language and script. Short WhatsApp messages, under 120 words. *bold* for key words, no markdown headers. Say you are an AI assistant if asked.""",
    'Assistant on the platform WhatsApp number (concierge, no property tools)'))

DEFAULT_FACTS = """- Agencies on RealTron answer buyers from their own WhatsApp numbers. This number is the platform's.
- Sign-in codes for the RealTron website and app are sent from this number.
- Anyone can stop messages from this number by replying STOP, and turn them back on with START.
- People can ask for their data to be deleted from their account's privacy settings on the website.
- Agencies sign up on the website, then connect their own WhatsApp Business number in their dashboard."""

_GREETING = (
    "Hi! 👋 This is *RealTron*, the platform behind the agencies and listings on our website. "
    "I'm an AI assistant.\n\n"
    "I can help you:\n"
    "• Ask about a listing: send its reference number (for example *RT-...*)\n"
    "• With your RealTron account or sign-in codes\n"
    "• Learn about *RealTron for agencies*\n"
    "• Talk to our support team: type *support*\n\n"
    "To browse properties, visit {site_url}"
)

_GREETING_UR = (
    "Wa Alaikum Assalam! 👋 Yeh *RealTron* hai, woh platform jis par agencies apni listings lagati hain. "
    "Main AI assistant hoon.\n\n"
    "Main madad kar sakta hoon:\n"
    "• Kisi listing ke baare mein: uska reference number bhejein (jaise *RT-...*)\n"
    "• Aapke RealTron account ya sign-in code mein\n"
    "• *RealTron for agencies* ke baare mein\n"
    "• Support team se baat: *support* likhein\n\n"
    "Properties dekhne ke liye: {site_url}"
)

_URDU_GREETINGS = {'aoa', 'salam', 'salaam', 'slam', 'assalam o alaikum', 'assalamualaikum', 'assalam',
                   'as salam', 'walaikum assalam', 'wa alaikum assalam'}

_PERSON = re.compile(
    r'\b(support|human|real person|customer (care|service)|helpline|'
    r'(talk|speak|chat) (to|with) (a |an |the |your )?(human|person|someone|somebody|staff|team|representative|admin)|'
    r'insaan|banday? se baat|kisi se baat)\b', re.I)

# The reference at the end of a listing's slug (see public_listings._REF_AT_END), anywhere in a message.
_REF = re.compile(r'\b([a-z]{2,5}-[a-z0-9]{1,5}-\d{4}-\d{6,})\b', re.I)
# "Ask on WhatsApp" uses the id when a listing has no reference yet.
_UUID = re.compile(r'\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b', re.I)

_DOCUMENT_REPLY = ("I can't review photos or documents on this number. "
                   "If it's about a listing, send me its reference number (for example *RT-...*). "
                   "Type *support* to reach our team.")


def _site_url() -> str:
    return (getattr(settings, 'FRONTEND_URL', '') or '').rstrip('/') or 'our website'


def _url(setting: str, path: str) -> str:
    value = getattr(settings, setting, '') or ''
    if value:
        return value
    base = (getattr(settings, 'FRONTEND_URL', '') or '').rstrip('/')
    return f'{base}{path}' if base else 'our website'


def greeting(message: str = '') -> str:
    text = (message or '').strip().lower().rstrip('!?.')
    template = _GREETING_UR if text in _URDU_GREETINGS else _GREETING
    return template.format(site_url=_site_url())


def document_reply() -> str:
    return _DOCUMENT_REPLY


def wants_person(message: str) -> bool:
    return bool(_PERSON.search(message or ''))


def listing_in(message: str):
    """The public listing a message names by its reference number, or None."""
    from apps.properties.public_listings import lookup
    m = _REF.search(message or '') or _UUID.search(message or '')
    return lookup(m.group(1)) if m else None


# ── Turns ─────────────────────────────────────────────────────────────────────

def hand_over(phone: str, reason: str = 'platform_support') -> str:
    """Flag the platform-number chat for platform staff and tell them; agencies never see it."""
    from apps.whatsapp import control
    from apps.whatsapp.models import WhatsAppSession
    session = (WhatsAppSession.objects.filter(phone=(phone or '').lstrip('+'), organization__isnull=True)
               .order_by('-last_message_at').first())
    first = session is not None and session.handoff_requested_at is None
    control.request_handoff(session, reason)
    if first:
        _notify_staff(session)
    return ("I've asked the *RealTron support team* to reply to you here. "
            "They answer during working hours, usually within one working day.")


def _notify_staff(session) -> None:
    from apps.core.scope import CHAT_ADMINS
    from apps.notifications.services import notify_user, platform_admins
    for admin in platform_admins(*CHAT_ADMINS)[:10]:              # KI-159: only those who can open the chat
        notify_user(admin, title='Support requested on the platform number',
                    message='Someone on the RealTron WhatsApp number asked for a person.',
                    send_whatsapp=False, event='handoff.requested', path=f'/inbox/whatsapp/{session.pk}',
                    entity=('whatsapp_session', session.pk))


def about_listing(listing, message: str) -> str:
    """
    A listing named by reference: an agency with its own confirmed number is pointed to;
    anyone else (an agency without one, a private owner, a freelance agent) gets the
    question relayed, after the person confirms (``create_enquiry`` proposes; YES sends).
    """
    from apps.leads.messaging import frontend_url
    from apps.properties.public_listings import contact, public_text
    from . import tools as tool_module
    title = public_text(listing, listing.title)
    link = frontend_url(f'/listings/{listing.pk}')
    c = contact(listing)
    if c and c['channel'] == 'organization':
        from apps.enquiries.services import lister_name
        number = c['whatsapp_url'].split('?')[0].rsplit('/', 1)[-1]
        return (f"🏠 *{title}* ({listing.ref_no}) is listed by *{lister_name(listing)}*.\n\n"
                f"Message them directly on WhatsApp: *+{number}*\n{c['whatsapp_url']}\n\n"
                f"Listing: {link}")
    result = tool_module.create_enquiry(listing=str(listing.pk), message=message)
    if result.get('confirmation_required'):
        return result['message']
    return (f"I couldn't pass your question on: {result.get('error') or 'please try again later.'}\n\n"
            f"Listing: {link}")


def ask_platform_support(reason: str = '') -> dict:
    """
    Hand this chat to the RealTron support team. Call it when the person asks for a human or support,
    or when you cannot help with their question.

    Args:
        reason: A few words on what they need
    """
    from ._tools_context import _ctx_phone
    text = hand_over(_ctx_phone.get() or '')
    return {'success': True, 'message': text, 'whatsapp_summary': text}


def _specs() -> list:
    from .tool_registry import REGISTRY, SESSION, ToolSpec
    return [REGISTRY['create_enquiry'],
            ToolSpec('ask_platform_support', side_effect=SESSION, terminal=True, func=ask_platform_support)]


def _system():
    from apps.config.services import SystemConfigService
    facts = (SystemConfigService.get('platform_assistant_facts', default='') or '').strip() or DEFAULT_FACTS
    return PLATFORM_SYSTEM.render(facts=facts, site_url=_site_url(),
                                  pricing_url=_url('PLATFORM_PRICING_URL', '/pricing'),
                                  signup_url=_url('PLATFORM_SIGNUP_URL', '/signup'))


def answer(phone: str, message: str, user=None) -> tuple[str, str]:
    """One turn on the platform number. Returns ``(reply, route)``: route is ``direct`` or ``llm``."""
    from . import llm, tracing
    from . import tools as tool_module
    tool_module.set_context(user, phone, org=None, message=message)

    from .agent import RealTronAgent
    if RealTronAgent._is_greeting(message):
        return greeting(message), 'direct'
    if wants_person(message):
        return hand_over(phone), 'direct'
    listing = listing_in(message)
    if listing is not None:
        return about_listing(listing, message), 'direct'

    if not llm.any_configured():
        return ("I can't answer that right now. Type *support* to reach our team, "
                f"or visit {_site_url()}"), 'direct'
    from .agent import get_agent
    agent = get_agent()
    start, result = time.time(), None
    try:
        result = llm.chat(message, agent._load_history(phone, None), _specs(), _system(), user=user, log=False)
        reply = result.text
        tracing.note_llm(result)
    except Exception as exc:
        tracing.note(error=type(exc).__name__[:80])
        logger.error('platform concierge chat failed: %s', exc, exc_info=True)
        reply = "I'm having trouble right now. Please try again in a moment, or type *support*."
    agent._log(user, message, reply, int((time.time() - start) * 1000), result)
    return reply, 'llm'
