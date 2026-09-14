"""Layer read tools."""

from typing import Any

from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import Config
from geo_osiris_mcp.errors import GeoHubError
from geo_osiris_mcp.security import (
    require_staging,
    validate_geometry_types,
    validate_limit,
    validate_mapping,
    validate_optional_text,
    validate_slug,
    validate_text,
    validate_uuid,
)
from geo_osiris_mcp.tools import guard, with_metadata

LAYER_SUMMARY_FIELDS = (
    "id",
    "slug",
    "name",
    "category",
    "mode",
    "enabled",
    "feature_count",
    "revision",
    "data_updated_at",
)


def register(mcp, client: GeoHubClient, config: Config) -> None:
    @mcp.tool
    def list_layers(limit: int = 100, cursor: str | None = None) -> dict:
        """List Geo Hub layers as compact summaries."""
        return guard(lambda: _list_layers(client, limit, cursor))

    @mcp.tool
    def get_layer(layer_id: str) -> dict:
        """Return the complete generic configuration for one layer."""
        return guard(lambda: _get_layer(client, layer_id))


def _list_layers(client: GeoHubClient, limit: int, cursor: str | None) -> dict:
    params: dict[str, Any] = {"limit": validate_limit(limit)}
    if cursor:
        params["cursor"] = cursor
    data = client.get("/api/v1/admin/layers", params=params)
    items = [
        {field: layer.get(field) for field in LAYER_SUMMARY_FIELDS}
        for layer in data.get("items", [])
    ]
    next_cursor = data.get("next_cursor")
    return {
        "items": items,
        "next_cursor": next_cursor,
        "has_more": next_cursor is not None,
    }


def _get_layer(client: GeoHubClient, layer_id: str) -> dict:
    layer = client.get(f"/api/v1/admin/layers/{validate_uuid(layer_id, 'layer_id')}")
    return with_metadata(layer)


def register_staging(mcp, client: GeoHubClient, config: Config) -> None:
    @mcp.tool
    @require_staging(config.mode)
    def create_managed_layer(
        name: str,
        slug: str,
        description: str | None = None,
        category: str = "custom",
        geometry_types: list[str] | None = None,
        enabled: bool = True,
        style: dict | None = None,
        metadata: dict | None = None,
    ) -> dict:
        """Create a generic managed layer. `mode` is always forced to managed."""
        return guard(
            lambda: _create_managed_layer(
                client,
                name,
                slug,
                description,
                category,
                geometry_types,
                enabled,
                style,
                metadata,
            )
        )

    @mcp.tool
    @require_staging(config.mode)
    def update_layer(
        layer_id: str,
        name: str | None = None,
        description: str | None = None,
        category: str | None = None,
        enabled: bool | None = None,
        style: dict | None = None,
        metadata: dict | None = None,
    ) -> dict:
        """Partially update a layer. Only supplied fields are sent.

        `style` and `metadata` follow Geo Hub semantics: when supplied they
        replace the stored value wholesale, they are not merged. Omitted fields
        (and `None` values) are left untouched.
        """
        return guard(
            lambda: _update_layer(
                client,
                layer_id,
                name,
                description,
                category,
                enabled,
                style,
                metadata,
            )
        )


def _create_managed_layer(
    client: GeoHubClient,
    name: str,
    slug: str,
    description: str | None,
    category: str,
    geometry_types: list[str] | None,
    enabled: bool,
    style: dict | None,
    metadata: dict | None,
) -> dict:
    body: dict[str, Any] = {
        "slug": validate_slug(slug),
        "name": validate_text(name, "name", max_length=200),
        "description": validate_optional_text(
            description, "description", max_length=10_000
        ),
        "category": validate_text(category, "category", max_length=50),
        "geometry_types": validate_geometry_types(
            geometry_types if geometry_types is not None else ["Point"]
        ),
        "enabled": enabled,
        "mode": "managed",
        "style": validate_mapping(style if style is not None else {}, "style"),
        "metadata_": validate_mapping(
            metadata if metadata is not None else {}, "metadata"
        ),
    }
    created = client.post("/api/v1/admin/layers", json_body=body)
    detail = client.get(f"/api/v1/admin/layers/{created['id']}")
    return {
        "id": detail.get("id"),
        "slug": detail.get("slug"),
        "name": detail.get("name"),
        "mode": detail.get("mode"),
        "enabled": detail.get("enabled"),
        "revision": detail.get("revision"),
        "data_updated_at": detail.get("data_updated_at"),
    }


def _update_layer(
    client: GeoHubClient,
    layer_id: str,
    name: str | None,
    description: str | None,
    category: str | None,
    enabled: bool | None,
    style: dict | None,
    metadata: dict | None,
) -> dict:
    layer_uuid = validate_uuid(layer_id, "layer_id")
    body: dict[str, Any] = {}
    if name is not None:
        body["name"] = validate_text(name, "name", max_length=200)
    if description is not None:
        body["description"] = description
    if category is not None:
        body["category"] = validate_text(category, "category", max_length=50)
    if enabled is not None:
        body["enabled"] = enabled
    if style is not None:
        body["style"] = validate_mapping(style, "style")
    if metadata is not None:
        body["metadata_"] = validate_mapping(metadata, "metadata")
    if not body:
        raise GeoHubError("invalid_input", detail="no fields to update")

    client.patch(f"/api/v1/admin/layers/{layer_uuid}", json_body=body)
    detail = client.get(f"/api/v1/admin/layers/{layer_uuid}")
    return {
        "id": detail.get("id"),
        "slug": detail.get("slug"),
        "name": detail.get("name"),
        "description": detail.get("description"),
        "category": detail.get("category"),
        "mode": detail.get("mode"),
        "enabled": detail.get("enabled"),
        "style": detail.get("style"),
        "metadata": detail.get("metadata_"),
        "revision": detail.get("revision"),
        "data_updated_at": detail.get("data_updated_at"),
    }
