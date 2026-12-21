from __future__ import annotations
from dataclasses import dataclass, field


@dataclass(frozen=True)
class MarketConfig:
    country:       str
    currency:      str
    currency_sym:  str
    size_unit:     str    # 'marla' | 'sqft' | 'sqm'
    sqft_per_unit: float  # sqft per primary size unit
    language:      str    # BCP-47 primary language tag
    tax_system:    str    # human-readable label for LLM context
    price_fmt:     str    # how locals express prices
    extra:         dict   = field(default_factory=dict)
    timezone:      str    = 'UTC'   # IANA; per-market local time (ADR-019)
    extra_languages: tuple = ()     # further languages served (AE: Arabic, T-5016)
    name:          str    = ''
    rent_period:   str    = 'month'   # how rents are quoted to consumers: 'month' | 'year' (T-5015)


MARKET_REGISTRY: dict[str, MarketConfig] = {
    'PK': MarketConfig(
        country='PK', currency='PKR', currency_sym='₨',
        size_unit='marla', sqft_per_unit=272.25,
        language='ur',
        tax_system='Pakistan FBR (advance tax 236C/236K, CGT, provincial stamp duty)',
        price_fmt='crore / lakh  (1 crore = PKR 10,000,000 ; 1 lakh = PKR 100,000)',
        timezone='Asia/Karachi', name='Pakistan',
    ),
    'AE': MarketConfig(
        country='AE', currency='AED', currency_sym='د.إ', rent_period='year',
        size_unit='sqft', sqft_per_unit=1.0,
        language='en', extra_languages=('ar',),
        tax_system='UAE — no income tax; 4% DLD Transfer Fee on purchase',
        price_fmt='million / thousand AED',
        timezone='Asia/Dubai', name='United Arab Emirates',
    ),
    'GB': MarketConfig(
        country='GB', currency='GBP', currency_sym='£',
        size_unit='sqft', sqft_per_unit=1.0,
        language='en',
        tax_system='UK — SDLT on purchase, CGT 18%/24% on gains, annual Council Tax',
        price_fmt='thousands / millions GBP',
        timezone='Europe/London', name='United Kingdom',
    ),
    'US': MarketConfig(
        country='US', currency='USD', currency_sym='$',
        size_unit='sqft', sqft_per_unit=1.0,
        language='en',
        tax_system='US — annual county-level Property Tax (~1-2% of value), federal CGT on sale',
        price_fmt='thousands / millions USD',
        timezone='America/New_York', name='United States',
    ),
    'CA': MarketConfig(
        country='CA', currency='CAD', currency_sym='$',
        size_unit='sqft', sqft_per_unit=1.0,
        language='en',
        tax_system='Canada — Land Transfer Tax on purchase, combined Federal/Provincial CGT',
        price_fmt='thousands / millions CAD',
        timezone='America/Toronto', name='Canada',
    ),
}

_DEFAULT_COUNTRY = 'PK'


def get_market_config(country: str) -> MarketConfig:
    """Return config for country (ISO 3166-1 alpha-2). Falls back to PK."""
    return MARKET_REGISTRY.get(country.upper(), MARKET_REGISTRY[_DEFAULT_COUNTRY])


def register_market(config: MarketConfig) -> None:
    """Programmatically add a new market without touching this file."""
    MARKET_REGISTRY[config.country.upper()] = config


def get_doc_keywords(country: str = 'PK') -> dict[str, str]:
    """Return keyword → doc_type slug map for the given country."""
    from apps.markets.pk.document_types import DOC_KEYWORDS as _PK
    from apps.markets.ae.document_types import DOC_KEYWORDS as _AE
    from apps.markets.gb.document_types import DOC_KEYWORDS as _GB
    from apps.markets.us.document_types import DOC_KEYWORDS as _US
    from apps.markets.ca.document_types import DOC_KEYWORDS as _CA
    return {'PK': _PK, 'AE': _AE, 'GB': _GB, 'US': _US, 'CA': _CA}.get(country.upper(), _PK)


