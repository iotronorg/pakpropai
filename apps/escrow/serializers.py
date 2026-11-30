from rest_framework import serializers
from .models import EscrowDeal

MIN_TOKEN = 25_000
MAX_TOKEN = 100_000


class EscrowDealSerializer(serializers.ModelSerializer):
    property_title = serializers.CharField(source='property.title',   read_only=True)
    property_city  = serializers.CharField(source='property.city',    read_only=True)
    buyer_phone    = serializers.CharField(source='buyer.phone',      read_only=True)
    seller_phone   = serializers.CharField(source='seller.phone',     read_only=True, allow_null=True, default=None)
    agent_name     = serializers.CharField(source='agent.name',       read_only=True, allow_null=True, default=None)
    hours_remaining = serializers.SerializerMethodField()

    class Meta:
        model = EscrowDeal
        fields = (
            'id', 'property', 'property_title', 'property_city',
            'buyer_phone', 'seller_phone', 'agent_name',
            'token_amount', 'currency', 'status', 'payment_gateway', 'payment_ref',
            'initiated_via', 'buyer_confirmed', 'seller_confirmed',
            'lock_started_at', 'lock_expires_at', 'hours_remaining',
            'admin_notes', 'created_at', 'updated_at',
        )
        read_only_fields = (
            'id', 'property_title', 'property_city', 'buyer_phone', 'seller_phone',
            'agent_name', 'hours_remaining', 'lock_started_at', 'lock_expires_at',
            'buyer_confirmed', 'seller_confirmed', 'created_at', 'updated_at',
        )

    def get_hours_remaining(self, obj) -> float | None:
        return obj.hours_remaining()


class InitiateDealLockSerializer(serializers.Serializer):
    property_id  = serializers.UUIDField()
    token_amount = serializers.IntegerField(min_value=MIN_TOKEN, max_value=MAX_TOKEN)
    payment_gateway = serializers.ChoiceField(
        choices=EscrowDeal.Gateway.choices,
        default=EscrowDeal.Gateway.MANUAL,
    )

    def validate_property_id(self, value):
        from apps.properties.models import Property
        from apps.core.permissions import get_user_org
        user = getattr(self.context.get('request'), 'user', None)
        viewer_org = get_user_org(user) if getattr(user, 'is_authenticated', False) else None
        # KI-101: the listings this buyer can see (sandbox, expiry, inactive market), not is_active only.
        if not Property.objects.visible_to(viewer_org).filter(id=value).exists():
            raise serializers.ValidationError("Property not found or inactive.")
        return value


class ConfirmPaymentSerializer(serializers.Serializer):
    payment_ref     = serializers.CharField(max_length=200)
    payment_gateway = serializers.ChoiceField(choices=EscrowDeal.Gateway.choices, required=False)
    admin_notes     = serializers.CharField(required=False, allow_blank=True)
