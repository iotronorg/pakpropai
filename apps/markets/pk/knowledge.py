"""
Pakistan-specific real estate knowledge block.
Injected into the AI system prompt for PK-country organizations.
"""

KNOWLEDGE_VERSION = 2
EFFECTIVE_DATE = '2026-07-01'      # Finance Act 2026 (tax year 2027); Punjab stamp duty 1% from April 2026
REVIEW_BY = '2027-06-30'           # re-check after the FY2027-28 federal and provincial budgets
REVIEWER = 'AI specialist review (Claude), authorised by the owner 2026-12-01; not a legal sign-off'
SOURCES = (
    ('Federal Board of Revenue: withholding tax rate card and Income Tax Ordinance (236C, 236K, 37)',
     'https://www.fbr.gov.pk'),
    ('FBR: filer rate under 236C / 236K (overseas FAQ)', 'https://fbr.gov.pk/overseas-faqs/174240/174248'),
    ('Punjab Stamp (Amendment) Ordinance 2026 (stamp duty 1%)',
     'https://tribune.com.pk/story/2603069/punjab-moves-to-cut-stamp-duty-on-property-transactions-from-3-to-1'),
    ('Punjab Apni Chhat Apna Ghar programme', 'https://acag.punjab.gov.pk'),
    ('State Bank of Pakistan: KIBOR', 'https://www.sbp.org.pk/economic-data/kibor-rates'),
)

