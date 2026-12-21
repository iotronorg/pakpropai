"""T-4100 (owner 2026-11-30: FCM push + .ics): device registry, push delivery, viewing calendar invites."""
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.notifications import push as P
from apps.notifications.models import Notification, PushDevice, UserNotificationPreference
from apps.notifications.services import notify_user
from apps.viewings.ics import _fold, viewing_ics
from tests.factories import make_client
from tests.test_runtime import LOCMEM
from tests.test_viewings import Base as ViewingBase

FCM = {'FCM_PROJECT_ID': 'proj', 'FCM_SERVICE_ACCOUNT_JSON': '{"type": "service_account"}'}
URL = '/api/v1/notifications/devices/'


def resp(code, body=None):
    r = MagicMock(status_code=code)
    r.json.return_value = body or {}
    return r


@override_settings(CACHES=LOCMEM)
class DeviceTest(TestCase):
    def setUp(self):
        self.user, self.other = make_client(), make_client()
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def test_register_moves_token_and_unregister(self):
        self.assertEqual(self.api.post(URL, {'token': 't1', 'platform': 'ios'}, format='json').status_code, 204)
        c = APIClient()
        c.force_authenticate(self.other)
        c.post(URL, {'token': 't1'}, format='json')                       # signed in as someone else
        self.assertEqual(PushDevice.objects.get(token='t1').user, self.other)
        c.delete(URL, {'token': 't1'}, format='json')
        self.assertFalse(PushDevice.objects.exists())
        self.assertEqual(self.api.post(URL, {'token': 't', 'platform': 'fax'}, format='json').status_code, 400)

    @override_settings(**FCM)
    def test_send_marks_dead_tokens(self):
        PushDevice.objects.create(user=self.user, token='good', platform='android')
        PushDevice.objects.create(user=self.user, token='gone', platform='android')

        def post(url, json, headers, timeout):
            self.assertEqual(headers['Authorization'], 'Bearer tok')
            if json['message']['token'] == 'gone':
                return resp(404, {'error': {'status': 'NOT_FOUND', 'details': [{'errorCode': 'UNREGISTERED'}]}})
            self.assertLessEqual(len(json['message']['notification']['body']), P.BODY_CHARS)
            return resp(200)
        with patch.object(P, '_access_token', return_value='tok'), patch('requests.post', side_effect=post):
            out = P.send_to_user(self.user.pk, 'Hi', 'x' * 500, {'path': '/viewings'})
        self.assertEqual(out, {'sent': 1, 'dead': 1, 'failed': 0})
        self.assertFalse(PushDevice.objects.get(token='gone').is_active)

    def test_off_without_configuration(self):
        PushDevice.objects.create(user=self.user, token='t', platform='android')
        with patch('requests.post') as post:
            self.assertEqual(P.send_to_user(self.user.pk, 'a', 'b', {})['sent'], 0)
        post.assert_not_called()

    @override_settings(**FCM)
    def test_notify_user_pushes_unless_turned_off(self):
        with patch('apps.notifications.tasks.send_push.delay') as delay, self.captureOnCommitCallbacks(execute=True):
            notify_user(self.user, 'T', 'M', send_whatsapp=False)
        self.assertEqual(delay.call_count, 1)
        UserNotificationPreference.objects.filter(user=self.user).update(push_enabled=False)
        with patch('apps.notifications.tasks.send_push.delay') as delay, self.captureOnCommitCallbacks(execute=True):
            notify_user(self.user, 'T', 'M', send_whatsapp=False)
        delay.assert_not_called()
        self.assertEqual(Notification.objects.count(), 2)


class CalendarTest(ViewingBase):
    def test_ics_for_visitor_and_agent_only(self):
        appt = self.booked()
        url = f'/api/v1/viewings/{appt.pk}/calendar.ics'
        r = self.api(self.buyer).get(url)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r['Content-Type'].startswith('text/calendar'))
        body = r.content.decode()
        self.assertIn(f'UID:viewing-{appt.pk}@', body)
        self.assertIn('STATUS:CONFIRMED', body)
        self.assertIn('SUMMARY:Viewing: Corner House', body)
        self.assertEqual(self.api(self.ua).get(url).status_code, 200)
        self.assertEqual(self.api(make_client()).get(url).status_code, 404)

    def test_cancelled_and_folding(self):
        appt = self.booked()
        appt.status = 'cancelled'
        self.assertIn('STATUS:CANCELLED', viewing_ics(appt))
        line = 'DESCRIPTION:' + 'ب' * 80
        self.assertTrue(all(len(part.encode()) <= 75 for part in _fold(line).split('\r\n')))
        self.assertEqual(_fold(line).replace('\r\n ', ''), line)
