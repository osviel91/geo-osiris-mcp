"""Shared helpers for tool modules."""

import json
from typing import Any

from fastmcp.exceptions import ToolError

from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.errors import GeoHubError

MAX_SOURCE_PAGES = 5
MAX_LAYER_PAGES = 10


def guard(func):
    """Run a tool body, converting GeoHubError into a structured ToolError."""
    try:
        return func()
    except GeoHubError as error:
        raise ToolError(json.dumps(error.to_payload())) from None


def page(items_key: str = "items"):
    """Build the standard {items, next_cursor, has_more} envelope."""

    def build(data: dict) -> dict:
        next_cursor = data.get("next_cursor")
        return {
            items_key: data.get(items_key, []),
            "next_cursor": next_cursor,
            "has_more": next_cursor is not None,
        }

    return build


def list_all(
    client: GeoHubClient,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    max_pages: int = MAX_SOURCE_PAGES,
) -> tuple[list[dict], bool]:
    """Follow opaque cursors up to a bounded number of pages.

    Returns (items, truncated). Never decodes a cursor.
    """
    base = dict(params or {})
    collected: list[dict] = []
    cursor: str | None = None
    for _ in range(max_pages):
        query = dict(base)
        if cursor:
            query["cursor"] = cursor
        data = client.get(path, params=query)
        collected.extend(data.get("items", []))
        cursor = data.get("next_cursor")
        if not cursor:
            return collected, False
    return collected, True


def with_metadata(obj: dict) -> dict:
    """Rename the API's `metadata_` key to the agent-facing `metadata`."""
    if not isinstance(obj, dict):
        return obj
    result = dict(obj)
    if "metadata_" in result:
        result["metadata"] = result.pop("metadata_")
    return result
