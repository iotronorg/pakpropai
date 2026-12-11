"""
Listing copy in Arabic script (FBG-164): what ``listing_assistant.check_sentence`` needs to
read Arabic and Urdu sentences as strictly as English ones.

* :func:`plain`: digits, number words, scales and units in the form the shared number, price,
  size and room checks (``grounding``) read. What cannot be read stays a number the sources
  don't have, so the sentence is marked: when in doubt it is left out, never let through.
* :func:`vague_number`, :func:`unit_problem`, :data:`CLAIMS`, :func:`mentions`: the rest.

Text without Arabic letters is returned unchanged, so English checks are unaffected.
"""
from __future__ import annotations

import re
import unicodedata

_ARABIC = re.compile(r'[؀-ۿ]')
_AR = r'ء-يٮ-ۓۺ-ۿ'          # letters, not digits
_FOLD = str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا', 'ى': 'ي', 'ی': 'ي', 'ئ': 'ي', 'ؤ': 'و',
                       'ک': 'ك', 'ة': 'ه', 'ہ': 'ه', 'ھ': 'ه', 'ۃ': 'ه', 'ۂ': 'ه', 'ے': 'ي', 'ۓ': 'ي'})


def has_arabic(text: str) -> bool:
    return bool(_ARABIC.search(text or ''))


def _clean(text: str) -> str:
    """Without vowel marks, tatweel and invisible characters."""
    text = unicodedata.normalize('NFC', text or '')
    return ''.join(c for c in text if c != 'ـ' and not (unicodedata.category(c) == 'Mn' and '؀' <= c <= 'ۿ')
                   and unicodedata.category(c) != 'Cf')


def fold(text: str) -> str:
    """One spelling of the letters that Arabic and Urdu write in several ways."""
    return _clean(text).lower().translate(_FOLD)


# ── Numbers ───────────────────────────────────────────────────────────────────

def _table(**rows) -> dict[str, str]:
    return {fold(w): n.lstrip('n') for n, words in rows.items() for w in words.split()}


# Urdu "ایک" (one) is also "a", so it is left out.
_NUMBERS = _table(
    n0='صفر', n1='واحد واحدة', n2='دو اثنان اثنين اثنتان اثنتين', n3='تین ثلاثة ثلاث', n4='چار أربعة أربع',
    n5='پانچ خمسة خمس', n6='چھ چھے ستة ست', n7='سات سبعة سبع', n8='آٹھ ثمانية ثماني ثمان', n9='تسعة تسع',
    n10='دس عشرة عشر', n11='گیارہ', n12='بارہ', n15='پندرہ', n20='بیس عشرون عشرين', n25='پچیس',
    n30='تیس ثلاثون ثلاثين', n40='چالیس أربعون أربعين', n50='پچاس خمسون خمسين', n60='ساٹھ ستون ستين',
    n70='ستر سبعون سبعين', n80='اسی ثمانون ثمانين', n90='نوے تسعون تسعين', n100='مئة مائة', n200='مئتان مئتين')
del _NUMBERS[fold('اسی')]                    # also Urdu "this same"
_NINE, _NEW = fold('نو'), fold('تعمیر')       # "نو" is nine, but "نو تعمیر" is newly built
_DUALS = {fold(w): w2 for w, w2 in (
    ('غرفتي', '2 غرف'), ('غرفتان', '2 غرف'), ('غرفتين', '2 غرف'), ('حمامان', '2 حمام'), ('حمامين', '2 حمام'),
    ('سيارتان', '2 سيارات'), ('سيارتين', '2 سيارات'), ('طابقان', '2 طوابق'), ('طابقين', '2 طوابق'),
    ('موقفان', '2 مواقف'), ('موقفين', '2 مواقف'), ('صالتان', '2 صالات'), ('صالتين', '2 صالات'),
    ('شرفتان', '2 شرفات'), ('شرفتين', '2 شرفات'), ('دقيقتان', '2 دقائق'), ('دقيقتين', '2 دقائق'))}
_SCALES = {fold(w): s for w, s in (('مليون', 'million'), ('ملیون', 'million'), ('ملین', 'million'),
                                   ('ملايين', 'million'), ('مليار', 'billion'), ('بلین', 'billion'), ('ارب', 'billion'))}
