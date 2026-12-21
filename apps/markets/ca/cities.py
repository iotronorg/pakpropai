CITY_MAP: dict[str, str] = {
    'toronto': 'Toronto',
    'vancouver': 'Vancouver',
    'montreal': 'Montreal',
    'calgary': 'Calgary',
    'ottawa': 'Ottawa',
    'edmonton': 'Edmonton',
    'mississauga': 'Mississauga',
    'winnipeg': 'Winnipeg',
    'quebec city': 'Quebec City',
    'hamilton': 'Hamilton',
    'brampton': 'Brampton',
    'surrey': 'Surrey',
    'halifax': 'Halifax',
    'victoria': 'Victoria',
}

# City → (province, IANA time zone) for location seeds and local viewing times (KI-077).
CITY_INFO: dict[str, tuple[str, str]] = {
    'Toronto': ('ON', 'America/Toronto'), 'Ottawa': ('ON', 'America/Toronto'),
    'Mississauga': ('ON', 'America/Toronto'), 'Hamilton': ('ON', 'America/Toronto'),
    'Brampton': ('ON', 'America/Toronto'), 'Montreal': ('QC', 'America/Toronto'),
    'Quebec City': ('QC', 'America/Toronto'), 'Vancouver': ('BC', 'America/Vancouver'),
    'Surrey': ('BC', 'America/Vancouver'), 'Victoria': ('BC', 'America/Vancouver'),
    'Calgary': ('AB', 'America/Edmonton'), 'Edmonton': ('AB', 'America/Edmonton'),
    'Winnipeg': ('MB', 'America/Winnipeg'), 'Halifax': ('NS', 'America/Halifax'),
}
