from rest_framework import serializers
from .models import Verification, DocumentScan


class DocumentScanSerializer(serializers.ModelSerializer):
    submitter_phone = serializers.CharField(source='phone', read_only=True)
    red_flag_count  = serializers.SerializerMethodField()

    class Meta:
        model  = DocumentScan
        fields = (
            'id', 'submitter_phone', 'document_type', 'owner_name',
            'cnic_number', 'property_address', 'area', 'authority',
            'registration_number', 'issue_date',                                          # FBG-127: correctable
            'confidence', 'status', 'red_flag_count', 'red_flags',
            'whatsapp_summary', 'verification', 'created_at',
            'field_confidence', 'review_status', 'reviewed_fields', 'reviewed_at', 'review_note',
        )
        read_only_fields = ('id', 'created_at', 'field_confidence', 'review_status', 'reviewed_fields',
                            'reviewed_at', 'review_note')

    def get_red_flag_count(self, obj) -> int:
        return len(obj.red_flags) if obj.red_flags else 0


class VerificationSerializer(serializers.ModelSerializer):
    property_title    = serializers.CharField(source='property.title', read_only=True)
    property_city     = serializers.CharField(source='property.city',  read_only=True)
    property_id       = serializers.UUIDField(source='property.id',    read_only=True)
    requester_phone   = serializers.CharField(source='requested_by.phone', read_only=True, allow_null=True)
    reviewer_phone    = serializers.CharField(source='reviewer.phone',     read_only=True, allow_null=True)
    document_count    = serializers.SerializerMethodField()
    total_red_flags   = serializers.SerializerMethodField()
    document_types    = serializers.SerializerMethodField()

    class Meta:
        model  = Verification
        fields = (
            'id', 'status', 'signal_score',
            'property_id', 'property_title', 'property_city',
            'requester_phone', 'reviewer_phone',
            'document_count', 'total_red_flags', 'document_types',
            'fraud_flags', 'notes', 'verified_at', 'created_at',
        )
        read_only_fields = (
            'id', 'property_id', 'property_title', 'property_city',
            'requester_phone', 'reviewer_phone', 'signal_score',
            'document_count', 'total_red_flags', 'document_types',
            'fraud_flags', 'created_at',
        )

    def get_document_count(self, obj) -> int:
        return obj.document_scans.count()

    def get_total_red_flags(self, obj) -> int:
        return sum(len(s.red_flags) for s in obj.document_scans.all())

    def get_document_types(self, obj) -> list[str]:
        return list(dict.fromkeys(s.document_type for s in obj.document_scans.all()))      # prefetched (QA-BE-060)


REVIEWABLE_FIELDS = ('owner_name', 'cnic_number', 'property_address', 'area', 'registration_number', 'issue_date',
                     'authority')


class DocumentReviewSerializer(serializers.Serializer):
    """T-4070: a staff member confirms (optionally correcting fields) or rejects an OCR reading."""
    decision = serializers.ChoiceField(choices=['confirm', 'reject'])
    fields = serializers.DictField(child=serializers.CharField(max_length=300, allow_blank=True), required=False,
                                   default=dict)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default='')

    def validate_fields(self, value):
        if bad := sorted(set(value) - set(REVIEWABLE_FIELDS)):
            raise serializers.ValidationError(f'Unknown fields: {", ".join(bad)}.')
        return value

    def validate(self, d):
        if d['decision'] == 'reject' and not d['note'].strip():
            raise serializers.ValidationError({'note': ['Say why it is rejected.']})
        return d

