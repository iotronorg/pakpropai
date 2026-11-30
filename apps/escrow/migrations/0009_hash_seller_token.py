"""KI-104: store a keyed hash of the seller confirmation code, not the code.

Rolling-safe: the column keeps its name (`seller_confirmation_token`) and is only
widened (varchar 8 -> 64, metadata-only in Postgres). The model field is renamed to
`seller_token_hash` in Django state only. Existing plain codes are hashed in place;
`EscrowDeal.check_seller_token` still accepts a plain code that an old pod writes
during the rollout (length != 64).
"""
from django.db import migrations, models


def _hash_existing(apps, schema_editor):
    from apps.core.crypto import blind_index

    EscrowDeal = apps.get_model('escrow', 'EscrowDeal')
    for pk, code in EscrowDeal.objects.exclude(seller_token_hash='').values_list('pk', 'seller_token_hash').iterator():
        if len(code) != 64:
            EscrowDeal.objects.filter(pk=pk).update(seller_token_hash=blind_index(code.strip().upper()))


class Migration(migrations.Migration):

    dependencies = [
        ('escrow', '0008_alter_escrowdeal_currency'),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveField(model_name='escrowdeal', name='seller_confirmation_token'),
                migrations.AddField(
                    model_name='escrowdeal',
                    name='seller_token_hash',
                    field=models.CharField(
                        blank=True, db_column='seller_confirmation_token', editable=False, max_length=64,
                        help_text='Keyed hash of the seller confirmation code (KI-104)',
                    ),
                ),
            ],
            database_operations=[
                migrations.RunSQL(
                    'ALTER TABLE escrow_deals ALTER COLUMN seller_confirmation_token TYPE varchar(64)',
                    # Reverse keeps the data: hashes do not fit in 8 characters, so leave the width.
                    migrations.RunSQL.noop,
                ),
            ],
        ),
        migrations.RunPython(_hash_existing, migrations.RunPython.noop),
    ]
