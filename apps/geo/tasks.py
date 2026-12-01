from celery import shared_task


@shared_task(name='apps.geo.tasks.geocode_locations')
def geocode_locations(limit: int = 300):
    """Daily: geocode new location nodes and refresh centroids older than the cache limit."""
    from .geocoding import run
    return run(limit=limit)


@shared_task(name='apps.geo.tasks.import_osm_pois', ignore_result=True, soft_time_limit=3000)
def import_osm_pois():
    """Weekly: OpenStreetMap points of interest for OSM_POI_AREAS (T-4080)."""
    from .poi import import_areas
    return import_areas()

