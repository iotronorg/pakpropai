"""
First WhatsApp message per market and language, with the AI disclosure (FBG-042).

``{org}`` is the organization's name (the platform's name on the shared number). An
organization's own ``OrgWhatsAppConfig.localized_greeting`` replaces the opening line.
"""
from __future__ import annotations

PLATFORM_NAME = 'RealTron AI'

OPENING = {
    'en': "Hello! Welcome to *{org}* 🏠\nI'm an AI assistant: I answer instantly, and a person from the team "
          "takes over whenever you ask for one.",
    'ur': "Assalam-o-Alaikum! *{org}* mein khush aamdeed 🏠\nMain AI assistant hoon: foran jawab deta hoon, "
          "aur jab aap kahein team ka koi fard baat karega.",
    'ar': "مرحباً بك في *{org}* 🏠\nأنا مساعد ذكاء اصطناعي: أجيب فوراً، ويتولى أحد أعضاء الفريق المحادثة متى طلبت ذلك.",
}
CLOSING = {
    'en': 'What would you like to do?',
    'ur': 'Aap kya karna chahenge? English ya Urdu mein likhein.',
    'ar': 'كيف يمكنني مساعدتك؟ اكتب بالعربية أو الإنجليزية.',
}
# Languages per market, first = the second language shown after English.
MARKET_LANGUAGES = {'PK': ('en', 'ur'), 'AE': ('en', 'ar'), 'GB': ('en',), 'US': ('en',), 'CA': ('en',)}


def languages(market: str | None, preferred: str | None = None) -> tuple[str, ...]:
    langs = MARKET_LANGUAGES.get((market or 'PK').upper(), ('en',))
    if preferred in langs:
        return (preferred,) + tuple(x for x in langs if x != preferred)
    return langs


def greeting(market: str | None, org_name: str | None = None, *, preferred: str | None = None,
             custom: str = '', features: str = '') -> str:
    name = org_name or PLATFORM_NAME
    langs = languages(market, preferred)
    first = langs[0]
    opening = custom.strip() if custom and custom.strip() else OPENING[first].format(org=name)
    parts = [opening]
    if features:
        parts.append(features)
    parts.append(CLOSING[first])
    if not custom and len(langs) > 1:
        parts.append(OPENING[langs[1]].format(org=name))
    return '\n\n'.join(parts)
