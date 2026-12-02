"""
STOP / START on WhatsApp (FBG-043). STOP (in English, Roman Urdu, Urdu or Arabic) pauses
saved-search alerts and marketing for the person (campaigns skip them); START resumes alerts.
Marketing stays off until the person opts in again from their preferences (explicit consent).
Replies inside the 24 h window are still allowed: the person can keep chatting.
"""
from __future__ import annotations

from django.utils import timezone

STOP_WORDS = {'stop', 'stop all', 'unsubscribe', 'opt out', 'optout', 'band karo', 'band kar do', 'bnd karo',
              'بند', 'بند کریں', 'بند کرو', 'إيقاف', 'ايقاف', 'توقف', 'الغاء الاشتراك', 'إلغاء الاشتراك'}
START_WORDS = {'start', 'resume', 'unstop', 'shuru', 'shuru karo', 'شروع', 'شروع کریں', 'ابدأ', 'استئناف'}

REPLIES = {
    'stop': {'en': "You won't get alerts or offers from us any more. Send START to turn alerts back on. "
                   "You can still message us here any time.",
             'ur': 'Ab aap ko alerts ya offers nahi bheje jayenge. Dobara shuru karne ke liye START bhejein.',
             'ar': 'لن تصلك تنبيهات أو عروض بعد الآن. أرسل START لإعادة تشغيل التنبيهات.'},
    'start': {'en': 'Alerts are back on. Send STOP any time to pause them.',
              'ur': 'Alerts dobara shuru ho gaye. Rokne ke liye kabhi bhi STOP bhejein.',
              'ar': 'تمت إعادة تشغيل التنبيهات. أرسل STOP في أي وقت لإيقافها.'},
}


def keyword(text: str) -> str | None:
    words = ' '.join((text or '').strip().lower().strip('.!؟?').split())
    if words in STOP_WORDS:
        return 'stop'
    if words in START_WORDS:
        return 'start'
    return None


def reply(kind: str, market: str | None) -> str:
    from apps.markets.greetings import languages
    other = next((lang for lang in languages(market) if lang != 'en' and lang in REPLIES[kind]), None)
    texts = REPLIES[kind]
    return texts['en'] + (f"\n\n{texts[other]}" if other else '')


def apply(session, user, kind: str) -> None:
    from apps.notifications.models import UserNotificationPreference
    prefs, _ = UserNotificationPreference.objects.get_or_create(user=user)
    if kind == 'stop':
        session.opted_out_at = timezone.now()
        prefs.marketing = False
        prefs.saved_searches = False
    else:
        session.opted_out_at = None
        prefs.saved_searches = True
    session.save(update_fields=['opted_out_at'])
    prefs.save(update_fields=['marketing', 'saved_searches'])
    from apps.core.audit import safe_record
    safe_record(f'whatsapp.opt_{"out" if kind == "stop" else "in"}', category='privacy', actor=user,
                organization=session.organization, target=session, meta={'via': 'whatsapp_keyword'})


def opted_out_users():
    """Users who sent STOP on any WhatsApp number (campaign audiences exclude them)."""
    from .models import WhatsAppSession
    return WhatsAppSession.objects.filter(opted_out_at__isnull=False, user__isnull=False).values('user_id')
