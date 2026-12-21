"""
T-4040d (KI-138, ADR-081): org owners and admins manage their organization's knowledge through the API.
Embeddings are the deterministic fake from test_knowledge_rag (never a provider call).
"""
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from apps.ai import knowledge_store as K
from apps.ai.models import KnowledgeChunk
from apps.core.models import AuditEvent
from apps.organizations.models import OrganizationMembership
from tests.factories import make_agent, make_developer, make_membership, make_user
from tests.test_knowledge_rag import RagTestCase

URL = '/api/v1/ai/knowledge/'
FAQ = """
## Office hours
Our Gulberg office is open 10am to 7pm, Monday to Saturday.

## Booking a site visit
Site visits to Skyline Residency are booked through your agent at least one day ahead.
"""


class OrgKnowledgeApiTest(RagTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.owner, self.org = make_developer(org_name='Alpha Estates')
        self.org.country = 'PK'
        self.org.save()
        self.other_owner, self.other_org = make_developer(org_name='Beta Homes')
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def _post(self, **data):
        body = {'source': 'faq', 'title': 'Alpha FAQ', 'text': FAQ, 'market': 'PK', **data}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(URL, {k: v for k, v in body.items() if v is not None}, format='json')

    # ── create, replace, list, detail, delete ─────────────────────────────────

    def test_upload_stores_org_passages_embeds_them_and_audits(self):
        r = self._post()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data['passages'], r.data['created'], r.data['replaced']), (2, 2, False))
        self.assertEqual(r.data['pending_embedding'], 2)            # embedded after commit, in the task
        chunks = KnowledgeChunk.objects.filter(organization=self.org, source='faq')
        self.assertEqual(chunks.count(), 2)
        self.assertEqual(chunks.filter(embedding__isnull=False).count(), 2)
        self.assertTrue(AuditEvent.objects.filter(action='ai.knowledge_saved', organization_id=str(self.org.pk),
                                                  target_id='PK:faq').exists())

    def test_the_assistant_finds_it_for_this_organization_only(self):
        self._post()
        q = 'when can I book a site visit to Skyline Residency'
        self.assertIn('Alpha FAQ', [h.chunk.title for h in K.retrieve(q, market='PK', organization=self.org)[0]])
        self.assertNotIn('Alpha FAQ', [h.chunk.title for h in K.retrieve(q, market='PK', organization=self.other_org)[0]])

    def test_same_source_replaces_and_keeps_unchanged_vectors(self):
        self._post()
        calls = len(self.fake.calls)
        r = self._post(text=FAQ.replace('10am to 7pm', '9am to 6pm'))
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data['replaced'], r.data['changed'], r.data['unchanged']), (True, 1, 1))
        self.assertEqual(len(self.fake.calls), calls + 1)
        self.assertEqual(len(self.fake.calls[-1][1]), 1)              # only the changed passage
        r = self._post(text='## Office hours\nOpen daily.')
        self.assertEqual(r.data['deleted'], 1)

    def test_file_upload(self):
        f = SimpleUploadedFile('faq.md', ('﻿' + FAQ).encode(), content_type='text/markdown')
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(URL, {'source': 'faq-file', 'title': 'FAQ file', 'file': f}, format='multipart')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data['market'], 'PK')                       # the organization's market
        self.assertFalse(KnowledgeChunk.objects.filter(content__contains='﻿').exists())

    def test_list_detail_and_delete(self):
        self._post()
        r = self.client.get(URL)
        self.assertEqual(r.status_code, 200)
        (row,) = r.data['results']
        self.assertEqual((row['source'], row['market'], row['passages'], row['embedded'], row['title']),
                         ('faq', 'PK', 2, 2, 'Alpha FAQ'))
        self.assertEqual(r.data['limits']['max_sources'], settings.KNOWLEDGE_ORG_MAX_SOURCES)
        d = self.client.get(f'{URL}faq/')
        self.assertEqual(d.status_code, 200)
        self.assertEqual([p['section'] for p in d.data['passages']], ['Office hours', 'Booking a site visit'])
        self.assertTrue(all(p['embedded'] for p in d.data['passages']))
        self.assertEqual(self.client.get(f'{URL}faq/?market=AE').status_code, 404)
        self.assertEqual(self.client.delete(f'{URL}faq/').status_code, 204)
        self.assertFalse(KnowledgeChunk.objects.filter(organization=self.org).exists())
        self.assertTrue(AuditEvent.objects.filter(action='ai.knowledge_deleted').exists())
        self.assertEqual(self.client.delete(f'{URL}faq/').status_code, 404)

    def test_market_packs_are_invisible_and_untouchable(self):
        K.ingest(source='market.PK.knowledge', title='Guide', text=FAQ, market='PK')
        self.assertEqual(self.client.get(URL).data['results'], [])
        self.assertEqual(self.client.delete(f'{URL}market.PK.knowledge/').status_code, 404)
        self.assertEqual(KnowledgeChunk.objects.filter(organization__isnull=True).count(), 2)

    # ── who may call it ───────────────────────────────────────────────────────

    def test_only_org_owners_and_admins(self):
        admin = make_user(role='developer')
        make_membership(admin, self.org, role=OrganizationMembership.Role.ORG_ADMIN)
        self.client.force_authenticate(admin)
        self.assertEqual(self._post().status_code, 201)
        agent_user, _ = make_agent(org=self.org)
        for user in (agent_user, make_user(role='client'), make_user(role='admin')):
            self.client.force_authenticate(user)
            with self.subTest(role=user.role):
                self.assertEqual(self.client.get(URL).status_code, 403)
                self.assertEqual(self._post(source='x').status_code, 403)
                self.assertEqual(self.client.delete(f'{URL}faq/').status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_other_organizations_sources_are_not_reachable(self):
        self._post()
        self.client.force_authenticate(self.other_owner)
        self.assertEqual(self.client.get(URL).data['results'], [])
        self.assertEqual(self.client.get(f'{URL}faq/').status_code, 404)
        self.assertEqual(self.client.delete(f'{URL}faq/').status_code, 404)
        self.assertEqual(KnowledgeChunk.objects.filter(organization=self.org).count(), 2)

    # ── validation and limits ─────────────────────────────────────────────────

    def test_bad_input_is_refused(self):
        cases = [
            ({'source': 'Bad Name'}, 'source'), ({'source': 'market.pk'}, 'source'), ({'title': '  '}, 'title'),
            ({'text': ' \n '}, 'text'), ({'market': 'ZZ'}, 'market'), ({'language': 'english!'}, 'language'),
            ({'effective_date': '2027-01-01', 'review_by': '2026-01-01'}, 'review_by'),
        ]
        for data, field in cases:
            with self.subTest(data):
                r = self._post(**data)
                self.assertEqual(r.status_code, 400, r.data)
                self.assertIn(field, r.data)
        f = SimpleUploadedFile('faq.pdf', b'%PDF-1.7', content_type='application/pdf')
        r = self.client.post(URL, {'source': 'f', 'title': 't', 'file': f}, format='multipart')
        self.assertIn('file', r.data)
        f = SimpleUploadedFile('faq.txt', b'\xff\xfe\x00bad', content_type='text/plain')
        self.assertIn('file', self.client.post(URL, {'source': 'f', 'title': 't', 'file': f}, format='multipart').data)
        f = SimpleUploadedFile('faq.txt', b'x', content_type='text/plain')
        r = self.client.post(URL, {'source': 'f', 'title': 't', 'file': f, 'text': 'y'}, format='multipart')
        self.assertIn('text', r.data)
        self.assertFalse(KnowledgeChunk.objects.exists())

    def test_control_characters_are_removed_and_nul_refused(self):
        self.assertEqual(self._post(text='## Hours\nOpen\x00 daily.').status_code, 400)
        self.assertEqual(self._post(text='## Hours\nOpen\x07 daily\x1b[31m.').status_code, 201)
        self.assertEqual(KnowledgeChunk.objects.get(organization=self.org).content, 'Open daily[31m.')

    @override_settings(KNOWLEDGE_ORG_MAX_CHARS=50)
    def test_size_limit(self):
        self.assertIn('text', self._post(text='x' * 51).data)

    @override_settings(KNOWLEDGE_ORG_MAX_SOURCES=1)
    def test_source_limit_allows_replacing(self):
        self.assertEqual(self._post().status_code, 201)
        self.assertEqual(self._post(source='second').status_code, 400)
        self.assertEqual(self._post(text='## Hours\nOpen daily.').status_code, 200)

    @override_settings(KNOWLEDGE_ORG_MAX_PASSAGES=3)
    def test_passage_limit_counts_other_sources(self):
        self.assertEqual(self._post().status_code, 201)                      # 2 passages
        self.assertEqual(self._post(source='more').status_code, 400)          # 2 + 2 > 3
        # Replacing a source counts its new size only: 3 passages fit, 4 do not.
        self.assertEqual(self._post(text=FAQ + '\n## Parking\nFree.').status_code, 200)
        self.assertEqual(self._post(text=FAQ + '\n## Parking\nFree.\n## Pets\nAllowed.').status_code, 400)
        self.assertEqual(KnowledgeChunk.objects.filter(organization=self.org).count(), 3)

    def test_embedding_outage_keeps_text_searchable(self):
        self.fake.down = True
        r = self._post()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(KnowledgeChunk.objects.filter(organization=self.org, embedding__isnull=True).count(), 2)
        hits, mode = K.retrieve('Skyline Residency site visits', market='PK', organization=self.org)
        self.assertEqual(mode, 'text')
        self.assertIn('Alpha FAQ', [h.chunk.title for h in hits])

    def test_regional_organization_is_refused(self):
        type(self.org).objects.filter(pk=self.org.pk).update(data_residency_region='eu')
        with override_settings(DATABASES={**settings.DATABASES, 'eu_cluster': settings.DATABASES['default']}):
            r = self._post(market='GB')
        self.assertEqual(r.status_code, 409, r.data)
        self.assertEqual(r.data['code'], 'knowledge_region_unsupported')
        self.assertFalse(KnowledgeChunk.objects.exists())

    def test_task_fills_vectors_once_the_provider_is_back(self):
        from apps.ai.tasks import embed_org_knowledge_task
        self.fake.down = True
        self._post()
        self.fake.down = False
        embed_org_knowledge_task.run(str(self.org.pk), 'faq', 'PK')
        self.assertFalse(KnowledgeChunk.objects.filter(organization=self.org, embedding__isnull=True).exists())
        embed_org_knowledge_task.run(str(self.other_org.pk), 'faq', 'PK')     # nothing to do
        embed_org_knowledge_task.run('00000000-0000-0000-0000-000000000000', 'faq', 'PK')   # org gone

    def test_json_text_and_file_text_keep_the_orgs_contacts_alike(self):
        """KI-142: both ways of uploading are on the PII allow-list (owner decision 2026-11-30)."""
        text = '## Contact\nCall Ahmed on 0300-1234567 or ahmed@example.com.'
        self._post(source='json', text=text)
        f = SimpleUploadedFile('c.md', text.encode(), content_type='text/markdown')
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(URL, {'source': 'file', 'title': 'C', 'file': f}, format='multipart')
        self.assertEqual(r.status_code, 201, r.data)
        by = {c.source: c.content for c in KnowledgeChunk.objects.filter(organization=self.org)}
        self.assertEqual(by['json'], by['file'])
        self.assertIn('ahmed@example.com', by['file'])

    @override_settings(PRIVACY_MASK_FIELD_ALLOWLIST=[])
    def test_without_the_allow_list_both_are_masked_alike(self):
        text = '## Contact\nMail ahmed@example.com.'
        self._post(source='json', text=text)
        f = SimpleUploadedFile('c.md', text.encode(), content_type='text/markdown')
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(URL, {'source': 'file', 'title': 'C', 'file': f}, format='multipart')
        by = {c.source: c.content for c in KnowledgeChunk.objects.filter(organization=self.org)}
        self.assertEqual(by['json'], by['file'])
        self.assertNotIn('ahmed@example.com', by['file'])


def _text_pdf(*pages: str) -> bytes:
    import io as _io

    from reportlab.pdfgen import canvas
    buf = _io.BytesIO()
    c = canvas.Canvas(buf)
    for page in pages:
        y = 800
        for line in page.split('\n'):
            if line:
                c.drawString(72, y, line)
            y -= 16
        c.showPage()
    c.save()
    return buf.getvalue()


class OrgKnowledgePdfTest(RagTestCase):
    """KI-141 (owner decision 2026-11-30): text PDFs, after the document checks."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.owner, self.org = make_developer(org_name='Alpha Estates')
        self.org.country = 'PK'
        self.org.save()
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def _upload(self, data: bytes, name='brochure.pdf', source='brochure'):
        f = SimpleUploadedFile(name, data, content_type='application/pdf')
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(URL, {'source': source, 'title': 'Skyline brochure', 'file': f},
                                    format='multipart')

    def test_text_pdf_is_ingested_and_found(self):
        r = self._upload(_text_pdf('Skyline Residency payment plan', 'Possession in December 2027.'))
        self.assertEqual(r.status_code, 201, r.data)
        content = ' '.join(KnowledgeChunk.objects.filter(organization=self.org).values_list('content', flat=True))
        self.assertIn('Skyline Residency payment plan', content)
        self.assertIn('Possession in December 2027', content)
        hits, _ = K.retrieve('when is possession at Skyline', market='PK', organization=self.org)
        self.assertIn('Skyline brochure', [h.chunk.title for h in hits])

    def test_pdf_with_scripts_is_refused_before_parsing(self):
        from tests.test_document_uploads import _pdf
        with mock.patch('pypdf.PdfReader') as reader:
            r = self._upload(_pdf(b'<< /S /JavaScript /JS (app.alert(1)) >>'))
        self.assertEqual(r.status_code, 400)
        self.assertIn('scripts', str(r.data['file']))
        reader.assert_not_called()
        self.assertFalse(KnowledgeChunk.objects.exists())

    def test_pdf_without_text_layer_is_refused(self):
        import io as _io

        from reportlab.pdfgen import canvas
        buf = _io.BytesIO()
        c = canvas.Canvas(buf)
        c.rect(72, 72, 300, 300, fill=1)             # like a scan: drawn content, no text
        c.showPage()
        c.save()
        r = self._upload(buf.getvalue())
        self.assertEqual(r.status_code, 400)
        self.assertIn('no text layer', str(r.data['file']))

    def test_unreadable_or_fake_pdf_is_refused(self):
        r = self._upload(b'%PDF-1.7\nnot really a pdf\n%%EOF\n')
        self.assertEqual(r.status_code, 400, r.data)
        r = self._upload(b'plain text pretending', name='x.pdf')
        self.assertEqual(r.status_code, 400, r.data)
        self.assertFalse(KnowledgeChunk.objects.exists())

    def test_page_and_size_limits(self):
        from apps.ai import knowledge_files
        with mock.patch.object(knowledge_files, 'MAX_PDF_PAGES', 1):
            r = self._upload(_text_pdf('one', 'two'))
        self.assertIn('pages', str(r.data['file']))
        with override_settings(KNOWLEDGE_ORG_MAX_CHARS=20):
            r = self._upload(_text_pdf('a long line of brochure text', 'and more'))
        self.assertIn('characters', str(r.data['file']))

    def test_other_extensions_are_refused(self):
        r = self._upload(b'MZ\x90\x00', name='brochure.exe')
        self.assertIn('.pdf', str(r.data['file']))
