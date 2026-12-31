"""Codes by email (backup for WhatsApp): the address a person proved is theirs, and the purposes of emailed codes."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('users', '0019_mfa_device_replacement')]

    operations = [
        migrations.AddField(
            model_name='user', name='verified_email',
            field=models.EmailField(blank=True, db_default='', default='', max_length=254),
        ),
        migrations.AlterField(
            model_name='otpcode', name='purpose',
            field=models.CharField(
                choices=[
                    ('otp_login', 'OTP Login'), ('registration_verify', 'Registration Verify'),
                    ('password_reset', 'Password Reset'), ('email_login', 'Login code by email'),
                    ('email_password_reset', 'Password reset code by email'),
                    ('email_verify', 'Email address verification'),
                ],
                default='otp_login', max_length=30),
        ),
    ]
