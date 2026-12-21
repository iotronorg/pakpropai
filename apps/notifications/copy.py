"""
Notification texts in the recipient's language (UX-AUD-020, 029, 037, 071).

The language is the one the person chose in their account (``User.locale``); someone who chose none
reads English, as before. A text missing in a language falls back to English.
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

LANGUAGES = ('en', 'ar', 'ur')

TEXTS = {
    'viewing.confirmed': {
        'en': ('Viewing confirmed', 'Your viewing of {what} on {when} is confirmed.'),
        'ar': ('تم تأكيد المعاينة', 'تم تأكيد معاينتك لـ{what} في {when}.'),
        'ur': ('وزٹ کی تصدیق ہو گئی', '{what} کا آپ کا وزٹ {when} کو طے ہے۔'),
    },
    'viewing.cancelled': {
        'en': ('Viewing cancelled', 'Your viewing of {what} on {when} was cancelled.'),
        'ar': ('أُلغيت المعاينة', 'أُلغيت معاينتك لـ{what} في {when}.'),
        'ur': ('وزٹ منسوخ ہو گیا', '{what} کا آپ کا وزٹ جو {when} کو تھا منسوخ ہو گیا۔'),
    },
    'viewing.rescheduled': {
        'en': ('Viewing moved', 'Your viewing of {what} was moved to {when}.'),
        'ar': ('تغيّر موعد المعاينة', 'نُقلت معاينتك لـ{what} إلى {when}.'),
        'ur': ('وزٹ کا وقت بدل گیا', '{what} کا آپ کا وزٹ اب {when} کو ہے۔'),
    },
    'viewing.unnamed': {'en': 'the property', 'ar': 'العقار', 'ur': 'پراپرٹی'},
    'listing.approved': {
        'en': ('Listing review', 'Your listing {what} is now public.'),
        'ar': ('مراجعة الإعلان', 'إعلانك {what} منشور الآن.'),
        'ur': ('لسٹنگ کا جائزہ', 'آپ کی لسٹنگ {what} اب شائع ہے۔'),
    },
    'listing.rejected': {
        'en': ('Listing review', 'Your listing {what} was returned to you. Please correct it and submit it again.'),
        'ar': ('مراجعة الإعلان', 'أُعيد إعلانك {what} إليك. يُرجى تصحيحه وإرساله مجدداً.'),
        'ur': ('لسٹنگ کا جائزہ', 'آپ کی لسٹنگ {what} آپ کو واپس کر دی گئی۔ درست کر کے دوبارہ بھیجیں۔'),
    },
    'listing.suspended': {
        'en': ('Listing review', 'Your listing {what} was taken down. You can appeal once.'),
        'ar': ('مراجعة الإعلان', 'أُزيل إعلانك {what}. يمكنك الطعن مرة واحدة.'),
        'ur': ('لسٹنگ کا جائزہ', 'آپ کی لسٹنگ {what} ہٹا دی گئی۔ آپ ایک بار اپیل کر سکتے ہیں۔'),
    },
    'listing.dismissed': {
        'en': ('Listing review', 'Your listing {what} stays as it is.'),
        'ar': ('مراجعة الإعلان', 'يبقى إعلانك {what} كما هو.'),
        'ur': ('لسٹنگ کا جائزہ', 'آپ کی لسٹنگ {what} جوں کی توں رہے گی۔'),
    },
    'listing.reason': {'en': 'Reason: {reason}.', 'ar': 'السبب: {reason}.', 'ur': 'وجہ: {reason}۔'},
    'moderation.overdue': {
        'en': ('Moderation overdue', 'Past the review deadline: {n}.'),
        'ar': ('مراجعات متأخرة', 'تجاوز موعد المراجعة: {n}.'),
        'ur': ('جائزے میں تاخیر', 'جائزے کا وقت گزر چکا: {n}۔'),
    },
    'team.invite': {
        'en': '{org} has invited you to join their team as {role}. Accept or decline here: {link} '
              'The invitation expires on {expires}.',
        'ar': 'دعتك {org} للانضمام إلى فريقها بصفة {role}. اقبل الدعوة أو ارفضها هنا: {link} '
              'تنتهي الدعوة في {expires}.',
        'ur': '{org} نے آپ کو اپنی ٹیم میں بطور {role} شامل ہونے کی دعوت دی ہے۔ یہاں قبول یا رد کریں: {link} '
              'دعوت {expires} کو ختم ہو جائے گی۔',
    },
}

# Choice labels, worded as in the web app (its messages/ar.json and ur.json). English uses the model's label.
REASONS = {
    'ar': {'incomplete': 'ناقص أو غير واضح', 'misleading': 'مضلل أو معلومات خاطئة', 'price': 'سعر غير واقعي',
           'duplicate': 'إعلان مكرر', 'prohibited': 'محتوى محظور', 'fraud': 'اشتباه احتيال',
           'unavailable': 'لم يعد متاحاً', 'other': 'أخرى'},
    'ur': {'incomplete': 'نامکمل یا غیر واضح', 'misleading': 'گمراہ کن یا غلط حقائق', 'price': 'غیر حقیقی قیمت',
           'duplicate': 'نقل شدہ لسٹنگ', 'prohibited': 'ممنوعہ مواد', 'fraud': 'مشتبہ فراڈ',
           'unavailable': 'اب دستیاب نہیں', 'other': 'دیگر'},
}
ROLES = {
    'ar': {'owner': 'المالك', 'org_admin': 'مسؤول', 'team_manager': 'مدير فريق', 'sales_manager': 'مدير مبيعات',
           'crm_operator': 'مشغّل CRM', 'agent': 'وكيل', 'freelance_agent': 'وكيل مستقل', 'viewer': 'مشاهد'},
    'ur': {'owner': 'مالک', 'org_admin': 'ایڈمن', 'team_manager': 'ٹیم مینیجر', 'sales_manager': 'سیلز مینیجر',
           'crm_operator': 'CRM آپریٹر', 'agent': 'ایجنٹ', 'freelance_agent': 'فری لانس ایجنٹ', 'viewer': 'ناظر'},
}


def language(user) -> str:
    lang = (getattr(user, 'locale', '') or '').lower().replace('_', '-').split('-')[0]
    return lang if lang in LANGUAGES else 'en'


def text(user, key: str, **values):
    """The text (or the (title, message) pair) of ``key`` in the person's language, filled in."""
    entry = TEXTS[key]
    found = entry.get(language(user), entry['en'])
    if isinstance(found, tuple):
        return found[0], found[1].format(**values)
    return found.format(**values)


def label(user, table: dict, code: str, english: str) -> str:
    return table.get(language(user), {}).get(code, english)


def when(user, start: datetime, tz: ZoneInfo) -> str:
    """Local date and time with the day and month in the person's language."""
    from django.utils.formats import date_format
    from django.utils.translation import override
    with override(language(user)):
        return f"{date_format(start.astimezone(tz), 'D j M Y, H:i')} ({tz.key})"
