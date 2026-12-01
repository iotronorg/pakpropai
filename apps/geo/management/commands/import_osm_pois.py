"""
Import OpenStreetMap points of interest (T-4080).

    python manage.py import_osm_pois                      # every area in OSM_POI_AREAS
    python manage.py import_osm_pois --market AE --bbox 24.9,54.9,25.4,55.6
    python manage.py import_osm_pois --market AE --file overpass.json
"""
import json

from django.core.management.base import BaseCommand, CommandError

from apps.geo import poi


class Command(BaseCommand):
    help = 'Import OSM points of interest (data © OpenStreetMap contributors, ODbL).'

    def add_arguments(self, parser):
        parser.add_argument('--market')
        parser.add_argument('--bbox', help='south,west,north,east')
        parser.add_argument('--file', help='A saved Overpass JSON answer')

    def handle(self, *args, market=None, bbox=None, file=None, **options):
        try:
            if file:
                if not market:
                    raise CommandError('--file needs --market')
                with open(file, encoding='utf-8') as f:
                    n = poi.store(market, json.load(f))
                self.stdout.write(f'{n} points stored for {market.upper()}.')
                return
            areas = {market.upper(): [bbox]} if market and bbox else None
            if (market or bbox) and areas is None:
                raise CommandError('Give --market and --bbox together.')
            result = poi.import_areas(areas)
        except (OSError, ValueError, RuntimeError) as exc:
            raise CommandError(str(exc)) from None
        self.stdout.write(json.dumps(result) if result else 'No areas configured (OSM_POI_AREAS).')
