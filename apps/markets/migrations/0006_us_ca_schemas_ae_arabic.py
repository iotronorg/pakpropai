"""
T-5108 / T-5016: listing schemas for US and CA (only fills an empty schema, so admin edits survive),
Arabic as a language of the AE market, and CA from inactive to beta (owner 2026-11-30: five launch
markets; beta = configured, not launched). Reverse undoes only what still equals the seed.
"""
from django.db import migrations

_BOOL = {'type': 'boolean'}
SCHEMAS = {
    'US': {
        'fields': {
            'hoa_fee_monthly':   {'type': 'number', 'min': 0, 'label': 'HOA fee per month'},
            'property_tax_year': {'type': 'number', 'min': 0, 'label': 'Property tax per year'},
            'lot_size_acres':    {'type': 'number', 'min': 0, 'label': 'Lot size (acres)'},
            'mls_number':        {'type': 'string', 'max_length': 30, 'label': 'MLS number'},
            'garage_spaces':     {'type': 'integer', 'min': 0, 'max': 20, 'label': 'Garage spaces'},
            'basement':          dict(_BOOL, label='Basement'),
        },
        'additional': 'reject',
    },
    'CA': {
        'fields': {
            'condo_fee_monthly':  {'type': 'number', 'min': 0, 'label': 'Condo (maintenance) fee per month'},
            'property_tax_year':  {'type': 'number', 'min': 0, 'label': 'Property tax per year'},
            'mls_number':         {'type': 'string', 'max_length': 30, 'label': 'MLS® number'},
            'tenure':             {'type': 'enum', 'values': ['freehold', 'condominium', 'leasehold', 'co_op'],
                                   'label': 'Tenure'},
            'parking_included':   dict(_BOOL, label='Parking included'),
            'locker':             dict(_BOOL, label='Storage locker'),
        },
        'additional': 'reject',
    },
}


def forwards(apps, schema_editor):
    Market = apps.get_model('markets', 'Market')
    for code, schema in SCHEMAS.items():
        Market.objects.filter(code=code, listing_schema={}).update(listing_schema=schema)
    Market.objects.filter(code='CA', status='inactive').update(status='beta')
    ae = Market.objects.filter(code='AE').first()
    if ae is not None and 'ar' not in (ae.languages or []):
        ae.languages = [*(ae.languages or ['en']), 'ar']
        ae.save(update_fields=['languages'])


def backwards(apps, schema_editor):
    Market = apps.get_model('markets', 'Market')
    for code, schema in SCHEMAS.items():
        Market.objects.filter(code=code, listing_schema=schema).update(listing_schema={})
    Market.objects.filter(code='CA', status='beta').update(status='inactive')
    ae = Market.objects.filter(code='AE').first()
    if ae is not None and 'ar' in (ae.languages or []):
        ae.languages = [x for x in ae.languages if x != 'ar']
        ae.save(update_fields=['languages'])


class Migration(migrations.Migration):
    dependencies = [('markets', '0005_fx_rates')]
    operations = [migrations.RunPython(forwards, backwards)]
