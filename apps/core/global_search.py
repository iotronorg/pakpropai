"""
Global search for the dashboard's ⌘K (FBG-020): ``GET /api/v1/search/global/?q=&types=``.

Prefix search, membership scoped, at most 5 per type (``limit`` 1–10):

* ``leads`` — leads the caller sees (``scoped_leads``): name prefix, phone prefix (never a
  withheld contact's phone); rows carry ``path``.
* ``listings`` — the active organization's listings (platform admins: all): title prefix or
  word, reference number prefix.
* ``threads`` — enquiry threads the caller answers: subject or person's name.
* ``conversations`` — WhatsApp conversations the caller sees: name or phone prefix.

``q`` needs 2+ characters. Results are grouped: ``{q, results: {leads: [...], ...}}``.
"""
from __future__ import annotations

from django.db.models import Q
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

TYPES = ('leads', 'listings', 'threads', 'conversations')


def _leads(user, q, digits, n):
    from apps.leads.privacy import withheld_q
    from apps.leads.scope import scoped_leads
    from apps.leads.manual import name_q, person_name
    cond = name_q(q)
    if len(digits) >= 3:
        cond |= (Q(user__phone__startswith='+' + digits) | Q(user__phone__startswith=digits)) & ~withheld_q()
    rows = scoped_leads(user).filter(cond).select_related('user', 'assigned_agent').order_by('-created_at')[:n]
    return [{'id': str(l.pk), 'title': person_name(l) or 'Unnamed lead',
             'subtitle': ' · '.join(x for x in (l.status, l.city_interest or '') if x),
             'path': f'/leads/{l.pk}'} for l in rows]


def _listings(user, q, n):
    from apps.properties.models import Property
    from apps.core.scope import org_role
    qs = Property.objects.all()
    if user.role != 'admin':
        org, _ = org_role(user)
        agent = getattr(user, 'agent_profile', None)
        own = Q(owner=user)
        if org is not None:
            own |= Q(organization=org)
        if agent is not None:
            own |= Q(listed_by_agent=agent)
        qs = qs.filter(own)
    rows = qs.filter(Q(title__istartswith=q) | Q(title__icontains=f' {q}') | Q(ref_no__istartswith=q)).order_by(
        '-created_at')[:n]
    return [{'id': str(p.pk), 'title': p.title, 'subtitle': ' · '.join(x for x in (p.ref_no, p.city, p.status) if x),
             'path': f'/listings/{p.pk}'} for p in rows]


def _threads(user, q, n):
    from apps.enquiries.models import Enquiry
    from apps.enquiries.services import responder_q
    rows = (Enquiry.objects.filter(responder_q(user)).filter(Q(subject__icontains=q) | Q(user__name__istartswith=q))
            .select_related('user').order_by('-created_at')[:n])
    return [{'id': str(e.pk), 'title': e.subject, 'subtitle': getattr(e.user, 'name', None) or '',
             'path': f'/inbox/thread/{e.pk}'} for e in rows]


def _conversations(user, q, digits, n):
    from apps.whatsapp.control import visible_sessions
    cond = Q(user__name__istartswith=q)
    if len(digits) >= 3:
        cond |= Q(phone__startswith=digits)
    rows = visible_sessions(user).filter(cond).select_related('user').order_by('-last_message_at')[:n]
    from apps.whatsapp.inbox import _hidden
    hidden = _hidden(user)
    return [{'id': str(s.pk), 'title': getattr(s.user, 'name', None) or
             (None if s.phone in hidden else '+' + s.phone) or 'WhatsApp contact',
             'subtitle': s.conversation_mode, 'path': f'/inbox/whatsapp/{s.pk}'} for s in rows]


class GlobalSearchView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from apps.core.query_params import int_param
        from apps.core.scope import is_dashboard_user
        if not is_dashboard_user(request.user):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Search is for dashboard users.')
        q = ' '.join((request.query_params.get('q') or '').split())[:80]
        if len(q) < 2:
            raise ValidationError({'q': 'At least 2 characters.'})
        wanted = [t for t in (request.query_params.get('types') or ','.join(TYPES)).split(',') if t in TYPES] or TYPES
        n = int_param(request.query_params, 'limit', 5, min_value=1, max_value=10)
        digits = ''.join(ch for ch in q if ch.isdigit())
        out = {}
        if 'leads' in wanted:
            out['leads'] = _leads(request.user, q, digits, n)
        if 'listings' in wanted:
            out['listings'] = _listings(request.user, q, n)
        if 'threads' in wanted:
            out['threads'] = _threads(request.user, q, n)
        if 'conversations' in wanted:
            out['conversations'] = _conversations(request.user, q, digits, n)
        return Response({'q': q, 'results': out})


try:
    from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
    GlobalSearchView.get = extend_schema(
        parameters=[OpenApiParameter('q', str, required=True), OpenApiParameter('types', str),
                    OpenApiParameter('limit', int)],
        responses={200: OpenApiResponse(description='{q, results: {leads, listings, threads, conversations}}')},
    )(GlobalSearchView.get)
except ImportError:  # pragma: no cover
    pass
