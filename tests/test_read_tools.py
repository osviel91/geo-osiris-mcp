import json

import pytest
from fastmcp.exceptions import ToolError
from helpers import (
    FEATURE_ID,
    IMPORT_ID,
    LAYER,
    LAYER_ID,
    SOURCE_ID,
    RoutingClient,
    build_tools,
)

LAYER_PATH = f"/api/v1/admin/layers/{LAYER_ID}"
FEATURE_PATH = f"/api/v1/admin/features/{FEATURE_ID}"
IMPORT_PATH = f"/api/v1/admin/imports/{IMPORT_ID}"
SOURCE_PATH = f"/api/v1/admin/sources/{SOURCE_ID}"

FEATURE = {
    "id": FEATURE_ID,
    "layer_id": LAYER_ID,
    "external_id": "alpha",
    "geometry": {"type": "Point", "coordinates": [-3.7, 40.4]},
    "properties": {"name": "alpha", "value": 12.5},
    "status": "draft",
    "created_at": "2026-09-13T00:00:00Z",
    "updated_at": "2026-09-13T01:00:00Z",
    "verified_at": None,
    "archived_at": None,
    "provenance": [],
}

IMPORT = {
    "id": IMPORT_ID,
    "layer_id": LAYER_ID,
    "filename": "dataset.csv",
    "format": "csv",
    "status": "validated",
    "row_count": 245,
    "valid_count": 245,
    "invalid_count": 0,
    "candidate_count": 11,
    "resolved_candidate_count": 0,
    "unresolved_candidate_count": 11,
    "csv_mapping": {"longitude": "lon", "latitude": "lat", "properties": {}},
    "csv_headers": ["name", "lat", "lon"],
    "mapping_version": "2",
    "source_name": None,
    "source_url": None,
    "created_at": "2026-09-13T00:00:00Z",
    "committed_at": None,
    "cancelled_at": None,
}

SOURCE = {
    "id": SOURCE_ID,
    "layer_id": LAYER_ID,
    "slug": "aemet",
    "adapter": "aemet",
    "dataset_id": "aemet-stations",
    "endpoint": "https://opendata.aemet.es/example",
    "enabled": True,
    "status": "success",
    "last_attempt_at": "2026-09-13T00:00:00Z",
    "last_success_at": "2026-09-13T00:00:00Z",
    "last_error": None,
}


# --- layers -----------------------------------------------------------------


def test_list_layers_compacts_fields():
    client = RoutingClient(
        {"/api/v1/admin/layers": {"items": [LAYER], "next_cursor": None}}
    )
    out = build_tools(client)["list_layers"](limit=50)
    assert out["has_more"] is False
    assert set(out["items"][0]) == {
        "id",
        "slug",
        "name",
        "category",
        "mode",
        "enabled",
        "feature_count",
        "revision",
        "data_updated_at",
    }


def test_get_layer_returns_complete_config():
    client = RoutingClient({LAYER_PATH: LAYER})
    out = build_tools(client)["get_layer"](LAYER_ID)
    assert set(out) == {
        "id",
        "slug",
        "name",
        "description",
        "category",
        "mode",
        "geometry_types",
        "enabled",
        "style",
        "metadata",
        "revision",
        "data_updated_at",
        "feature_count",
        "created_at",
        "updated_at",
    }
    assert "metadata_" not in out
    assert out["metadata"]["duplicate_detection"]["identity_properties"] == ["callsign"]
    assert out["style"] == {"label_property": "callsign"}


def test_get_layer_rejects_bad_uuid():
    client = RoutingClient({})
    with pytest.raises(ToolError) as exc:
        build_tools(client)["get_layer"]("not-a-uuid")
    assert json.loads(str(exc.value))["code"] == "invalid_input"
    assert client.calls == []


# --- features ---------------------------------------------------------------


def test_list_features_omits_status_by_default():
    client = RoutingClient(
        {f"{LAYER_PATH}/features": {"items": [FEATURE], "next_cursor": None}}
    )
    build_tools(client)["list_features"](LAYER_ID)
    assert client.calls[-1][1] == {"limit": 100}


def test_list_features_passes_status_and_opaque_cursor():
    client = RoutingClient(
        {f"{LAYER_PATH}/features": {"items": [], "next_cursor": None}}
    )
    build_tools(client)["list_features"](
        LAYER_ID, limit=10, cursor="opaque-cursor", status="draft"
    )
    assert client.calls[-1][1] == {
        "limit": 10,
        "cursor": "opaque-cursor",
        "status": "draft",
    }


def test_list_features_compacts_and_retains_pagination():
    client = RoutingClient(
        {f"{LAYER_PATH}/features": {"items": [FEATURE], "next_cursor": "c1"}}
    )
    out = build_tools(client)["list_features"](LAYER_ID)
    assert set(out["items"][0]) == {
        "id",
        "external_id",
        "status",
        "geometry",
        "properties",
        "updated_at",
    }
    assert out["next_cursor"] == "c1"
    assert out["has_more"] is True


