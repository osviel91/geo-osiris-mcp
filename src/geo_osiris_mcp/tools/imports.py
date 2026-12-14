"""Import read tools."""

import json
from typing import Any

from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import Config
from geo_osiris_mcp.errors import GeoHubError
from geo_osiris_mcp.security import (
    require_staging,
    validate_choice,
    validate_limit,
    validate_optional_text,
    validate_row_number,
    validate_size,
    validate_text,
    validate_uuid,
)
from geo_osiris_mcp.tools import guard

IMPORT_STATES = {"valid", "invalid", "candidate"}
PROPERTY_TYPES = {"string", "number", "integer", "boolean", "json"}
RESOLUTIONS = {"skip", "import_anyway"}
PUBLICATION_STATUSES = {"draft", "published"}

MAX_CONTENT_CHARS = 5_000_000
MAX_IMPORT_ROWS = 10_000
MAX_BATCH_IMPORTS = 20
MAX_FILENAME_CHARS = 255
MAX_SOURCE_NAME_CHARS = 200


def register(mcp, client: GeoHubClient, config: Config) -> None:
    @mcp.tool
    def list_imports(
        layer_id: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict:
        """List staged imports, optionally filtered by layer."""
        return guard(lambda: _list_imports(client, layer_id, limit, cursor))

    @mcp.tool
    def get_import(import_id: str) -> dict:
        """Return one import summary with its CSV mapping."""
        return guard(lambda: _get_import(client, import_id))

    @mcp.tool
    def list_import_rows(
        import_id: str,
        limit: int = 100,
        cursor: str | None = None,
        state: str | None = None,
    ) -> dict:
        """List import rows, optionally filtered by state (valid/invalid/candidate)."""
        return guard(lambda: _list_import_rows(client, import_id, limit, cursor, state))


def compact_import(data: dict) -> dict:
    return {
        "id": data.get("id"),
        "layer_id": data.get("layer_id"),
        "filename": data.get("filename"),
        "format": data.get("format"),
        "status": data.get("status"),
        "total_count": data.get("row_count"),
        "valid_count": data.get("valid_count"),
        "invalid_count": data.get("invalid_count"),
        "candidate_count": data.get("candidate_count"),
        "resolved_candidate_count": data.get("resolved_candidate_count"),
        "unresolved_candidate_count": data.get("unresolved_candidate_count"),
        "mapping_version": data.get("mapping_version"),
        "created_at": data.get("created_at"),
        "committed_at": data.get("committed_at"),
    }


def _list_imports(
    client: GeoHubClient, layer_id: str | None, limit: int, cursor: str | None
) -> dict:
    params: dict[str, Any] = {"limit": validate_limit(limit)}
    if layer_id:
        params["layer_id"] = validate_uuid(layer_id, "layer_id")
    if cursor:
        params["cursor"] = cursor
    data = client.get("/api/v1/admin/imports", params=params)
    items = [compact_import(item) for item in data.get("items", [])]
    next_cursor = data.get("next_cursor")
    return {
        "items": items,
        "next_cursor": next_cursor,
        "has_more": next_cursor is not None,
    }


def _get_import(client: GeoHubClient, import_id: str) -> dict:
    data = client.get(f"/api/v1/admin/imports/{validate_uuid(import_id, 'import_id')}")
    summary = compact_import(data)
    summary.update(
        {
            "csv_mapping": data.get("csv_mapping"),
            "csv_headers": data.get("csv_headers"),
            "source_name": data.get("source_name"),
            "source_url": data.get("source_url"),
            "cancelled_at": data.get("cancelled_at"),
        }
    )
    return summary


def _list_import_rows(
    client: GeoHubClient,
    import_id: str,
    limit: int,
    cursor: str | None,
    state: str | None,
) -> dict:
    params: dict[str, Any] = {"limit": validate_limit(limit)}
    if cursor:
        params["cursor"] = cursor
    if state is not None:
        params["state"] = validate_choice(state, IMPORT_STATES, "state")
    import_uuid = validate_uuid(import_id, "import_id")
    data = client.get(f"/api/v1/admin/imports/{import_uuid}/rows", params=params)
    items = [_compact_row(row) for row in data.get("items", [])]
    next_cursor = data.get("next_cursor")
    return {
        "items": items,
        "next_cursor": next_cursor,
        "has_more": next_cursor is not None,
    }


def _compact_row(row: dict) -> dict:
    return {
        "row_number": row.get("row_number"),
        "external_id": row.get("external_id"),
        "geometry": row.get("geometry"),
        "properties": row.get("properties"),
        "validation_error": row.get("validation_error"),
        "candidate_feature_ids": row.get("candidate_feature_ids", []),
        "candidate_matches": [
            {"feature_id": match.get("feature_id"), "reasons": match.get("reasons", [])}
            for match in row.get("candidate_matches", [])
        ],
        "resolution": row.get("resolution"),
        "resolved_at": row.get("resolved_at"),
    }


def register_staging(mcp, client: GeoHubClient, config: Config) -> None:
    @mcp.tool
    @require_staging(config.mode)
    def stage_csv_import(
        layer_id: str,
        filename: str,
        csv_content: str,
        mapping: dict,
        source_name: str | None = None,
        source_url: str | None = None,
    ) -> dict:
        """Stage inline CSV content. Geo Hub owns parsing and validation.

        `mapping` supports v1 column strings and v2 `{column, type}` descriptors;
        it is forwarded unchanged. Staging never resolves duplicate candidates.
        """
        return guard(
            lambda: _stage_csv_import(
                client,
                layer_id,
                filename,
                csv_content,
                mapping,
                source_name,
                source_url,
            )
        )

    @mcp.tool
    @require_staging(config.mode)
    def stage_geojson_import(
        layer_id: str,
        filename: str,
        geojson_content: str,
        source_name: str | None = None,
        source_url: str | None = None,
    ) -> dict:
        """Stage inline GeoJSON FeatureCollection content. Geo Hub owns validation."""
        return guard(
            lambda: _stage_geojson_import(
                client, layer_id, filename, geojson_content, source_name, source_url
            )
        )

    @mcp.tool
    @require_staging(config.mode)
    def resolve_import_row(
        import_id: str,
        row_number: int,
        resolution: str,
    ) -> dict:
        """Resolve one duplicate candidate row: skip or import_anyway.

        Only these two Geo Hub semantics exist; staging never resolves rows
        automatically.
        """
        return guard(
            lambda: _resolve_import_row(client, import_id, row_number, resolution)
        )

    @mcp.tool
    @require_staging(config.mode)
    def request_import_publication(import_id: str, status: str) -> dict:
        """Request human approval to publish a staged import.

        Creates a pending approval request bound to the current import snapshot.
        A human must approve it in Geo Admin; this tool cannot approve, publish,
        or execute the publisher.
        """
        return guard(lambda: _request_import_publication(client, import_id, status))

    @mcp.tool
    @require_staging(config.mode)
    def request_import_batch_publication(import_ids: list[str], status: str) -> dict:
        """Request one human approval for an explicit batch of imports.

        This only creates a pending approval request. A human must approve it
        in Geo Admin and a human must separately invoke the isolated publisher.
        This tool cannot approve, commit, or enable any layer.
        """
        return guard(
            lambda: _request_import_batch_publication(client, import_ids, status)
        )


def _stage_csv_import(
    client: GeoHubClient,
    layer_id: str,
    filename: str,
    csv_content: str,
    mapping: dict,
    source_name: str | None,
    source_url: str | None,
) -> dict:
    layer_uuid = validate_uuid(layer_id, "layer_id")
    body = _import_body(
        layer_uuid,
        filename,
        csv_content,
        source_name,
        source_url,
    )
    body["format"] = "csv"
    body["csv_mapping"] = _validate_csv_mapping(mapping)
    _reject_oversized_csv(csv_content)
    created = client.post("/api/v1/admin/imports", json_body=body)
    return _stage_summary(client, created["id"])


def _stage_geojson_import(
    client: GeoHubClient,
    layer_id: str,
    filename: str,
    geojson_content: str,
    source_name: str | None,
    source_url: str | None,
) -> dict:
    layer_uuid = validate_uuid(layer_id, "layer_id")
    _validate_geojson(geojson_content)
    body = _import_body(
        layer_uuid,
        filename,
        geojson_content,
        source_name,
        source_url,
    )
    body["format"] = "geojson"
    created = client.post("/api/v1/admin/imports", json_body=body)
    return _stage_summary(client, created["id"])


def _resolve_import_row(
    client: GeoHubClient, import_id: str, row_number: int, resolution: str
) -> dict:
    import_uuid = validate_uuid(import_id, "import_id")
    row = validate_row_number(row_number)
    resolution = validate_choice(resolution, RESOLUTIONS, "resolution")
    data = client.post(
        f"/api/v1/admin/imports/{import_uuid}/rows/{row}/resolution",
        json_body={"resolution": resolution},
    )
    return {
        "row_number": data.get("row_number"),
        "resolution": data.get("resolution"),
        "resolved_at": data.get("resolved_at"),
    }


def _request_import_publication(
    client: GeoHubClient, import_id: str, status: str
) -> dict:
    import_uuid = validate_uuid(import_id, "import_id")
    requested_status = validate_choice(status, PUBLICATION_STATUSES, "status")
    if requested_status is None:
        raise GeoHubError("invalid_input", detail="status is required")
    data = client.post(
        f"/api/v1/admin/imports/{import_uuid}/approval-request",
        json_body={"status": requested_status},
    )
    return {
        "approval_request_id": data.get("id"),
        "import_id": data.get("import_id"),
        "state": data.get("state"),
        "fingerprint": data.get("fingerprint"),
        "requested_at": data.get("requested_at"),
        "expires_at": data.get("expires_at"),
        "requested_status": data.get("requested_status"),
    }


def _request_import_batch_publication(
    client: GeoHubClient, import_ids: list[str], status: str
) -> dict:
    if not isinstance(import_ids, list) or not import_ids:
        raise GeoHubError("invalid_input", detail="import_ids must be a non-empty list")
    if len(import_ids) > MAX_BATCH_IMPORTS:
        raise GeoHubError(
            "invalid_input",
            detail=f"import_ids may contain at most {MAX_BATCH_IMPORTS} imports",
        )
    validated_ids = [
        validate_uuid(import_id, f"import_ids[{index}]")
        for index, import_id in enumerate(import_ids)
    ]
    if len(set(validated_ids)) != len(validated_ids):
        raise GeoHubError("invalid_input", detail="import_ids must be unique")
    requested_status = validate_choice(status, PUBLICATION_STATUSES, "status")
    if requested_status is None:
        raise GeoHubError("invalid_input", detail="status is required")
    data = client.post(
        "/api/v1/admin/import-batches/approval-request",
        json_body={"import_ids": validated_ids, "status": requested_status},
    )
    items = data.get("items")
    if not isinstance(items, list):
        items = []
    item_fields = (
        "import_id",
        "fingerprint",
        "layer_id",
        "layer_slug",
        "layer_name",
        "filename",
        "row_count",
        "invalid_count",
        "candidate_count",
        "unresolved_candidate_count",
    )
    return {
        "batch_id": data.get("id"),
        "state": data.get("state"),
        "requested_status": data.get("requested_status"),
        "fingerprint": data.get("fingerprint"),
        "requested_at": data.get("requested_at"),
        "expires_at": data.get("expires_at"),
        "item_count": len(items) if items else len(validated_ids),
        "items": [
            {field: item.get(field) for field in item_fields}
            for item in items
            if isinstance(item, dict)
        ],
    }


def _import_body(
    layer_uuid: str,
    filename: str,
    content: str,
    source_name: str | None,
    source_url: str | None,
) -> dict:
    body: dict[str, Any] = {
        "layer_id": layer_uuid,
        "filename": validate_text(filename, "filename", max_length=MAX_FILENAME_CHARS),
        "content": validate_size(content, "content", max_length=MAX_CONTENT_CHARS),
    }
    if source_name is not None:
        body["source_name"] = validate_optional_text(
            source_name, "source_name", max_length=MAX_SOURCE_NAME_CHARS
        )
    if source_url is not None:
        body["source_url"] = source_url
    return body


def _validate_csv_mapping(mapping: object) -> dict:
    if not isinstance(mapping, dict):
        raise GeoHubError("invalid_input", detail="mapping must be an object")
    latitude = mapping.get("latitude")
    longitude = mapping.get("longitude")
    for field, value in (("latitude", latitude), ("longitude", longitude)):
        if not isinstance(value, str) or not value:
            raise GeoHubError(
                "invalid_input", detail=f"mapping.{field} must be a header name"
            )
    external_id = mapping.get("external_id")
    if external_id is not None and (
        not isinstance(external_id, str) or not external_id
    ):
        raise GeoHubError(
            "invalid_input", detail="mapping.external_id must be a header name or null"
        )
    properties = mapping.get("properties")
    if properties is None:
        properties = {}
    if not isinstance(properties, dict):
        raise GeoHubError(
            "invalid_input", detail="mapping.properties must be an object"
        )
    for name, specification in properties.items():
        if not isinstance(name, str) or not name:
            raise GeoHubError(
                "invalid_input", detail="mapping property names must be non-empty"
            )
        if isinstance(specification, str):
            if not specification:
                raise GeoHubError(
                    "invalid_input",
                    detail=f"mapping.properties.{name} must be a header name",
                )
        elif isinstance(specification, dict):
            column = specification.get("column")
            if not isinstance(column, str) or not column:
                raise GeoHubError(
                    "invalid_input",
                    detail=f"mapping.properties.{name}.column must be a header name",
                )
            property_type = specification.get("type")
            if property_type is not None and property_type not in PROPERTY_TYPES:
                raise GeoHubError(
                    "invalid_input",
                    detail=f"mapping.properties.{name}.type must be one of "
                    f"{sorted(PROPERTY_TYPES)}",
                )
        else:
            raise GeoHubError(
                "invalid_input",
                detail=f"mapping.properties.{name} must be a column string or object",
            )
    return mapping


def _reject_oversized_csv(content: str) -> None:
    # ponytail: newline count is an upper-bound pre-check, not a parser; quoted
    # newlines count too, and Geo Hub remains authoritative for the real count.
    if content.count("\n") > MAX_IMPORT_ROWS:
        raise GeoHubError(
            "invalid_input",
            detail=f"CSV exceeds {MAX_IMPORT_ROWS} rows",
        )


def _validate_geojson(content: str) -> None:
    try:
        document = json.loads(content)
    except (TypeError, ValueError) as error:
        raise GeoHubError("invalid_input", detail=f"invalid GeoJSON: {error}") from None
    if not isinstance(document, dict):
        raise GeoHubError("invalid_input", detail="GeoJSON must be an object")
    if document.get("type") != "FeatureCollection":
        raise GeoHubError("invalid_input", detail="GeoJSON must be a FeatureCollection")
    if not isinstance(document.get("features"), list):
        raise GeoHubError("invalid_input", detail="GeoJSON features must be an array")


def _stage_summary(client: GeoHubClient, import_id: str) -> dict:
    data = client.get(f"/api/v1/admin/imports/{import_id}")
    return {
        "import_id": data.get("id"),
        "status": data.get("status"),
        "total": data.get("row_count"),
        "valid": data.get("valid_count"),
        "invalid": data.get("invalid_count"),
        "candidate_count": data.get("candidate_count"),
        "resolved_candidate_count": data.get("resolved_candidate_count"),
        "unresolved_candidate_count": data.get("unresolved_candidate_count"),
        "mapping_version": data.get("mapping_version"),
    }
