import inspect
import json

import pytest
from fastmcp.exceptions import ToolError
from helpers import (
    FEATURE,
    FEATURE_ID,
    LAYER,
    LAYER_ID,
    RoutingClient,
    build_tools,
)

from geo_osiris_mcp.errors import GeoHubError

LAYER_PATH = f"/api/v1/admin/layers/{LAYER_ID}"
FEATURE_PATH = f"/api/v1/admin/features/{FEATURE_ID}"
CREATE_LAYER = "/api/v1/admin/layers"
CREATE_FEATURE = f"{LAYER_PATH}/features"

NEW_LAYER_DETAIL = dict(
    LAYER,
    slug="example-layer",
    name="Example layer",
    mode="managed",
    enabled=True,
    revision=0,
    data_updated_at=None,
)

STAGING_TOOLS = {
    "create_managed_layer",
    "update_layer",
    "create_feature",
    "patch_feature",
}


def staging_tools(client):
    return build_tools(client, mode="staging")


def payload(exc: pytest.ExceptionInfo) -> dict:
    return json.loads(str(exc.value))


# --- registration -----------------------------------------------------------


def test_staging_tools_absent_in_read_mode():
    names = set(build_tools(RoutingClient()))
    assert names.isdisjoint(STAGING_TOOLS)


def test_staging_tools_present_in_staging_mode():
    names = set(staging_tools(RoutingClient()))
    assert STAGING_TOOLS.issubset(names)


# --- create_managed_layer ---------------------------------------------------


def test_create_managed_layer_forces_managed():
    client = RoutingClient(
        routes={LAYER_PATH: NEW_LAYER_DETAIL},
        write_routes={
            ("POST", CREATE_LAYER): {
                "id": LAYER_ID,
                "slug": "example-layer",
                "name": "Example layer",
                "mode": "managed",
            }
        },
    )
    out = staging_tools(client)["create_managed_layer"](
        name="Example layer",
        slug="example-layer",
        category="custom",
        geometry_types=["Point"],
    )
    method, path, body = client.write_calls[-1]
    assert (method, path) == ("POST", CREATE_LAYER)
    assert body["mode"] == "managed"
    assert body["geometry_types"] == ["Point"]
    assert body["enabled"] is True
    assert out["mode"] == "managed"
    assert out["id"] == LAYER_ID
    assert set(out) == {
        "id",
        "slug",
        "name",
        "mode",
        "enabled",
        "revision",
        "data_updated_at",
    }


def test_create_managed_layer_cannot_accept_external_mode():
    client = RoutingClient()
    tool = staging_tools(client)["create_managed_layer"]
    assert "mode" not in inspect.signature(tool).parameters


def test_create_managed_layer_rejects_bad_slug_before_http():
    client = RoutingClient()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["create_managed_layer"](name="x", slug="Bad Slug")
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_create_managed_layer_rejects_empty_geometry_types():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["create_managed_layer"](
            name="x", slug="ok-slug", geometry_types=[]
        )
    assert client.write_calls == []


def test_create_managed_layer_sends_metadata_under_backend_key():
    client = RoutingClient(
        routes={LAYER_PATH: NEW_LAYER_DETAIL},
        write_routes={("POST", CREATE_LAYER): {"id": LAYER_ID, "mode": "managed"}},
    )
    staging_tools(client)["create_managed_layer"](
        name="x", slug="ok-slug", metadata={"owner": "hermes"}
    )
    assert client.write_calls[-1][2]["metadata_"] == {"owner": "hermes"}


# --- update_layer -----------------------------------------------------------


def test_update_layer_sends_only_supplied_fields():
    detail = dict(LAYER, name="Renamed")
    client = RoutingClient(
        routes={LAYER_PATH: detail},
        write_routes={
            ("PATCH", LAYER_PATH): {
                "id": LAYER_ID,
                "slug": "radio",
                "name": "Renamed",
                "mode": "managed",
            }
        },
    )
    out = staging_tools(client)["update_layer"](LAYER_ID, name="Renamed")
    assert client.write_calls[-1][2] == {"name": "Renamed"}
    assert out["name"] == "Renamed"
    assert out["metadata"] == LAYER["metadata_"]


