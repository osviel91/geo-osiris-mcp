import pytest
from fastmcp.exceptions import ToolError
from helpers import (
    IMPORT_ID,
    LAYER_ID,
    RoutingClient,
    build_tools,
)

POST_IMPORTS = "/api/v1/admin/imports"
IMPORT_PATH = f"/api/v1/admin/imports/{IMPORT_ID}"
RESOLVE_PATH = f"{IMPORT_PATH}/rows/12/resolution"

IMPORT_TOOLS = {
    "stage_csv_import",
    "stage_geojson_import",
    "resolve_import_row",
    "request_import_publication",
    "request_import_batch_publication",
}

ADMIN_IMPORT = {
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
    "mapping_version": "2",
}

V1_MAPPING = {"latitude": "lat", "longitude": "lon", "properties": {"name": "name"}}
V2_MAPPING = {
    "latitude": "lat",
    "longitude": "lon",
    "properties": {"value": {"column": "value", "type": "number"}},
}


def payload(exc: pytest.ExceptionInfo) -> dict:
    import json

    return json.loads(str(exc.value))


def staging_tools(client):
    return build_tools(client, mode="staging")


def stage_client(import_body=None):
    return RoutingClient(
        routes={IMPORT_PATH: import_body or ADMIN_IMPORT},
        write_routes={("POST", POST_IMPORTS): {"id": IMPORT_ID}},
    )


def csv_args(**overrides):
    args = {
        "layer_id": LAYER_ID,
        "filename": "dataset.csv",
        "csv_content": "name,lat,lon,value\nalpha,40.4,-3.7,12.5",
        "mapping": V1_MAPPING,
    }
    args.update(overrides)
    return args


# --- registration -----------------------------------------------------------


def test_import_tools_absent_in_read_mode():
    assert set(build_tools(RoutingClient())).isdisjoint(IMPORT_TOOLS)


def test_import_tools_present_in_staging_mode():
    assert IMPORT_TOOLS.issubset(set(staging_tools(RoutingClient())))


# --- CSV staging ------------------------------------------------------------


def test_stage_csv_v1_mapping_passed_through_unchanged():
    client = stage_client()
    out = staging_tools(client)["stage_csv_import"](**csv_args())
    body = client.write_calls[-1][2]
    assert body["format"] == "csv"
    assert body["csv_mapping"] == V1_MAPPING
    assert out["import_id"] == IMPORT_ID


def test_stage_csv_v2_typed_mapping_passed_through_unchanged():
    client = stage_client()
    staging_tools(client)["stage_csv_import"](**csv_args(mapping=V2_MAPPING))
    assert client.write_calls[-1][2]["csv_mapping"] == V2_MAPPING


def test_stage_csv_rejects_unknown_property_type_before_http():
    client = RoutingClient()
    mapping = {
        "latitude": "lat",
        "longitude": "lon",
        "properties": {"when": {"column": "when", "type": "date"}},
    }
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["stage_csv_import"](**csv_args(mapping=mapping))
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_stage_csv_rejects_missing_coordinates_before_http():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["stage_csv_import"](
            **csv_args(mapping={"properties": {}})
        )
    assert client.write_calls == []


def test_stage_csv_rejects_bad_external_id_type():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["stage_csv_import"](
            **csv_args(mapping={**V1_MAPPING, "external_id": 5})
        )
    assert client.write_calls == []


def test_stage_csv_rejects_non_object_properties():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["stage_csv_import"](
            **csv_args(mapping={**V1_MAPPING, "properties": ["name"]})
        )
    assert client.write_calls == []


def test_stage_csv_rejects_bad_property_entry():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["stage_csv_import"](
            **csv_args(mapping={**V1_MAPPING, "properties": {"name": 5}})
        )
    assert client.write_calls == []


def test_stage_csv_rejects_oversized_content_before_http():
    client = RoutingClient()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["stage_csv_import"](
            **csv_args(csv_content="x" * 5_000_001)
        )
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_stage_csv_rejects_excessive_rows_before_http():
    client = RoutingClient()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["stage_csv_import"](
            **csv_args(csv_content="a\n" * 10_001)
        )
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_stage_csv_rejects_long_filename_before_http():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["stage_csv_import"](**csv_args(filename="a" * 256))
    assert client.write_calls == []


def test_stage_csv_passes_source_fields():
    client = stage_client()
    staging_tools(client)["stage_csv_import"](
        **csv_args(source_name="AEMET", source_url="https://example.test")
    )
    body = client.write_calls[-1][2]
    assert body["source_name"] == "AEMET"
    assert body["source_url"] == "https://example.test"


