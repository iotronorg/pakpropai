"""T-5014: Organization.license_number (AE: ORN). Additive with a DB default: rolling-safe."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('organizations', '0028_owner_projection_help'),
    ]

    operations = [
        migrations.AddField(
            model_name='organization',
            name='license_number',
            field=models.CharField(blank=True, db_default='', default='', help_text='Market-issued firm licence (AE: ORN)',
                                   max_length=50),
        ),
    ]