def test_update_layer_metadata_uses_backend_key_and_replaces():
    client = RoutingClient(
        routes={LAYER_PATH: LAYER},
        write_routes={("PATCH", LAYER_PATH): {"id": LAYER_ID, "mode": "managed"}},
    )
    staging_tools(client)["update_layer"](LAYER_ID, metadata={"a": 1})
    assert client.write_calls[-1][2] == {"metadata_": {"a": 1}}


def test_update_layer_style_is_replacement_not_merge():
    client = RoutingClient(
        routes={LAYER_PATH: LAYER},
        write_routes={("PATCH", LAYER_PATH): {"id": LAYER_ID, "mode": "managed"}},
    )
    staging_tools(client)["update_layer"](LAYER_ID, style={"label_property": "name"})
    assert client.write_calls[-1][2] == {"style": {"label_property": "name"}}


def test_update_layer_rejects_empty_patch():
    client = RoutingClient()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["update_layer"](LAYER_ID)
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_update_layer_rejects_bad_uuid():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["update_layer"]("bad", name="x")
    assert client.write_calls == []


# --- create_feature ---------------------------------------------------------


def _create_feature_client():
    return RoutingClient(
        routes={FEATURE_PATH: dict(FEATURE, status="draft")},
        write_routes={
            ("POST", CREATE_FEATURE): {
                "id": FEATURE_ID,
                "layer_id": LAYER_ID,
                "status": "draft",
            }
        },
    )


def test_create_feature_defaults_to_draft():
    client = _create_feature_client()
    out = staging_tools(client)["create_feature"](
        layer_id=LAYER_ID,
        geometry={"type": "Point", "coordinates": [-3.7, 40.4]},
        properties={"name": "alpha"},
    )
    body = client.write_calls[-1][2]
    assert body["status"] == "draft"
    assert body["source_type"] == "agent"
    assert body["geometry"] == {"type": "Point", "coordinates": [-3.7, 40.4]}
    assert out["status"] == "draft"
    assert out["id"] == FEATURE_ID


def test_create_feature_allows_stale():
    client = _create_feature_client()
    staging_tools(client)["create_feature"](
        layer_id=LAYER_ID,
        geometry={"type": "Point", "coordinates": [0, 0]},
        status="stale",
    )
    assert client.write_calls[-1][2]["status"] == "stale"


@pytest.mark.parametrize("bad", ["published", "archived"])
def test_create_feature_rejects_publication_before_http(bad):
    client = _create_feature_client()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["create_feature"](
            layer_id=LAYER_ID,
            geometry={"type": "Point", "coordinates": [0, 0]},
            status=bad,
        )
    assert payload(exc)["code"] == "publication_blocked"
    assert client.write_calls == []


def test_create_feature_rejects_bad_layer_uuid():
    client = _create_feature_client()
    with pytest.raises(ToolError):
        staging_tools(client)["create_feature"](
            layer_id="nope", geometry={"type": "Point", "coordinates": [0, 0]}
        )
    assert client.write_calls == []


def test_create_feature_rejects_malformed_geometry():
    client = _create_feature_client()
    with pytest.raises(ToolError):
        staging_tools(client)["create_feature"](
            layer_id=LAYER_ID, geometry={"coordinates": [0, 0]}
        )
    assert client.write_calls == []


def test_create_feature_passes_source_fields_and_no_provenance():
    client = _create_feature_client()
    staging_tools(client)["create_feature"](
        layer_id=LAYER_ID,
        geometry={"type": "Point", "coordinates": [1, 2]},
        external_id="alpha",
        source_type="external",
        source_name="aemet",
        source_url="https://example.test",
        source_record_id="rec-1",
    )
    body = client.write_calls[-1][2]
    assert body["source_type"] == "external"
    assert body["source_name"] == "aemet"
    assert body["source_url"] == "https://example.test"
    assert body["source_record_id"] == "rec-1"
    assert "provenance" not in body
    assert "created_by" not in body


