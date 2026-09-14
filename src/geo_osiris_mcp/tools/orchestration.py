"""Orchestration tools: bounded composition of existing read and staging calls."""

import csv
import io
import json
import math
import re
from typing import Any

from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import Config
from geo_osiris_mcp.errors import GeoHubError
from geo_osiris_mcp.security import (
    ensure_staging,
    validate_size,
    validate_slug,
    validate_text,
    validate_uuid,
)
from geo_osiris_mcp.tools import MAX_LAYER_PAGES, guard, list_all
from geo_osiris_mcp.tools.imports import (
    MAX_CONTENT_CHARS,
    MAX_FILENAME_CHARS,
    _compact_row,
    _stage_csv_import,
    _stage_geojson_import,
    _validate_csv_mapping,
    _validate_geojson,
    compact_import,
)
from geo_osiris_mcp.tools.sources import compact_source

LATEST_IMPORTS = 5
MAX_CANDIDATE_PREVIEW = 10
INFERENCE_SAMPLE_ROWS = 50
MAX_ADVISORY_FEATURES = 500
MAX_ADVISORY_MATCHES = 20

LATITUDE_ALIASES = ("latitude", "lat", "y")
LONGITUDE_ALIASES = ("longitude", "lon", "lng", "long", "x")
EXTERNAL_ID_ALIASES = ("external_id", "source_record_id", "id")

_INT_RE = re.compile(r"^[+-]?\d+$")
_NOT_STAGED_NOTE = (
    "Dataset has not been staged; duplicate evaluation is not authoritative."
)


def register(mcp, client: GeoHubClient, config: Config) -> None:
    @mcp.tool
    def inspect_layer(layer: str) -> dict:
        """Bounded operational summary for a layer, by UUID or slug."""
        return guard(lambda: _inspect_layer(client, layer))

    @mcp.tool
    def summarize_import(import_id: str) -> dict:
        """Import status and commit readiness from backend aggregate state."""
        return guard(lambda: _summarize_import(client, import_id))

    @mcp.tool
    def infer_csv_mapping(
        headers: list[str],
        sample_rows: list[list[str]] | None = None,
        desired_properties: list[str] | None = None,
    ) -> dict:
        """Deterministic, local CSV mapping inference. No network, no staging.

        Returns coordinates, an external_id guess, typed property mappings, a
        confidence map, and explanatory notes for ambiguous signals.
        """
        return guard(
            lambda: _infer_csv_mapping(headers, sample_rows, desired_properties)
        )

    @mcp.tool
    def compare_dataset_to_layer(
        layer_id: str,
        filename: str,
        csv_content: str | None = None,
        geojson_content: str | None = None,
        mapping: dict | None = None,
        stage: bool = False,
    ) -> dict:
        """Advisory dataset-vs-layer comparison.

        With stage=false it performs zero writes and reports advisory-only
        signals. With stage=true (staging mode only) it creates exactly one
        staging import and previews bounded candidates; it never resolves,
        commits, publishes, or archives.
        """
        return guard(
            lambda: _compare_dataset_to_layer(
                client,
                config,
                layer_id,
                filename,
                csv_content,
                geojson_content,
                mapping,
                stage,
            )
        )


def _inspect_layer(client: GeoHubClient, layer: str) -> dict:
    detail = _resolve_layer(client, layer)
    layer_id = detail.get("id")

    imports = client.get(
        "/api/v1/admin/imports",
        params={"layer_id": layer_id, "limit": LATEST_IMPORTS},
    )
    sources, sources_truncated = list_all(client, "/api/v1/admin/sources")
    related_sources = [
        compact_source(source)
        for source in sources
        if source.get("layer_id") == layer_id
    ]

    metadata = detail.get("metadata_") or {}
    return {
        "id": layer_id,
        "slug": detail.get("slug"),
        "name": detail.get("name"),
        "description": detail.get("description"),
        "category": detail.get("category"),
        "mode": detail.get("mode"),
        "enabled": detail.get("enabled"),
        "geometry_types": detail.get("geometry_types"),
        "feature_count": detail.get("feature_count"),
        "revision": detail.get("revision"),
        "data_updated_at": detail.get("data_updated_at"),
        "duplicate_detection": metadata.get("duplicate_detection"),
        "latest_imports": [compact_import(item) for item in imports.get("items", [])],
        "has_more_imports": imports.get("next_cursor") is not None,
        "external_sources": related_sources,
        "external_sources_truncated": sources_truncated,
    }


