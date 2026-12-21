"""
Typed reads of request-body fields for views that do not use a serializer (QA-BE-009).

A JSON body can carry any type in any field. ``(request.data.get('x') or '').strip()`` raised
AttributeError for a number, list or object (500); these helpers answer 400 with the field name.

    phone = text(request.data, 'phone')
    ids = uuid_list(request.data, 'ids')
"""
import uuid

from rest_framework.exceptions import ValidationError


def text(data, name: str, default: str = '', *, strip: bool = True) -> str:
    """A text field; missing or null → ``default``; any other type → 400."""
    value = data.get(name) if hasattr(data, 'get') else None
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValidationError({name: ['Must be text.']})
    return value.strip() if strip else value


def uuid_list(data, name: str) -> list[str]:
    """A list of UUID strings; missing or null → ``[]``; anything else → 400."""
    value = data.get(name) if hasattr(data, 'get') else None
    if value is None:
        return []
    error = ValidationError({name: ['Must be a list of ids.']})
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise error
    try:
        return [str(uuid.UUID(v)) for v in value]
    except ValueError:
        raise error from None
