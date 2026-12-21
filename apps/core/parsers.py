"""JSON parser for the API (QA-BE-005)."""
from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser


class ObjectJSONParser(JSONParser):
    """
    Every operation in the schema takes a JSON object. A list, string, number or null body is
    refused here with 400, so views, throttles and serializers that call ``request.data.get()``
    never see one (they raised AttributeError, a 500 the client caused).
    """

    def parse(self, stream, media_type=None, parser_context=None):
        data = super().parse(stream, media_type, parser_context)
        if not isinstance(data, dict):
            raise ParseError('JSON parse error - the request body must be a JSON object.')
        return data