def test_stage_csv_returns_compact_aggregate_only():
    client = stage_client()
    out = staging_tools(client)["stage_csv_import"](**csv_args())
    assert set(out) == {
        "import_id",
        "status",
        "total",
        "valid",
        "invalid",
        "candidate_count",
        "resolved_candidate_count",
        "unresolved_candidate_count",
        "mapping_version",
    }
    assert out["total"] == 245
    assert out["unresolved_candidate_count"] == 11
    assert "rows" not in out
    assert "csv_mapping" not in out


def test_stage_csv_rejects_bad_layer_uuid_before_http():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["stage_csv_import"](**csv_args(layer_id="bad"))
    assert client.write_calls == []


# --- GeoJSON staging --------------------------------------------------------


def geojson_args(**overrides):
    args = {
        "layer_id": LAYER_ID,
        "filename": "dataset.geojson",
        "geojson_content": '{"type":"FeatureCollection","features":[]}',
    }
    args.update(overrides)
    return args


def test_stage_geojson_valid_feature_collection():
    client = stage_client()
    staging_tools(client)["stage_geojson_import"](**geojson_args())
    body = client.write_calls[-1][2]
    assert body["format"] == "geojson"
    assert body["content"] == '{"type":"FeatureCollection","features":[]}'


def test_stage_geojson_rejects_invalid_json():
    client = RoutingClient()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["stage_geojson_import"](
            **geojson_args(geojson_content="not json")
        )
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_stage_geojson_rejects_wrong_top_level_type():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["stage_geojson_import"](
            **geojson_args(geojson_content='{"type":"Feature","geometry":{}}')
        )
    assert client.write_calls == []


def test_stage_geojson_rejects_features_not_array():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["stage_geojson_import"](
            **geojson_args(geojson_content='{"type":"FeatureCollection","features":{}}')
        )
    assert client.write_calls == []


def test_stage_geojson_rejects_oversized_payload():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["stage_geojson_import"](
            **geojson_args(geojson_content="x" * 5_000_001)
        )
    assert client.write_calls == []


def test_stage_geojson_returns_compact_aggregate():
    client = stage_client()
    out = staging_tools(client)["stage_geojson_import"](**geojson_args())
    assert out["import_id"] == IMPORT_ID
    assert "rows" not in out


# --- resolutions ------------------------------------------------------------


def resolve_client():
    return RoutingClient(
        routes={},
        write_routes={
            ("POST", RESOLVE_PATH): {
                "row_number": 12,
                "resolution": "import_anyway",
                "resolved_at": "2026-09-13T00:00:00Z",
            }
        },
    )


@pytest.mark.parametrize("resolution", ["skip", "import_anyway"])
def test_resolve_import_row_allowed_values(resolution):
    client = resolve_client()
    out = staging_tools(client)["resolve_import_row"](
        import_id=IMPORT_ID, row_number=12, resolution=resolution
    )
    assert client.write_calls[-1][2] == {"resolution": resolution}
    assert set(out) == {"row_number", "resolution", "resolved_at"}


def test_resolve_import_row_rejects_invalid_resolution():
    client = RoutingClient()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["resolve_import_row"](
            import_id=IMPORT_ID, row_number=12, resolution="merge"
        )
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_resolve_import_row_rejects_bad_uuid():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["resolve_import_row"](
            import_id="bad", row_number=12, resolution="skip"
        )
    assert client.write_calls == []


@pytest.mark.parametrize("row_number", [0, -1])
def test_resolve_import_row_rejects_bad_row_number(row_number):
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["resolve_import_row"](
            import_id=IMPORT_ID, row_number=row_number, resolution="skip"
        )
    assert client.write_calls == []


# --- safety -----------------------------------------------------------------


def test_no_commit_or_cancel_tool_registered():
    names = set(staging_tools(RoutingClient()))
    assert not any("commit" in name or "cancel" in name for name in names)


def test_stage_does_not_auto_resolve_candidates():
    client = stage_client()
    out = staging_tools(client)["stage_csv_import"](**csv_args())
    assert out["candidate_count"] == 11
    assert out["unresolved_candidate_count"] == 11
    assert out["resolved_candidate_count"] == 0
    assert all("resolution" not in path for _, path, _ in client.write_calls)


def test_no_stage4_tool_calls_a_commit_endpoint():
    client = stage_client()
    tools = staging_tools(client)
    tools["stage_csv_import"](**csv_args())
    assert all("/commit" not in path for _, path, _ in client.write_calls)


# --- request_import_publication ---------------------------------------------

APPROVAL_REQUEST_PATH = f"{IMPORT_PATH}/approval-request"

APPROVAL_RESPONSE = {
    "id": "55555555-5555-5555-5555-555555555555",
    "import_id": IMPORT_ID,
    "state": "pending",
    "fingerprint": "a" * 64,
    "requested_at": "2026-09-14T00:00:00Z",
    "expires_at": "2026-09-14T01:00:00Z",
    "requested_status": "published",
}