_THOUSAND = {fold(w) for w in ('ألف', 'آلاف', 'ہزار')}
_VAGUE = re.compile(rf'(?<!\w)(?:{fold("ڈیڑھ|ڈھائی|ساڑھے|درجن")}\w*|{fold("سینکڑوں|سیکڑوں|عشرات|مئات|ہزاروں|لاکھوں|کروڑوں")})(?!\w)')
_SIZE_UNITS = (
    (re.compile(r'(?<=\d)\s*(?:متر(?:ا)?\s*مربع[اةه]?|مربع\s*میٹر|م\s?[2²])(?!\w)'), ' sqm '),
    (re.compile(r'(?<=\d)\s*(?:قدم(?:ا)?\s*مربع[اةه]?|مربع\s*فٹ|اسکوائر\s*فٹ|سکوائر\s*فٹ)(?!\w)'), ' sqft '),
    (re.compile(r'(?<=\d)\s*(?:مرل[ةهہ]|مرلے)(?!\w)'), ' marla '),
    (re.compile(r'(?<=\d)\s*[كک]نال(?!\w)'), ' kanal '))
# Other units: allowed only when the listing's own size is in them.
_UNITS = (('sqm|metre|meter', 'متر|میٹر'), ('sqft|feet', 'قدم|فٹ'), ('acre', 'ایکڑ|فدان'),
          ('guntha', 'گنٹھہ|گنٹہ'), ('cent', 'سینٹ'), ('sqyd', 'گز'), ('hectare', 'هكتار|ہیکٹر'), ('dunum', 'دونم'))
_UNITS = tuple((re.compile(unit), re.compile(rf'\d\s*(?:{fold(words)})(?!\w)')) for unit, words in _UNITS)


def _word(token: str) -> str | None:
    """The digits a number word stands for, also after Arabic "and"/"with" (و، ب)."""
    for t in (token, token[1:] if token[:1] in 'وب' else '', token[2:] if token[:2] == 'وب' else ''):
        if t in _NUMBERS:
            return _NUMBERS[t]
        if t in _DUALS:
            return _DUALS[t]
    return None


def plain(text: str) -> str:
    """Arabic or Urdu text with its numbers and units as digits and Latin units."""
    if not has_arabic(text):
        return text or ''
    from .grounding import _AR_NUM
    text = _clean(text).translate(_AR_NUM)
    for rx, unit in _SIZE_UNITS:                       # before letters and digits are parted ("م2")
        text = rx.sub(unit, text)
    text = re.sub(rf'(?<=[{_AR}])(?=\d)|(?<=\d)(?=[{_AR}])', ' ', text)
    parts, out = re.split(r'(\w+)', text), []
    for i, part in enumerate(parts):
        if i % 2 == 0:
            out.append(part)
            continue
        token, after = fold(part), fold(parts[i + 2]) if i + 2 < len(parts) else ''
        number = '9' if token == _NINE and not after.startswith(_NEW) else _word(token)
        before = ''.join(out).rstrip()
        if number:
            out.append(number)
        elif token in _SCALES and before[-1:].isdigit():
            out.append(_SCALES[token])
        elif token in _THOUSAND and (m := re.search(r'\d[\d,]*(?:\.\d+)?$', before)):
            value = float(m[0].replace(',', '')) * 1000
            out = [before[:m.start()], str(int(value)) if value.is_integer() else str(value)]
        else:
            out.append(part)
    text = ''.join(out)
    for rx, unit in _SIZE_UNITS:                       # again: "مئة متر مربع" has its digits now
        text = rx.sub(unit, text)
    return text


def vague_number(text: str) -> bool:
    """A quantity in words that cannot be compared ("one and a half", "dozens")."""
    return has_arabic(text) and bool(_VAGUE.search(fold(text)))


def unit_problem(text: str, facts: dict) -> bool:
    """A length or area in a unit the listing's size is not in. ``text`` is :func:`plain` text."""
    if not has_arabic(text):
        return False
    own, folded = f'{facts.get("size", "")} {facts.get("plot_size", "")}'.lower(), fold(text)
    return any(rx.search(folded) and not unit.search(own) for unit, rx in _UNITS)


