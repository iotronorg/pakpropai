"""
Licence numbers per market (T-5014, M5; owner decision 2026-11-30).

In Dubai every property advert carries a RERA/Trakheesi permit number, every broker a BRN
(Broker Registration Number) and every brokerage an ORN (Office Registration Number). The owner
decided all three are required before an AE listing is published, checked for format only (no
registry lookup), behind ``LICENCE_REQUIRED_MARKETS`` (empty until launch).

* Listing permit: ``Property.attributes['rera_permit_number']`` (the AE listing schema).
* Agent BRN: ``Agent.license_number`` of the listing's agent (``assigned_agent`` or, for a
  freelance listing, ``listed_by_agent``).
* Agency ORN: ``Organization.license_number`` of an organization listing.

A private owner's listing has no agent or agency, so only the permit applies to it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from django.conf import settings
from rest_framework.exceptions import ErrorDetail


@dataclass(frozen=True)
class Rule:
    label: str
    pattern: str
    example: str

    def ok(self, value) -> bool:
        return bool(re.fullmatch(self.pattern, str(value or '').strip()))


RULES: dict[str, dict[str, Rule]] = {
    'AE': {
        'permit': Rule('RERA / Trakheesi permit number', r'[A-Za-z0-9][A-Za-z0-9-]{3,39}', '7114213900'),
        'agent': Rule('Broker Registration Number (BRN)', r'\d{3,10}', '45123'),
        'org': Rule('Office Registration Number (ORN)', r'\d{3,10}', '12345'),
    },
}


def required(market: str) -> bool:
    market = (market or '').upper()
    return market in RULES and market in {m.upper() for m in getattr(settings, 'LICENCE_REQUIRED_MARKETS', [])}


def _agent(prop):
    return getattr(prop, 'assigned_agent', None) or getattr(prop, 'listed_by_agent', None)


def problems(prop) -> dict:
    """field → message, for ``lifecycle.publish_problems``; {} when the market needs nothing."""
    market = (getattr(prop, 'market_id', None) or prop.country or '').upper()
    if not required(market):
        return {}
    rules, out = RULES[market], {}
    permit = (prop.attributes or {}).get('rera_permit_number')
    # FBG-146: each message carries a stable code (``error_info.field_codes``), so clients can say it in
    # the reader's language: licence.permit_required, licence.agent_required, licence.agency_required.
    if not rules['permit'].ok(permit):
        out['attributes.rera_permit_number'] = ErrorDetail(
            f"{rules['permit'].label} is required to publish in {market}.", code='licence.permit_required')
    owner_type = getattr(prop, 'listing_owner_type', '')
    if owner_type in ('organization', 'freelance_agent'):
        agent = _agent(prop)
        if agent is None or not rules['agent'].ok(agent.license_number):
            out['assigned_agent'] = ErrorDetail(
                f"The listing's agent needs a valid {rules['agent'].label} (digits, e.g. {rules['agent'].example}).",
                code='licence.agent_required')
    if owner_type == 'organization':
        org = getattr(prop, 'organization', None)
        if org is None or not rules['org'].ok(org.license_number):
            out['organization.license_number'] = ErrorDetail(
                f"The agency needs a valid {rules['org'].label} (digits, e.g. {rules['org'].example}).",
                code='licence.agency_required')
    return out


def format_problem(market: str, kind: str, value: str) -> str | None:
    """Message when a number entered for ``kind`` (agent/org/permit) has the wrong format, else None."""
    rule = RULES.get((market or '').upper(), {}).get(kind)
    if rule is None or not (value or '').strip() or rule.ok(value):
        return None
    return ErrorDetail(f'Not a valid {rule.label} (e.g. {rule.example}).', code=f'licence.{kind}_format')


def public(prop) -> dict | None:
    """The numbers a public listing shows in a market with rules; None elsewhere."""
    market = (getattr(prop, 'market_id', None) or prop.country or '').upper()
    if market not in RULES:
        return None
    agent, org = _agent(prop), getattr(prop, 'organization', None)
    return {'permit': (prop.attributes or {}).get('rera_permit_number') or None,
            'agent_brn': (agent.license_number or None) if agent else None,
            'agency_orn': (org.license_number or None) if org is not None else None}
