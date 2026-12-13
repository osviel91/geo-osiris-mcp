"""Feature read tools."""

from typing import Any

from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import Config
from geo_osiris_mcp.security import (
    require_staging,
    validate_choice,
    validate_geometry,
    validate_limit,
    validate_mapping,
    validate_optional_text,
    validate_publishable_status,
    validate_uuid,
)
from geo_osiris_mcp.tools import guard, with_metadata

FEATURE_STATUSES = {"draft", "published", "stale", "archived"}
STAGING_STATUSES = {"draft", "stale"}
SOURCE_TYPES = {"manual", "import", "agent", "external"}
DEFAULT_SOURCE_TYPE = "agent"

FEATURE_SUMMARY_FIELDS = (
    "id",
    "external_id",
    "status",
    "geometry",
    "properties",
    "updated_at",
)


def register(mcp, client: GeoHubClient, config: Config) -> None:
    @mcp.tool
    def list_features(
        layer_id: str,
        limit: int = 100,
        cursor: str | None = None,
        status: str | None = None,
    ) -> dict:
        """List compact feature summaries for a layer.

        Omitting `status` preserves the Geo Hub default (non-archived features).
        """
        return guard(lambda: _list_features(client, layer_id, limit, cursor, status))

    @mcp.tool
    def get_feature(feature_id: str) -> dict:
        """Return one feature in full, including its ordered provenance."""
        return guard(lambda: _get_feature(client, feature_id))


def _list_features(
    client: GeoHubClient,
    layer_id: str,
    limit: int,
    cursor: str | None,
    status: str | None,
) -> dict:
    params: dict[str, Any] = {"limit": validate_limit(limit)}
    if cursor:
        params["cursor"] = cursor
    if status is not None:
        params["status"] = validate_choice(status, FEATURE_STATUSES, "status")
    layer_uuid = validate_uuid(layer_id, "layer_id")
    data = client.get(f"/api/v1/admin/layers/{layer_uuid}/features", params=params)
    items = [
        {field: feature.get(field) for field in FEATURE_SUMMARY_FIELDS}
        for feature in data.get("items", [])
    ]
    next_cursor = data.get("next_cursor")
    return {
        "items": items,
        "next_cursor": next_cursor,
        "has_more": next_cursor is not None,
    }


def _get_feature(client: GeoHubClient, feature_id: str) -> dict:
    feature = client.get(
        f"/api/v1/admin/features/{validate_uuid(feature_id, 'feature_id')}"
    )
    feature["provenance"] = [
        with_metadata(record) for record in feature.get("provenance", [])
    ]
    return feature


def register_staging(mcp, client: GeoHubClient, config: Config) -> None:
    @mcp.tool
    @require_staging(config.mode)
    def create_feature(
        layer_id: str,
        geometry: dict,
        properties: dict | None = None,
        external_id: str | None = None,
        status: str = "draft",
        source_type: str = DEFAULT_SOURCE_TYPE,
        source_name: str | None = None,
        source_url: str | None = None,
        source_record_id: str | None = None,
    ) -> dict:
        """Create a managed feature. Only draft/stale are allowed in Phase 6A."""
        return guard(
            lambda: _create_feature(
                client,
                layer_id,
                geometry,
                properties,
                external_id,
                status,
                source_type,
                source_name,
                source_url,
                source_record_id,
            )
        )


def _create_feature(
    client: GeoHubClient,
    layer_id: str,
    geometry: dict,
    properties: dict | None,
    external_id: str | None,
    status: str,
    source_type: str,
    source_name: str | None,
    source_url: str | None,
    source_record_id: str | None,
) -> dict:
    layer_uuid = validate_uuid(layer_id, "layer_id")
    body: dict[str, Any] = {
        "geometry": validate_geometry(geometry),
        "properties": validate_mapping(
            properties if properties is not None else {}, "properties"
        ),
        "status": validate_publishable_status(status, STAGING_STATUSES),
        "source_type": validate_choice(source_type, SOURCE_TYPES, "source_type")
        or DEFAULT_SOURCE_TYPE,
    }
    if external_id is not None:
        body["external_id"] = validate_optional_text(
            external_id, "external_id", max_length=200
        )
    if source_name is not None:
        body["source_name"] = validate_optional_text(
            source_name, "source_name", max_length=200
        )
    if source_url is not None:
        body["source_url"] = source_url
    if source_record_id is not None:
        body["source_record_id"] = validate_optional_text(
            source_record_id, "source_record_id", max_length=200
        )
    created = client.post(f"/api/v1/admin/layers/{layer_uuid}/features", json_body=body)
    return _feature_evidence(client, created["id"])


def _feature_evidence(client: GeoHubClient, feature_id: str) -> dict:
    feature = client.get(f"/api/v1/admin/features/{feature_id}")
    return {
        "id": feature.get("id"),
        "layer_id": feature.get("layer_id"),
        "external_id": feature.get("external_id"),
        "status": feature.get("status"),
        "geometry": feature.get("geometry"),
        "properties": feature.get("properties"),
        "updated_at": feature.get("updated_at"),
    }