def _resolve_layer(client: GeoHubClient, layer: str) -> dict:
    try:
        layer_uuid = validate_uuid(layer, "layer")
    except GeoHubError as error:
        if error.code != "invalid_input":
            raise
    else:
        return client.get(f"/api/v1/admin/layers/{layer_uuid}")

    validate_slug(layer, "layer")
    layers, _ = list_all(
        client,
        "/api/v1/admin/layers",
        params={"limit": 500},
        max_pages=MAX_LAYER_PAGES,
    )
    for item in layers:
        if item.get("slug") == layer:
            return client.get(f"/api/v1/admin/layers/{item['id']}")
    raise GeoHubError("not_found", detail=f"Layer slug {layer!r} not found")


def _summarize_import(client: GeoHubClient, import_id: str) -> dict:
    data = client.get(f"/api/v1/admin/imports/{validate_uuid(import_id, 'import_id')}")
    invalid = data.get("invalid_count") or 0
    unresolved = data.get("unresolved_candidate_count") or 0
    ready, reason = _readiness(data.get("status"), invalid, unresolved)
    return {
        "import_id": data.get("id"),
        "status": data.get("status"),
        "total": data.get("row_count"),
        "valid": data.get("valid_count"),
        "invalid": invalid,
        "candidate_count": data.get("candidate_count"),
        "resolved_candidate_count": data.get("resolved_candidate_count"),
        "unresolved_candidate_count": unresolved,
        "mapping_version": data.get("mapping_version"),
        "commit_ready": ready,
        "reason": reason,
    }


def _readiness(
    status: str | None, invalid: int, unresolved: int
) -> tuple[bool, str | None]:
    if status == "committed":
        return False, "import already committed"
    if status == "cancelled":
        return False, "import already cancelled"
    if status != "validated":
        return False, f"import status is {status}"
    if invalid:
        return False, f"{invalid} invalid rows must be resolved"
    if unresolved:
        return False, f"{unresolved} duplicate candidates remain unresolved"
    return True, None


# --- mapping inference ------------------------------------------------------


def _infer_csv_mapping(
    headers: list[str],
    sample_rows: list[list[str]] | None,
    desired_properties: list[str] | None,
) -> dict:
    headers = _validate_headers(headers)
    samples = _validate_sample_rows(sample_rows)
    notes: list[str] = []

    latitude, latitude_confidence = _resolve_coordinate(
        headers, samples, LATITUDE_ALIASES, "latitude", notes
    )
    longitude, longitude_confidence = _resolve_coordinate(
        headers, samples, LONGITUDE_ALIASES, "longitude", notes
    )
    external_id = _match_column(headers, EXTERNAL_ID_ALIASES)

    reserved = {column for column in (latitude, longitude, external_id) if column}
    if desired_properties is None:
        names = [header for header in headers if header not in reserved]
    else:
        names = _validate_property_names(desired_properties)

    properties: dict[str, Any] = {}
    confidence: dict[str, str] = {}
    for name in names:
        column = _match_column(headers, [name])
        if column is None:
            notes.append(f"Desired property {name!r} has no matching column.")
            continue
        values = _column_values(headers, samples, column)
        inferred, reason = _infer_type(values)
        if inferred == "string":
            properties[name] = column
            if reason:
                notes.append(f"Property {name!r} defaulted to string: {reason}.")
            continue
        properties[name] = {"column": column, "type": inferred}
        confidence[name] = _type_confidence(len(values))
        if len(values) == 1:
            notes.append(f"Property {name!r} type inferred from a single sample.")

    result_confidence: dict[str, str] = {}
    if latitude_confidence:
        result_confidence["latitude"] = latitude_confidence
    if longitude_confidence:
        result_confidence["longitude"] = longitude_confidence
    result_confidence.update(confidence)

    return {
        "latitude": latitude,
        "longitude": longitude,
        "external_id": external_id,
        "properties": properties,
        "confidence": result_confidence,
        "notes": notes,
    }


