"""Canada document type definitions — keywords and display labels."""

DOC_KEYWORDS: dict[str, str] = {
    'parcel register':      'title_register',
    'land title':           'title_register',
    'title search':         'title_register',
    'transfer/deed':        'title_deed',
    'deed of land':         'title_deed',
    'status certificate':   'other',
    'mortgage commitment':  'mortgage_deed',
    'mortgage':             'mortgage_deed',
    'passport':             'passport',
    "driver's licence":     'driving_licence',
    'drivers licence':      'driving_licence',
    "driver's license":     'driving_licence',
    'power of attorney':    'poa',
    'poa':                  'poa',
}

DOC_TYPE_LABELS: dict[str, str] = {
    'title_register':  'Parcel Register / Land Title',
    'title_deed':      'Transfer / Deed of Land',
    'mortgage_deed':   'Mortgage / Charge',
    'passport':        'Passport',
    'driving_licence': "Driver's Licence",
    'poa':             'Power of Attorney',
    'other':           'Property Document',
}