def get_doc_type_labels(country: str = 'PK') -> dict[str, str]:
    """Return doc_type slug → display label map for the given country."""
    from apps.markets.pk.document_types import DOC_TYPE_LABELS as _PK
    from apps.markets.ae.document_types import DOC_TYPE_LABELS as _AE
    from apps.markets.gb.document_types import DOC_TYPE_LABELS as _GB
    from apps.markets.us.document_types import DOC_TYPE_LABELS as _US
    from apps.markets.ca.document_types import DOC_TYPE_LABELS as _CA
    return {'PK': _PK, 'AE': _AE, 'GB': _GB, 'US': _US, 'CA': _CA}.get(country.upper(), _PK)


def get_financing_calculator(country: str):
    """Return the financing calculator for the given ISO 3166-1 country code.

    Returns None for unsupported markets (caller should fall back to LLM).
    """
    country = country.upper()
    if country == 'PK':
        from apps.markets.pk.financing import PakistanCalculator
        return PakistanCalculator
    if country == 'AE':
        from apps.markets.ae.financing import UAECalculator
        return UAECalculator
    if country == 'GB':
        from apps.markets.gb.financing import GBCalculator
        return GBCalculator
    if country == 'US':
        from apps.markets.us.financing import USCalculator
        return USCalculator
    if country == 'CA':
        from apps.markets.ca.financing import CACalculator
        return CACalculator
    return None


def get_tax_calculator(country: str):
    """Return a PakistanFBRCalculator for PK; BaseTaxCalculator(supported=False) for others."""
    from apps.markets.pk.tax import PakistanFBRCalculator, BaseTaxCalculator
    if country.upper() == 'PK':
        return PakistanFBRCalculator()
    calc = BaseTaxCalculator()
    calc.country = country.upper()
    return calc


EU_COUNTRIES = frozenset({
    'DE', 'FR', 'NL', 'BE', 'AT', 'ES', 'IT', 'PT',
    'SE', 'FI', 'DK', 'NO', 'CH', 'PL',
})


def is_eu_country(country: str) -> bool:
    return (country or '').upper() in EU_COUNTRIES


def get_verification_provider(country: str):
    """
    Return the VerificationProvider for the given ISO 3166-1 country code.

      AE → JumioVerificationProvider   (Emirates ID, passport)
      GB → OnfidoVerificationProvider  (passport, driving licence)
      US → StripeIdentityProvider      (state ID, passport)
      PK → UnsupportedProvider         (PK uses internal AI OCR via WhatsApp)
      *  → UnsupportedProvider
    """
    country = (country or 'PK').upper()

    if country == 'AE':
        from apps.verification.providers.jumio_provider import JumioVerificationProvider
        return JumioVerificationProvider()

    if country == 'GB':
        from apps.verification.providers.onfido_provider import OnfidoVerificationProvider
        return OnfidoVerificationProvider()

    if country == 'US':
        from apps.verification.providers.stripe_identity_provider import StripeIdentityProvider
        return StripeIdentityProvider()

    from apps.verification.providers.base import UnsupportedProvider
    return UnsupportedProvider(country=country)


def get_city_map(country: str | None = None) -> dict[str, str]:
    """Return lowercased-key → display-name city lookup.

    Pass an ISO 3166-1 alpha-2 country code to get one market's cities,
    or None to get all markets combined (used by IntentClassifier).
    """
    from apps.markets.pk.cities import CITY_MAP as _PK
    from apps.markets.ae.cities import CITY_MAP as _AE
    from apps.markets.gb.cities import CITY_MAP as _GB
    from apps.markets.us.cities import CITY_MAP as _US
    from apps.markets.ca.cities import CITY_MAP as _CA

    _all: dict[str, str] = {**_PK, **_AE, **_GB, **_US, **_CA}
    if country is None:
        return _all
    return {'PK': _PK, 'AE': _AE, 'GB': _GB, 'US': _US, 'CA': _CA}.get(country.upper(), {})
