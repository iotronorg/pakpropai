"""
A pgvector column without the ``pgvector`` Python package (T-4040c, ADR-080).

Values are lists of floats; the database stores ``vector(N)``. ``CosineDistance`` is the
``<=>`` operator, which the HNSW ``vector_cosine_ops`` index serves.
"""
from django.db import models


def to_literal(values) -> str:
    return '[' + ','.join(repr(float(v)) for v in values) + ']'


class VectorField(models.Field):
    description = 'pgvector vector'

    def __init__(self, *args, dimensions: int, **kwargs):
        self.dimensions = dimensions
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        kwargs['dimensions'] = self.dimensions
        return name, path, args, kwargs

    def db_type(self, connection):
        return f'vector({self.dimensions})'

    def get_db_prep_value(self, value, connection, prepared=False):
        if value is None:
            return None
        if len(value) != self.dimensions:
            raise ValueError(f'expected {self.dimensions} dimensions, got {len(value)}')
        return to_literal(value)

    def from_db_value(self, value, expression, connection):
        if value is None or isinstance(value, list):
            return value
        return [float(v) for v in value.strip('[]').split(',') if v]


class CosineDistance(models.Func):
    """``field <=> query`` (0 = same direction, 2 = opposite)."""
    arg_joiner = ' <=> '
    template = '%(expressions)s'
    output_field = models.FloatField()

    def __init__(self, field, query, dimensions):
        super().__init__(models.F(field) if isinstance(field, str) else field,
                         models.Value(list(query), output_field=VectorField(dimensions=dimensions)))

    def as_sql(self, compiler, connection, **extra):
        sql, params = super().as_sql(compiler, connection, **extra)
        lhs, rhs = sql.rsplit(' <=> ', 1)
        return f'({lhs} <=> {rhs}::vector)', params
