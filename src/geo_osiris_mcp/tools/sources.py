"""External source read tools (read-only; no sync)."""

from typing import Any

from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import Config
from geo_osiris_mcp.security import validate_limit, validate_uuid
from geo_osiris_mcp.tools import guard

SOURCE_FIELDS = (
    "id",
    "layer_id",
    "slug",
    "adapter",
    "dataset_id",
    "endpoint",
    "enabled",
    "status",
    "last_attempt_at",
    "last_success_at",
    "last_error",
)


def register(mcp, client: GeoHubClient, config: Config) -> None:
    @mcp.tool
    def list_sources(limit: int = 100, cursor: str | None = None) -> dict:
        """List configured external sources."""
        return guard(lambda: _list_sources(client, limit, cursor))

    @mcp.tool
    def get_source(source_id: str) -> dict:
        """Return one external source's configuration and health."""
        return guard(lambda: _get_source(client, source_id))


def compact_source(source: dict) -> dict:
    return {field: source.get(field) for field in SOURCE_FIELDS}


def _list_sources(client: GeoHubClient, limit: int, cursor: str | None) -> dict:
    params: dict[str, Any] = {"limit": validate_limit(limit)}
    if cursor:
        params["cursor"] = cursor
    data = client.get("/api/v1/admin/sources", params=params)
    items = [compact_source(item) for item in data.get("items", [])]
    next_cursor = data.get("next_cursor")
    return {
        "items": items,
        "next_cursor": next_cursor,
        "has_more": next_cursor is not None,
    }


def _get_source(client: GeoHubClient, source_id: str) -> dict:
    data = client.get(f"/api/v1/admin/sources/{validate_uuid(source_id, 'source_id')}")
    return compact_source(data)