def publication_client():
    return RoutingClient(
        routes={},
        write_routes={("POST", APPROVAL_REQUEST_PATH): APPROVAL_RESPONSE},
    )


def test_request_publication_uses_backend_status_field_and_compacts():
    client = publication_client()
    out = staging_tools(client)["request_import_publication"](
        import_id=IMPORT_ID, status="published"
    )
    method, path, body = client.write_calls[-1]
    assert (method, path) == ("POST", APPROVAL_REQUEST_PATH)
    assert body == {"status": "published"}
    assert set(out) == {
        "approval_request_id",
        "import_id",
        "state",
        "fingerprint",
        "requested_at",
        "expires_at",
        "requested_status",
    }
    assert out["approval_request_id"] == APPROVAL_RESPONSE["id"]
    assert out["state"] == "pending"
    assert "rows" not in out


def test_request_publication_rejects_unknown_status_before_http():
    client = RoutingClient()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["request_import_publication"](
            import_id=IMPORT_ID, status="approved"
        )
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_request_publication_rejects_bad_uuid():
    client = RoutingClient()
    with pytest.raises(ToolError):
        staging_tools(client)["request_import_publication"](
            import_id="bad", status="published"
        )
    assert client.write_calls == []


def test_request_publication_calls_no_approve_or_commit_endpoint():
    client = publication_client()
    staging_tools(client)["request_import_publication"](
        import_id=IMPORT_ID, status="published"
    )
    paths = [path for _, path, _ in client.write_calls]
    assert paths == [APPROVAL_REQUEST_PATH]
    assert all("/commit" not in path for path in paths)
    assert all(not path.endswith("/approval") for path in paths)


# --- request_import_batch_publication ---------------------------------------

BATCH_ID = "66666666-6666-6666-6666-666666666666"
SECOND_IMPORT_ID = "77777777-7777-7777-7777-777777777777"
BATCH_APPROVAL_REQUEST_PATH = "/api/v1/admin/import-batches/approval-request"
BATCH_APPROVAL_RESPONSE = {
    "id": BATCH_ID,
    "state": "pending",
    "requested_status": "draft",
    "fingerprint": "b" * 64,
    "requested_at": "2026-09-14T00:00:00Z",
    "expires_at": "2026-09-14T01:00:00Z",
    "items": [
        {
            "import_id": IMPORT_ID,
            "fingerprint": "a" * 64,
            "row_count": 245,
            "layer_slug": "radio",
        },
        {
            "import_id": SECOND_IMPORT_ID,
            "fingerprint": "c" * 64,
            "row_count": 12,
            "layer_slug": "radio-dmr",
        },
    ],
}


def batch_publication_client():
    return RoutingClient(
        write_routes={
            ("POST", BATCH_APPROVAL_REQUEST_PATH): BATCH_APPROVAL_RESPONSE,
        }
    )


def test_request_batch_publication_posts_explicit_manifest_and_compacts():
    client = batch_publication_client()
    out = staging_tools(client)["request_import_batch_publication"](
        import_ids=[IMPORT_ID, SECOND_IMPORT_ID], status="draft"
    )
    method, path, body = client.write_calls[-1]
    assert (method, path) == ("POST", BATCH_APPROVAL_REQUEST_PATH)
    assert body == {"import_ids": [IMPORT_ID, SECOND_IMPORT_ID], "status": "draft"}
    assert out["batch_id"] == BATCH_ID
    assert out["state"] == "pending"
    assert out["requested_status"] == "draft"
    assert out["item_count"] == 2
    assert len(out["items"]) == 2
    assert "properties" not in out["items"][0]
    assert "content" not in out


@pytest.mark.parametrize(
    "import_ids",
    [
        [],
        [IMPORT_ID, IMPORT_ID],
        ["bad-uuid"],
        [f"00000000-0000-0000-0000-{index:012d}" for index in range(1, 22)],
    ],
)
def test_request_batch_publication_rejects_invalid_manifest_before_http(import_ids):
    client = RoutingClient()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["request_import_batch_publication"](
            import_ids=import_ids, status="draft"
        )
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_request_batch_publication_rejects_unknown_status_before_http():
    client = RoutingClient()
    with pytest.raises(ToolError) as exc:
        staging_tools(client)["request_import_batch_publication"](
            import_ids=[IMPORT_ID], status="approved"
        )
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_request_batch_publication_never_approves_or_commits():
    client = batch_publication_client()
    staging_tools(client)["request_import_batch_publication"](
        import_ids=[IMPORT_ID], status="draft"
    )
    paths = [path for _, path, _ in client.write_calls]
    assert paths == [BATCH_APPROVAL_REQUEST_PATH]
    assert all("/commit" not in path for path in paths)
    assert all(not path.endswith("/approval") for path in paths)
