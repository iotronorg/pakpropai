# T-4040c (ADR-080): knowledge chunks with pgvector embeddings, on the primary database only
# (the model_name hints let apps.infra.db_router skip regional clusters, which need not have pgvector).
# The database image must provide the extension: docker/Dockerfile.db (ADR-079).

import apps.ai.vector
import django.db.models.deletion
from django.db import migrations, models


HINTS = {'model_name': 'knowledgechunk'}

# The table is new and empty, so plain CREATE INDEX is instant.
INDEXES = (
    'CREATE INDEX knowledge_embedding_hnsw ON ai_knowledge_chunks USING hnsw (embedding vector_cosine_ops)',
    "CREATE INDEX knowledge_fts_gin ON ai_knowledge_chunks USING gin "
    "(to_tsvector('simple', title || ' ' || section || ' ' || content))",
)


class Migration(migrations.Migration):

    dependencies = [
        ('ai', '0012_comparison_narrative_type'),
        ('organizations', '0028_owner_projection_help'),
    ]

    operations = [
        migrations.RunSQL('CREATE EXTENSION IF NOT EXISTS vector', reverse_sql=migrations.RunSQL.noop,
                          hints=HINTS),
        migrations.CreateModel(
            name='KnowledgeChunk',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('market', models.CharField(db_index=True, max_length=2)),
                ('language', models.CharField(default='en', max_length=8)),
                ('source', models.CharField(help_text='Stable source key, e.g. market.PK.knowledge or a file name', max_length=200)),
                ('title', models.CharField(help_text='Shown in citations', max_length=200)),
                ('section', models.CharField(blank=True, max_length=200)),
                ('position', models.PositiveIntegerField(default=0)),
                ('version', models.PositiveIntegerField(default=1)),
                ('effective_date', models.DateField(blank=True, null=True)),
                ('review_by', models.DateField(blank=True, help_text='After this date answers say it may be outdated', null=True)),
                ('content', models.TextField()),
                ('content_sha256', models.CharField(max_length=64)),
                ('embedding', apps.ai.vector.VectorField(blank=True, dimensions=768, null=True)),
                ('embedding_model', models.CharField(blank=True, max_length=80)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('organization', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='knowledge_chunks', to='organizations.organization')),
            ],
            options={
                'db_table': 'ai_knowledge_chunks',
                'ordering': ('source', 'position'),
                'constraints': [models.UniqueConstraint(fields=('market', 'organization', 'source', 'position'), name='knowledge_chunk_position_uniq', nulls_distinct=False)],
            },
        ),
        migrations.RunSQL(list(INDEXES), reverse_sql=['DROP INDEX knowledge_embedding_hnsw',
                                                      'DROP INDEX knowledge_fts_gin'], hints=HINTS),
    ]