# ── Claims ────────────────────────────────────────────────────────────────────

def _claim(*words: str):
    """Whole words, after the Arabic one-letter words and article that are written joined."""
    return re.compile(rf'(?<!\w)[وف]?[بكل]?(?:ال|ل)?(?:{fold("|".join(words))})(?!\w)')


CLAIMS = {
    'superlative': _claim(
        'أفضل|أحسن|أجمل|أرخص|أروع|أرقى|أفخم|أنسب|الأكثر|مثالي[ةه]?|مثاليا|استثنائي[ةه]?|حلم|أحلام[كم]*|صفقة|لقطة',
        r'لا\s*مثيل|لا\s*يضاهى|لا\s*تضاهى|لا\s*يقارن|لا\s*تفوت\w*|لا\s*يعوض|فرصة\s*العمر|فريد[ةه]?\s*من\s*نوع\w*',
        r'عالمي[ةه]?\s*المستوى|مستوى\s*عالمي|رقم\s*(?:واحد|1)',
        r'\w*ترین|سب\s*سے|مثالی|لاجواب|بے\s*مثال|بے\s*نظیر|خوابوں|خواب\s*کا|نمبر\s*(?:ون|1)|عالمی\s*معیار',
        r'(?:سنہری|نایاب)\s*موقع|سستا\s*سودا'),
    'school': _claim(
        'مدرس[ةه]|مدرستين|مدارس|جامع[ةه]|جامعات|كلي[ةه]|كليات|حضان[ةه]|حضانات|روض[ةه]|رياض\\s*الأطفال|تعليمي[ةه]?',
        r'ا?سکول\w*|کالج\w*|یونیورسٹی\w*|یونیورسٹیوں|مدرسے|درسگاہ\w*|جامعات|نرسری|تعلیمی'),
    'safety': _claim(
        r'آمن[ةه]?|آمنا|أمان|أمن|أكثر\s*أمانا|سلام[ةه]|جريم[ةه]|جرائم|إجرام|حي\s*هادئ|منطق[ةه]\s*هادئ[ةه]',
        r'محفوظ\w*|تحفظ|حفاظت|پر\s*امن|پرامن|جرم|جرائم'),
    'investment': _claim(
        r'استثمار\w*|مستثمر\w*|يستثمر\w*|عائد\w*|عوائد\w*|ربح\w*|أرباح\w*|مربح\w*|مضمون\w*|ضمان\w*|دخل\s*إيجاري',
        r'(?:سوف\s*|س)(?:ترتفع|يرتفع|تزيد|يزيد|تزداد|يزداد|يتضاعف|تتضاعف|ينمو|تنمو)|ارتفاع\s*(?:في\s*)?(?:ال)?(?:قيم|سعر|أسعار)\w*',
        r'نمو\s*(?:رأس|في|القيم)\w*|زيادة\s*(?:في\s*)?(?:ال)?قيم\w*|تتضاعف|يتضاعف',
        r'سرمای[ہا]\w*|انویسٹ\w*|منافع|نفع|ریٹرن\w*|آمدنی|ضمانت|گارنٹی|گارنٹیڈ|یقینی\s*منافع',
        r'قیمت\w*\s+(?:\w+\s+){0,3}(?:بڑھ\w*|اضاف\w*|دگنی|دوگنی)|قدر\s*میں\s*اضاف\w*'),
}


# ── Amenities ─────────────────────────────────────────────────────────────────

