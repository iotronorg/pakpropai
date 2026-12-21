"""Points of interest from OpenStreetMap (T-4080; owner decision 2026-11-30). ODbL: show the attribution."""
from django.db import models

ATTRIBUTION = '© OpenStreetMap contributors (ODbL)'


class PointOfInterest(models.Model):
    class Kind(models.TextChoices):
        SCHOOL        = 'school',        'School'
        HOSPITAL      = 'hospital',      'Hospital'
        METRO         = 'metro',         'Metro station'
        TRAIN_STATION = 'train_station', 'Train station'
        BUS_STOP      = 'bus_stop',      'Bus stop'
        MOSQUE        = 'mosque',        'Mosque'
        PARK          = 'park',          'Park'
        MALL          = 'mall',          'Shopping mall'
        SUPERMARKET   = 'supermarket',   'Supermarket'
        AIRPORT       = 'airport',       'Airport'

    id       = models.BigAutoField(primary_key=True)
    osm_type = models.CharField(max_length=8)                 # node | way | relation
    osm_id   = models.BigIntegerField()
    market   = models.ForeignKey('markets.Market', on_delete=models.CASCADE, related_name='+')
    kind     = models.CharField(max_length=20, choices=Kind.choices)
    name     = models.CharField(max_length=200, blank=True, default='')
    lat      = models.FloatField()
    lng      = models.FloatField()
    seen_at  = models.DateTimeField(db_index=True)

    class Meta:
        db_table = 'geo_points_of_interest'
        constraints = [models.UniqueConstraint(fields=['osm_type', 'osm_id', 'kind'], name='poi_once')]
        indexes = [models.Index(fields=['market', 'kind', 'lat', 'lng'], name='poi_kind_point_idx')]

    def __str__(self):
        return f'{self.kind} {self.name or self.osm_id}'
