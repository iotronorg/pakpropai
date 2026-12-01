from django.contrib import admin

from .models import MarketModerator


@admin.register(MarketModerator)
class MarketModeratorAdmin(admin.ModelAdmin):
    """T-5105: assign a person to moderate one market's listings."""
    list_display = ('user', 'market', 'created_at')
    list_filter = ('market',)
    raw_id_fields = ('user',)
    search_fields = ('user__phone', 'user__email')