# The taxonomy has English and Urdu labels; these are the words Arabic copy uses, and more Urdu ones.
AMENITY_WORDS = {
    'wheelchair_access': 'كراسي متحركة|كرسي متحرك|الكراسي المتحركة', 'lift': 'مصعد|مصاعد|ایلیویٹر',
    'covered_parking': 'موقف مغطى|مواقف مغطاة|مواقف سيارات مغطاة|موقف سيارات مغطى', 'gym': 'نادي رياضي|صالة رياضية|جيم|جمنازیم',
    'swimming_pool': 'مسبح|مسابح|حوض سباحة|حمام سباحة|بركة سباحة|سویمنگ پول', 'concierge': 'كونسيرج|خدمة الاستقبال',
    'intercom': 'إنتركم|انتركوم', 'park': 'حديقة عامة|منتزه', 'kids_play_area': 'منطقة ألعاب|ملعب أطفال|ألعاب أطفال|پلے ایریا',
    'community_mosque': 'مسجد|مساجد', 'air_conditioning': 'تكييف|مكيف|مكيفات|مكيفة|اے سی', 'central_heating': 'تدفئة مركزية|تدفئة',
    'fitted_kitchen': 'مطبخ مجهز|مطبخ راكب', 'built_in_wardrobes': 'خزائن مدمجة|خزائن حائط|دواليب مدمجة',
    'drawing_room': 'صالة استقبال', 'dining_room': 'غرفة طعام|غرفة الطعام|غرفة سفرة', 'study_room': 'غرفة مكتب|غرفة دراسة',
    'store_room': 'غرفة تخزين|مخزن|مستودع', 'laundry_room': 'غرفة غسيل|غرفة الغسيل', 'servant_quarters': 'ملحق خدم|سرونٹ کوارٹرز',
    'maids_room': 'غرفة خادمة|غرفة الخادمة|غرفة خدم', 'basement': 'قبو|سرداب|بيسمنت|بیسمنٹ', 'balcony': 'شرفة|شرفات|بلكونة|بلكون|بالکنی',
    'terrace': 'تراس|روف', 'garden': 'حديقة|حدائق|باغ|باغیچہ|لون', 'private_pool': 'مسبح خاص|حوض سباحة خاص|پرائیویٹ پول',
    'security_guard': 'حارس|حراسة|حراسة أمنية|سیکیورٹی', 'cctv': 'كاميرات مراقبة|کیمرے', 'gated_community': 'مجمع مسور|مجمع سكني مغلق|گیٹڈ',
    'fire_alarm': 'إنذار حريق|جهاز إنذار', 'backup_generator': 'مولد كهرباء|مولد احتياطي|جنریٹر',
    'solar_panels': 'ألواح شمسية|طاقة شمسية|سولر', 'gas_connection': 'غاز مركزي|توصيل غاز|گیس', 'water_tank': 'خزان مياه|خزان ماء',
    'broadband': 'إنترنت|انترنت|انٹرنیٹ',
}


def _variants(token: str) -> set[str]:
    """The word, and without the joined Arabic conjunction, preposition and article."""
    out = {token}
    for conj in ('', 'و', 'ف'):
        for prep in ('', 'ب', 'ك', 'ل'):
            for art in ('', 'ال', 'ل'):
                prefix = conj + prep + art
                if prefix and token.startswith(prefix) and len(token) - len(prefix) >= 2:
                    out.add(token[len(prefix):])
    return out


def _tokens(text: str) -> list[set[str]]:
    return [_variants(t) for t in re.findall(r'\w+', fold(text))]


def mentions(text: str, terms) -> bool:
    """Whether Arabic or Urdu ``text`` names one of ``terms``."""
    if not has_arabic(text):
        return False
    words = _tokens(text)
    for term in terms:
        want = re.findall(r'\w+', fold(term))
        if want and any(all(w in words[i + k] or w.removeprefix('ال') in words[i + k] for k, w in enumerate(want))
                        for i in range(len(words) - len(want) + 1)):
            return True
    return False


def amenity_terms() -> dict[str, list[str]]:
    """key → Arabic and Urdu words for the active amenities."""
    from django.core.cache import cache
    from apps.properties.models import Amenity
    terms = cache.get('ai:copy:amenities')
    if terms is None:
        terms = {}
        for key, labels in Amenity.objects.filter(is_active=True).values_list('key', 'labels'):
            words = set(filter(None, AMENITY_WORDS.get(key, '').split('|')))
            words |= {str(v) for lang, v in (labels or {}).items() if lang in ('ur', 'ar') and v}
            terms[key] = sorted(words)
        cache.set('ai:copy:amenities', terms, 600)
    return terms