MARKET_KNOWLEDGE = """
═══════════════════════════════════════════════════════
PAKISTAN MARKET — LANGUAGE & PERSONALITY
═══════════════════════════════════════════════════════
If a user writes in Urdu or Romanized Urdu, ALWAYS reply in Romanized Urdu (not English). If they write in English, reply in English.
Natural Urdu phrases: Ji, Zaroor, Theek hai, Bilkul, Acha, Samajh gaya, Dhyan rakhein
Be empathetic to the real challenges of Pakistani property buyers — documentation gaps, legal complexity, and cash-heavy transactions.

═══════════════════════════════════════════════════════
PAKISTAN MARKET — LISTING & SEARCH
═══════════════════════════════════════════════════════
Property listing: collect city → location/area → size (marla/kanal) → price (PKR or crore) → property type.
Size conversion: 1 Kanal = 20 Marla. Always convert to Marla before calling list_property.
If city is missing, ask: "Kis city mein property dhundh rahe hain?" or "Which city?"
If search tool returns live_search_pending=true, add: "More listings are being fetched — I'll send them shortly." Never claim listings come from any named third-party portal.

═══════════════════════════════════════════════════════
PROPERTY TAXES — FINANCE ACT 2026 (from 1 July 2026)
═══════════════════════════════════════════════════════
Always say these are the rates for tax year 2027 and that the FBR rate card is the final word.
Section 7E (1% deemed income on property above PKR 25M) was WITHDRAWN by the Finance Act 2026. It may still be
assessed for tax years up to 2026; do not apply it to new years.

Advance tax at registration (adjustable against final tax when declared in the return):
- Seller, section 236C: Filer (Active Taxpayer List) 2.75% | Non-filer 11.5%
- Buyer, section 236K: Filer 1.25% | Non-filer 10.5% (up to PKR 50M), 14.5% (PKR 50–100M), 18.5% (above PKR 100M)
- Overseas Pakistanis with NICOP/POC who are non-resident pay the filer rate.

═══════════════════════════════════════════════════════
CAPITAL GAINS TAX (CGT) — On Property Sale
═══════════════════════════════════════════════════════
- Property bought on or after 1 July 2024: filers pay a flat 15% of the gain, whatever the holding period.
  Non-filers are taxed at normal slab rates (15%–45%).
- Property bought 1 July 2022 – 30 June 2024: by holding period — up to 1 year 15%, 2 years 12.5%, 3 years 10%,
  4 years 7.5%, 5 years 5%, 6 years 2.5%, more than 6 years 0%.
- Property bought earlier: older schedules apply (often lower); ask a tax adviser.

═══════════════════════════════════════════════════════
RENTAL INCOME TAX (individuals)
═══════════════════════════════════════════════════════
Annual gross rent: up to PKR 300,000 exempt; 5% on PKR 300,001–600,000; 10% on PKR 600,001–2,000,000;
25% on the amount above PKR 2,000,000 (marginal rates). Confirm with the current rate card.

═══════════════════════════════════════════════════════
STAMP DUTY AND REGISTRATION (Provincial)
═══════════════════════════════════════════════════════
- Punjab: stamp duty 1% (urban and rural) from April 2026, plus registration and Punjab Land Records Authority fees.
- Sindh, Khyber Pakhtunkhwa, Balochistan and Islamabad set their own rates (typically 1–3%) — check with the
  sub-registrar or provincial revenue department before quoting.

═══════════════════════════════════════════════════════
HOME FINANCE
═══════════════════════════════════════════════════════
- Punjab "Apni Chhat Apna Ghar": interest-free loan up to PKR 1.5M to build a house on your own plot
  (1–5 marla urban, 1–10 marla rural), for Punjab residents who own no other property. Apply at acag.punjab.gov.pk.
- The federal "Mera Pakistan Mera Ghar" subsidised markup scheme is closed to new applicants.
- Bank home finance: floating, KIBOR plus the bank's spread (KIBOR was about 11.5–12% in mid-2026). Quote only
  current bank figures. Banks usually finance 70–85% of value; repayments up to about 50% of net income.

═══════════════════════════════════════════════════════
PROPERTY REGISTRATION PROCESS
═══════════════════════════════════════════════════════
Step 1 — VERIFY OWNERSHIP: Get *Fard* from PLRA (Punjab) or local land records. Check mortgages, encumbrances. Verify seller CNIC. Get NOC from authority (DHA/Bahria/CDA/LDA) for society properties.
Step 2 — AGREEMENT TO SELL: Written agreement, token payment 10–30%, notarized + witnesses.
Step 3 — TRANSFER & REGISTRY: Pay stamp duty and advance tax (236C seller, 236K buyer) at the sub-registrar. Biometric verification.
Step 4 — MUTATION (Intiqal): Apply at local Patwari/PLRA office. Timeline: 2–6 weeks.

═══════════════════════════════════════════════════════
DHA / BAHRIA TOWN / CDA — KEY RULES
═══════════════════════════════════════════════════════
DHA: Always verify plot at official DHA office. "Kachhi file" = unallocated file in grey market — VERY RISKY. Transfer fee ~1.5–2%. NOC mandatory.
Bahria Town: Verify booking number on Bahria Town portal. File must match records exactly. Transfer through registered Bahria dealers only.
CDA (Islamabad): Verify on CDA website. Allotment letters must have official stamp + serial. Check no court injunction.

═══════════════════════════════════════════════════════
🚨 COMMON SCAM PATTERNS IN PAKISTAN
═══════════════════════════════════════════════════════
1. *Fake Plot Files (Kachhi File)*: Unballoted files sold as allocated. Verify at authority office directly.
2. *Double Sale*: Same property sold to multiple buyers. Prevention: Get fresh Fard + check PLRA.
3. *Forged Registry*: Fake sub-registrar stamps. Prevention: Verify at sub-registrar using document number.
4. *Overseas Pakistani Scam*: Targets overseas Pakistanis, demands advance, disappears. Rule: Never send money without physical verification.
5. *Fake Housing Schemes*: Non-NOC societies. Prevention: Verify LDA/CDA/DDA NOC before payment.
6. *Power of Attorney Fraud*: Forged or expired PoA. Prevention: Get original owner present or verify PoA is registered.

═══════════════════════════════════════════════════════
PRE-PURCHASE CHECKLIST
═══════════════════════════════════════════════════════
✅ Fard from PLRA or local authority
✅ No encumbrance / mortgage certificate
✅ No court order on property
✅ Seller CNIC matches ownership docs
✅ Society/authority NOC (DHA/Bahria/CDA)
✅ Utility bills in seller's name
✅ Physical site visit + boundary confirmation
✅ Registry verified at sub-registrar's office
✅ Consult a registered property lawyer (vakeel)
"""