def test_list_features_rejects_bad_status():
    client = RoutingClient({})
    with pytest.raises(ToolError) as exc:
        build_tools(client)["list_features"](LAYER_ID, status="published!")
    assert json.loads(str(exc.value))["code"] == "invalid_input"


def test_list_features_rejects_bad_layer_uuid():
    with pytest.raises(ToolError):
        build_tools(RoutingClient({}))["list_features"]("nope")


def test_get_feature_retains_provenance_and_renames_metadata():
    feature = dict(
        FEATURE,
        provenance=[
            {
                "id": "p1",
                "source_type": "agent",
                "source_name": "hermes",
                "source_url": None,
                "source_record_id": "alpha",
                "import_id": None,
                "created_by": "admin",
                "confidence": None,
                "observed_at": None,
                "imported_at": "2026-09-13T00:00:00Z",
                "verified_at": None,
                "metadata_": {"action": "edit", "changed": ["properties"]},
            }
        ],
    )
    client = RoutingClient({FEATURE_PATH: feature})
    out = build_tools(client)["get_feature"](FEATURE_ID)
    assert out["properties"] == {"name": "alpha", "value": 12.5}
    assert len(out["provenance"]) == 1
    assert out["provenance"][0]["metadata"] == {
        "action": "edit",
        "changed": ["properties"],
    }
    assert "metadata_" not in out["provenance"][0]


def test_get_feature_rejects_bad_uuid():
    with pytest.raises(ToolError):
        build_tools(RoutingClient({}))["get_feature"]("123")


# --- imports ----------------------------------------------------------------


def test_list_imports_maps_aggregates():
    client = RoutingClient(
        {"/api/v1/admin/imports": {"items": [IMPORT], "next_cursor": None}}
    )
    out = build_tools(client)["list_imports"]()
    item = out["items"][0]
    assert item["total_count"] == 245
    assert item["valid_count"] == 245
    assert item["invalid_count"] == 0
    assert item["candidate_count"] == 11
    assert item["resolved_candidate_count"] == 0
    assert item["unresolved_candidate_count"] == 11
    assert item["mapping_version"] == "2"
    assert "csv_mapping" not in item


def test_list_imports_filters_by_layer_uuid():
    client = RoutingClient(
        {"/api/v1/admin/imports": {"items": [], "next_cursor": None}}
    )
    build_tools(client)["list_imports"](layer_id=LAYER_ID)
    assert client.calls[-1][1] == {"limit": 100, "layer_id": LAYER_ID}


def test_list_imports_rejects_bad_layer_uuid():
    with pytest.raises(ToolError):
        build_tools(RoutingClient({}))["list_imports"](layer_id="bad")


def test_get_import_includes_mapping_and_headers():
    client = RoutingClient({IMPORT_PATH: IMPORT})
    out = build_tools(client)["get_import"](IMPORT_ID)
    assert out["csv_mapping"]["longitude"] == "lon"
    assert out["csv_headers"] == ["name", "lat", "lon"]
    assert out["total_count"] == 245


def test_list_import_rows_compacts_candidate_matches():
    row = {
        "row_number": 12,
        "external_id": "alpha",
        "geometry": {"type": "Point", "coordinates": [-3.7, 40.4]},
        "properties": {"name": "alpha"},
        "validation_error": None,
        "candidate_feature_ids": ["f1"],
        "candidate_matches": [
            {
                "feature_id": "f1",
                "reasons": [{"type": "external_id", "value": "alpha"}],
                "summary": {"label": "alpha", "coordinates": [-3.7, 40.4]},
            }
        ],
        "resolution": None,
        "resolved_at": None,
    }
    client = RoutingClient(
        {f"{IMPORT_PATH}/rows": {"items": [row], "next_cursor": None}}
    )
    out = build_tools(client)["list_import_rows"](IMPORT_ID)
    match = out["items"][0]["candidate_matches"][0]
    assert match == {
        "feature_id": "f1",
        "reasons": [{"type": "external_id", "value": "alpha"}],
    }
    assert "summary" not in match
    assert out["items"][0]["candidate_feature_ids"] == ["f1"]


def test_list_import_rows_passes_state_and_cursor():
    client = RoutingClient({f"{IMPORT_PATH}/rows": {"items": [], "next_cursor": None}})
    build_tools(client)["list_import_rows"](
        IMPORT_ID, limit=20, cursor="c2", state="candidate"
    )
    assert client.calls[-1][1] == {"limit": 20, "cursor": "c2", "state": "candidate"}


