"""FBG-063: the unified message log shows the delivery state of what we sent."""
import importlib

from django.db import migrations

PREVIOUS_VIEW = importlib.import_module('apps.leads.migrations.0028_one_message_log').VIEW
A = "cm.media_url::varchar AS media_url, cm.created_at\n"
B = "w.media_url::varchar, w.created_at\n"
assert PREVIOUS_VIEW.count(A) == 1 and PREVIOUS_VIEW.count(B) == 1
VIEW = PREVIOUS_VIEW.replace(
    A, A.rstrip('\n') + ",\n       cm.delivery_status::varchar AS delivery_status, cm.status_at,"
                        " cm.error_code::varchar AS error_code\n"
).replace(B, B.rstrip('\n') + ",\n       ''::varchar, NULL::timestamptz, ''::varchar\n")


class Migration(migrations.Migration):

    dependencies = [('leads', '0031_fbg_session46')]

    operations = [
        migrations.RunSQL('DROP VIEW IF EXISTS unified_messages;' + VIEW,
                          'DROP VIEW IF EXISTS unified_messages;' + PREVIOUS_VIEW),
    ]