def _resolve_coordinate(
    headers: list[str],
    samples: list[list[str]],
    aliases: tuple[str, ...],
    label: str,
    notes: list[str],
) -> tuple[str | None, str | None]:
    column = _match_column(headers, aliases)
    if column is None:
        notes.append(f"No {label} column matched aliases {list(aliases)}.")
        return None, None
    values = _column_values(headers, samples, column)
    if not values:
        notes.append(f"Column {column!r} matched {label} but has no sample values.")
        return column, "medium"
    if all(_is_number(value) for value in values):
        return column, "high"
    notes.append(
        f"Column {column!r} matched {label} but sample values are not numeric."
    )
    return None, "low"


def _match_column(
    headers: list[str], aliases: tuple[str, ...] | list[str]
) -> str | None:
    normalized = {_normalize_header(header): header for header in headers}
    for alias in aliases:
        if alias in normalized:
            return normalized[alias]
    return None


def _normalize_header(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def _column_values(
    headers: list[str], samples: list[list[str]], column: str
) -> list[str]:
    try:
        index = headers.index(column)
    except ValueError:
        return []
    values = []
    for row in samples:
        if index < len(row):
            value = row[index]
            if value not in (None, ""):
                values.append(value)
    return values


def _infer_type(values: list[str]) -> tuple[str, str | None]:
    if not values:
        return "string", "no non-empty samples"
    for name, check in (
        ("boolean", _is_bool),
        ("integer", _is_int),
        ("number", _is_number),
        ("json", _is_json),
    ):
        if all(check(value) for value in values):
            return name, None
    if all(not _is_structured(value) for value in values):
        return "string", None
    return "string", "values are mixed"


def _is_structured(value: str) -> bool:
    return _is_bool(value) or _is_int(value) or _is_number(value) or _is_json(value)


def _is_bool(value: str) -> bool:
    return value.strip().lower() in {"true", "false"}


def _is_int(value: str) -> bool:
    return bool(_INT_RE.match(value.strip()))


def _is_number(value: str) -> bool:
    try:
        return math.isfinite(float(value.strip()))
    except (TypeError, ValueError):
        return False


def _is_json(value: str) -> bool:
    try:
        json.loads(value)
    except (TypeError, ValueError):
        return False
    return True


def _type_confidence(count: int) -> str:
    if count >= 5:
        return "high"
    if count >= 2:
        return "medium"
    return "low"


def _validate_headers(headers: object) -> list[str]:
    if not isinstance(headers, list) or not headers:
        raise GeoHubError("invalid_input", detail="headers must be a non-empty list")
    for header in headers:
        if not isinstance(header, str) or not header:
            raise GeoHubError(
                "invalid_input", detail="headers entries must be non-empty strings"
            )
    return headers


def _validate_sample_rows(sample_rows: object) -> list[list[str]]:
    if sample_rows is None:
        return []
    if not isinstance(sample_rows, list):
        raise GeoHubError("invalid_input", detail="sample_rows must be a list of rows")
    rows = []
    for row in sample_rows:
        if not isinstance(row, list):
            raise GeoHubError(
                "invalid_input", detail="sample_rows entries must be lists"
            )
        rows.append(["" if cell is None else str(cell) for cell in row])
    return rows


def _validate_property_names(names: object) -> list[str]:
    if not isinstance(names, list):
        raise GeoHubError("invalid_input", detail="desired_properties must be a list")
    for name in names:
        if not isinstance(name, str) or not name:
            raise GeoHubError(
                "invalid_input",
                detail="desired_properties entries must be non-empty strings",
            )
    return names


# --- dataset comparison -----------------------------------------------------


def _compare_dataset_to_layer(
    client: GeoHubClient,
    config: Config,
    layer_id: str,
    filename: str,
    csv_content: str | None,
    geojson_content: str | None,
    mapping: dict | None,
    stage: bool,
) -> dict:
    layer_uuid = validate_uuid(layer_id, "layer_id")
    if (csv_content is None) == (geojson_content is None):
        raise GeoHubError(
            "invalid_input",
            detail="provide exactly one of csv_content or geojson_content",
        )
    filename = validate_text(filename, "filename", max_length=MAX_FILENAME_CHARS)
    if stage:
        ensure_staging(config.mode)

    layer = _resolve_layer(client, layer_uuid)
    layer_out = {
        "id": layer.get("id"),
        "slug": layer.get("slug"),
        "feature_count": layer.get("feature_count"),
    }

    if csv_content is not None:
        validate_size(csv_content, "csv_content", max_length=MAX_CONTENT_CHARS)
        headers, rows = _parse_csv(csv_content)
        dataset = {"format": "csv", "estimated_rows": len(rows)}
        selected, mapping_source, block_note = _select_csv_mapping(
            headers, rows, mapping
        )
        if block_note is not None:
            return _advisory_result(
                layer_out,
                dataset,
                selected,
                mapping_source,
                [],
                [block_note, _NOT_STAGED_NOTE],
            )
        if not stage:
            matches, notes = _advisory_matches(
                client, layer, layer_uuid, selected, headers, rows
            )
            return _advisory_result(
                layer_out,
                dataset,
                selected,
                mapping_source,
                matches,
                [*notes, _NOT_STAGED_NOTE],
            )
        staged = _stage_csv_import(
            client, layer_uuid, filename, csv_content, selected, None, None
        )
    else:
        _validate_geojson(geojson_content)
        document = json.loads(geojson_content)
        dataset = {"format": "geojson", "estimated_rows": len(document["features"])}
        selected = None
        mapping_source = None
        if not stage:
            return _advisory_result(
                layer_out, dataset, None, None, [], [_NOT_STAGED_NOTE]
            )
        staged = _stage_geojson_import(
            client, layer_uuid, filename, geojson_content, None, None
        )

    import_summary = _summarize_import(client, staged["import_id"])
    preview, truncated = _candidate_preview(client, staged["import_id"], import_summary)
    return {
        "authoritative": True,
        "layer": layer_out,
        "mapping": selected,
        "import": import_summary,
        "candidate_preview": preview,
        "candidate_preview_truncated": truncated,
    }


def _select_csv_mapping(
    headers: list[str], rows: list[list[str]], mapping: dict | None
) -> tuple[dict, str, str | None]:
    if mapping is not None:
        return _validate_csv_mapping(mapping), "supplied", None
    inferred = _infer_csv_mapping(headers, rows[:INFERENCE_SAMPLE_ROWS], None)
    selected = {
        "latitude": inferred["latitude"],
        "longitude": inferred["longitude"],
        "external_id": inferred["external_id"],
        "properties": inferred["properties"],
    }
    if inferred["latitude"] is None or inferred["longitude"] is None:
        note = (
            "Could not identify latitude/longitude confidently; provide an "
            "explicit mapping before staging."
        )
        return selected, "inferred", note
    return selected, "inferred", None


def _advisory_result(
    layer: dict,
    dataset: dict,
    mapping: dict | None,
    mapping_source: str | None,
    matches: list[dict],
    notes: list[str],
) -> dict:
    return {
        "authoritative": False,
        "layer": layer,
        "dataset": dataset,
        "mapping": mapping,
        "mapping_source": mapping_source,
        "advisory_matches": matches,
        "notes": notes,
    }


def _advisory_matches(
    client: GeoHubClient,
    layer: dict,
    layer_uuid: str,
    mapping: dict | None,
    headers: list[str],
    rows: list[list[str]],
) -> tuple[list[dict], list[str]]:
    if not mapping:
        return [], ["No mapping available; overlap was not evaluated."]
    external_column = mapping.get("external_id")
    identity_columns = _identity_columns(mapping, _identity_properties(layer))
    if not external_column and not identity_columns:
        return [], [
            "No external_id or identity properties are mapped; overlap was not "
            "evaluated."
        ]

    existing_external, existing_identity, truncated = _existing_keys(
        client, layer_uuid, identity_columns
    )
    notes: list[str] = []
    if truncated:
        notes.append("Existing features were sampled; overlap may be incomplete.")

    matches: list[dict] = []
    for row in rows:
        if len(matches) >= MAX_ADVISORY_MATCHES:
            notes.append("Advisory matches truncated.")
            break
        if external_column:
            value = _row_value(headers, row, external_column)
            if value and value in existing_external:
                matches.append(
                    {
                        "label": "advisory_existing_external_id",
                        "value": value,
                        "feature_id": existing_external[value],
                    }
                )
        if identity_columns:
            key = tuple(
                _row_value(headers, row, column) for _, column in identity_columns
            )
            if all(key) and key in existing_identity:
                matches.append(
                    {
                        "label": "advisory_identity_match",
                        "value": list(key),
                        "feature_id": existing_identity[key],
                    }
                )
    return matches, notes


def _identity_properties(layer: dict) -> list[str]:
    metadata = layer.get("metadata_") or {}
    detection = metadata.get("duplicate_detection") or {}
    names = list(detection.get("identity_properties") or [])
    for group in detection.get("identity_groups") or []:
        if isinstance(group, list):
            names.extend(group)
    return names


def _identity_columns(
    mapping: dict, identity_properties: list[str]
) -> list[tuple[str, str]]:
    properties = mapping.get("properties") or {}
    columns: list[tuple[str, str]] = []
    for name in identity_properties:
        specification = properties.get(name)
        if isinstance(specification, str):
            columns.append((name, specification))
        elif isinstance(specification, dict) and isinstance(
            specification.get("column"), str
        ):
            columns.append((name, specification["column"]))
    return columns


def _existing_keys(
    client: GeoHubClient, layer_uuid: str, identity_columns: list[tuple[str, str]]
) -> tuple[dict[str, str], dict[tuple[str, ...], str], bool]:
    data = client.get(
        f"/api/v1/admin/layers/{layer_uuid}/features",
        params={"limit": MAX_ADVISORY_FEATURES},
    )
    existing_external: dict[str, str] = {}
    existing_identity: dict[tuple[str, ...], str] = {}
    for feature in data.get("items", []):
        feature_id = feature.get("id")
        external_id = feature.get("external_id")
        if external_id:
            existing_external.setdefault(str(external_id), feature_id)
        if identity_columns:
            properties = feature.get("properties") or {}
            key = tuple(
                _normalize_value(properties.get(name)) for name, _ in identity_columns
            )
            if all(key):
                existing_identity.setdefault(key, feature_id)
    return existing_external, existing_identity, data.get("next_cursor") is not None


def _normalize_value(value: object) -> str:
    return "" if value is None else str(value)


def _row_value(headers: list[str], row: list[str], column: str) -> str:
    try:
        index = headers.index(column)
    except ValueError:
        return ""
    if index >= len(row):
        return ""
    return _normalize_value(row[index])


def _candidate_preview(
    client: GeoHubClient, import_id: str, summary: dict
) -> tuple[list[dict], bool]:
    unresolved = summary.get("unresolved_candidate_count") or 0
    if not unresolved:
        return [], False
    data = client.get(
        f"/api/v1/admin/imports/{import_id}/rows",
        params={"limit": MAX_CANDIDATE_PREVIEW, "state": "candidate"},
    )
    items = [_compact_row(row) for row in data.get("items", [])]
    truncated = data.get("next_cursor") is not None or unresolved > len(items)
    return items, truncated


def _parse_csv(content: str) -> tuple[list[str], list[list[str]]]:
    try:
        parsed = list(csv.reader(io.StringIO(content)))
    except csv.Error as error:
        raise GeoHubError("invalid_input", detail=f"invalid CSV: {error}") from None
    rows = [row for row in parsed if row]
    if not rows:
        raise GeoHubError("invalid_input", detail="csv_content has no rows")
    return rows[0], rows[1:]
