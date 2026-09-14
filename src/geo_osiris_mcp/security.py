"""Secret redaction, input validation, and the staging invocation guard."""

import functools
import re
import uuid
from collections.abc import Callable

from geo_osiris_mcp.errors import GeoHubError

MAX_LIMIT = 500
MIN_LIMIT = 1
SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")

_REDACTED = "***"


def redact(text: str, *secrets: str) -> str:
    """Remove secrets and authorization material from a string bound for logs/errors."""
    if not text:
        return text
    for secret in secrets:
        if secret:
            text = text.replace(secret, _REDACTED)
    return re.sub(
        r"(?i)\bauthorization\s*[:=]\s*\S+", f"Authorization: {_REDACTED}", text
    )


def validate_limit(limit: int, *, maximum: int = MAX_LIMIT) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise GeoHubError("invalid_input", detail="limit must be an integer")
    if limit < MIN_LIMIT:
        raise GeoHubError("invalid_input", detail="limit must be positive")
    return min(limit, maximum)


def validate_uuid(value: str, field: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError) as error:
        raise GeoHubError("invalid_input", detail=f"{field} must be a UUID") from error


def validate_slug(value: str, field: str = "slug") -> str:
    if not isinstance(value, str) or not SLUG_PATTERN.match(value):
        raise GeoHubError(
            "invalid_input",
            detail=f"{field} must match {SLUG_PATTERN.pattern}",
        )
    return value


def validate_choice(value: str | None, allowed: set[str], field: str) -> str | None:
    if value is None:
        return None
    if value not in allowed:
        raise GeoHubError(
            "invalid_input", detail=f"{field} must be one of {sorted(allowed)}"
        )
    return value


def validate_text(value: str, field: str, *, max_length: int) -> str:
    if not isinstance(value, str) or not value:
        raise GeoHubError("invalid_input", detail=f"{field} must be a non-empty string")
    if len(value) > max_length:
        raise GeoHubError(
            "invalid_input", detail=f"{field} must be at most {max_length} characters"
        )
    return value


def validate_optional_text(
    value: str | None, field: str, *, max_length: int
) -> str | None:
    if value is None:
        return None
    return validate_text(value, field, max_length=max_length)


def validate_mapping(value: object, field: str) -> dict:
    if not isinstance(value, dict):
        raise GeoHubError("invalid_input", detail=f"{field} must be an object")
    return value


def validate_geometry_types(value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise GeoHubError(
            "invalid_input", detail="geometry_types must be a non-empty list"
        )
    for item in value:
        if not isinstance(item, str) or not item:
            raise GeoHubError(
                "invalid_input",
                detail="geometry_types entries must be non-empty strings",
            )
    return value


def validate_geometry(value: object) -> dict:
    if not isinstance(value, dict) or "type" not in value or "coordinates" not in value:
        raise GeoHubError(
            "invalid_input",
            detail="geometry must be a GeoJSON object with type and coordinates",
        )
    return value


def validate_publishable_status(
    value: str | None, allowed: set[str], field: str = "status"
) -> str | None:
    """Reject publication/archive transitions locally, before any HTTP request."""
    if value in {"published", "archived"}:
        raise GeoHubError(
            "publication_blocked",
            detail=f"{field}={value} is not available in Phase 6A",
        )
    return validate_choice(value, allowed, field)


def validate_row_number(value: int, field: str = "row_number") -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise GeoHubError("invalid_input", detail=f"{field} must be a positive integer")
    return value


def validate_size(value: str, field: str, *, max_length: int) -> str:
    if not isinstance(value, str) or not value:
        raise GeoHubError("invalid_input", detail=f"{field} must be a non-empty string")
    if len(value) > max_length:
        raise GeoHubError(
            "invalid_input", detail=f"{field} exceeds {max_length} characters"
        )
    return value


def ensure_staging(mode: str) -> None:
    if mode != "staging":
        raise GeoHubError("forbidden", detail="staging mode is required for this tool")


def require_staging(mode: str) -> Callable:
    """Invocation guard for staging tools: re-check mode even if registration was
    bypassed."""

    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            ensure_staging(mode)
            return func(*args, **kwargs)

        return wrapper

    return decorator