def test_list_import_rows_rejects_bad_state():
    with pytest.raises(ToolError) as exc:
        build_tools(RoutingClient({}))["list_import_rows"](IMPORT_ID, state="nope")
    assert json.loads(str(exc.value))["code"] == "invalid_input"


def test_list_import_rows_rejects_bad_import_uuid():
    with pytest.raises(ToolError):
        build_tools(RoutingClient({}))["list_import_rows"]("bad")


# --- sources ----------------------------------------------------------------


def test_list_sources_compacts_and_excludes_secrets():
    client = RoutingClient(
        {"/api/v1/admin/sources": {"items": [SOURCE], "next_cursor": None}}
    )
    out = build_tools(client)["list_sources"]()
    assert set(out["items"][0]) == {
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
    }
    blob = json.dumps(out).lower()
    assert "password" not in blob
    assert "token" not in blob


def test_get_source_returns_health_fields():
    client = RoutingClient({SOURCE_PATH: SOURCE})
    out = build_tools(client)["get_source"](SOURCE_ID)
    assert out["status"] == "success"
    assert out["last_error"] is None


def test_get_source_rejects_bad_uuid():
    with pytest.raises(ToolError):
        build_tools(RoutingClient({}))["get_source"]("bad")


# --- orchestration ----------------------------------------------------------


def test_inspect_layer_by_uuid_composes_bounded():
    other_source = dict(SOURCE, id="99999999-9999-9999-9999-999999999999", layer_id="x")
    client = RoutingClient(
        {
            LAYER_PATH: LAYER,
            "/api/v1/admin/imports": {"items": [IMPORT], "next_cursor": "more"},
            "/api/v1/admin/sources": {
                "items": [SOURCE, other_source],
                "next_cursor": None,
            },
        }
    )
    out = build_tools(client)["inspect_layer"](LAYER_ID)
    assert out["id"] == LAYER_ID
    assert out["mode"] == "managed"
    assert out["feature_count"] == 270
    assert out["duplicate_detection"] == {"identity_properties": ["callsign"]}
    assert out["has_more_imports"] is True
    assert len(out["latest_imports"]) == 1
    assert [s["id"] for s in out["external_sources"]] == [SOURCE_ID]
    assert ("/api/v1/admin/imports", {"layer_id": LAYER_ID, "limit": 5}) in client.calls


def test_inspect_layer_by_slug():
    client = RoutingClient(
        {
            "/api/v1/admin/layers": {"items": [LAYER], "next_cursor": None},
            LAYER_PATH: LAYER,
            "/api/v1/admin/imports": {"items": [], "next_cursor": None},
            "/api/v1/admin/sources": {"items": [], "next_cursor": None},
        }
    )
    out = build_tools(client)["inspect_layer"]("radio")
    assert out["slug"] == "radio"
    assert out["has_more_imports"] is False


def test_inspect_layer_slug_not_found():
    client = RoutingClient({"/api/v1/admin/layers": {"items": [], "next_cursor": None}})
    with pytest.raises(ToolError) as exc:
        build_tools(client)["inspect_layer"]("missing")
    assert json.loads(str(exc.value))["code"] == "not_found"


def test_inspect_layer_rejects_malformed_slug():
    with pytest.raises(ToolError) as exc:
        build_tools(RoutingClient({}))["inspect_layer"]("Bad Slug")
    assert json.loads(str(exc.value))["code"] == "invalid_input"


def _import_response(status, invalid=0, unresolved=0, resolved=0, candidates=0):
    return {
        **IMPORT,
        "status": status,
        "invalid_count": invalid,
        "unresolved_candidate_count": unresolved,
        "resolved_candidate_count": resolved,
        "candidate_count": candidates,
    }


def _summary(status, **kwargs):
    client = RoutingClient({IMPORT_PATH: _import_response(status, **kwargs)})
    return build_tools(client)["summarize_import"](IMPORT_ID)


def test_summarize_import_ready():
    out = _summary("validated")
    assert out["commit_ready"] is True
    assert out["reason"] is None
    assert out["total"] == 245


def test_summarize_import_invalid_rows_block():
    out = _summary("validated", invalid=2)
    assert out["commit_ready"] is False
    assert out["reason"] == "2 invalid rows must be resolved"


def test_summarize_import_unresolved_candidates_block():
    out = _summary("validated", unresolved=11, candidates=11)
    assert out["commit_ready"] is False
    assert out["reason"] == "11 duplicate candidates remain unresolved"


def test_summarize_import_already_committed():
    out = _summary("committed")
    assert out["commit_ready"] is False
    assert out["reason"] == "import already committed"


def test_summarize_import_already_cancelled():
    out = _summary("cancelled")
    assert out["commit_ready"] is False
    assert out["reason"] == "import already cancelled"


def test_summarize_import_rejects_bad_uuid():
    with pytest.raises(ToolError):
        build_tools(RoutingClient({}))["summarize_import"]("bad")