def test_create_feature_rejects_unknown_source_type():
    client = _create_feature_client()
    with pytest.raises(ToolError):
        staging_tools(client)["create_feature"](
            layer_id=LAYER_ID,
            geometry={"type": "Point", "coordinates": [0, 0]},
            source_type="robot",
        )
    assert client.write_calls == []


# --- patch_feature ----------------------------------------------------------


def _patch_feature_client():
    return RoutingClient(
        routes={FEATURE_PATH: FEATURE},
        write_routes={
            ("PATCH", FEATURE_PATH): {
                "id": FEATURE_ID,
                "layer_id": LAYER_ID,
                "status": "draft",
            }
        },
    )


def test_patch_feature_sends_partial_body_only():
    client = _patch_feature_client()
    staging_tools(client)["patch_feature"](FEATURE_ID, properties={"value": 14.0})
    assert client.write_calls[-1][2] == {"properties": {"value": 14.0}}


def test_patch_feature_omits_status_when_not_supplied():
    client = _patch_feature_client()
    staging_tools(client)["patch_feature"](FEATURE_ID, properties={"value": 1})
    assert "status" not in client.write_calls[-1][2]


@pytest.mark.parametrize("status", ["draft", "stale"])
def test_patch_feature_allows_draft_and_stale(status):
    client = _patch_feature_client()
    staging_tools(client)["patch_feature"](FEATURE_ID, status=status)
    assert client.write_calls[-1][2] == {"status": status}


@pytest.mark.parametrize("bad", ["published", "archived"])
def test_patch_feature_rejects_publication_before_http(bad):
    client = _patch_feature_client()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["patch_feature"](FEATURE_ID, status=bad)
    assert payload(exc)["code"] == "publication_blocked"
    assert client.write_calls == []


def test_patch_feature_passes_null_property_removal():
    client = _patch_feature_client()
    staging_tools(client)["patch_feature"](FEATURE_ID, properties={"name": None})
    assert client.write_calls[-1][2] == {"properties": {"name": None}}


def test_patch_feature_rejects_empty_patch():
    client = _patch_feature_client()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["patch_feature"](FEATURE_ID)
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_patch_feature_rejects_bad_uuid():
    client = _patch_feature_client()
    with pytest.raises(ToolError):
        staging_tools(client)["patch_feature"]("bad", properties={"a": 1})
    assert client.write_calls == []


def test_patch_feature_does_not_send_provenance():
    client = _patch_feature_client()
    staging_tools(client)["patch_feature"](
        FEATURE_ID, source_type="agent", source_name="hermes"
    )
    body = client.write_calls[-1][2]
    assert body == {"source_type": "agent", "source_name": "hermes"}


# --- external layer errors --------------------------------------------------


def test_create_feature_external_layer_error_preserved():
    def reject(body):
        raise GeoHubError("not_found", status=404, detail="Managed layer not found")

    client = RoutingClient(
        routes={},
        write_routes={("POST", CREATE_FEATURE): reject},
    )
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["create_feature"](
            layer_id=LAYER_ID, geometry={"type": "Point", "coordinates": [0, 0]}
        )
    result = payload(exc)
    assert result["code"] == "not_found"
    assert result["status"] == 404
    assert result["detail"] == "Managed layer not found"


def test_patch_feature_external_restriction_preserved():
    def reject(body):
        raise GeoHubError("not_found", status=404, detail="Managed layer not found")

    client = RoutingClient(
        routes={},
        write_routes={("PATCH", FEATURE_PATH): reject},
    )
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["patch_feature"](FEATURE_ID, properties={"a": 1})
    assert payload(exc)["code"] == "not_found"
