import json

import pytest
from fastmcp.exceptions import ToolError
from helpers import IMPORT_ID, LAYER, LAYER_ID, RoutingClient, build_tools

LAYER_PATH = f"/api/v1/admin/layers/{LAYER_ID}"
LAYER_FEATURES = f"{LAYER_PATH}/features"
POST_IMPORTS = "/api/v1/admin/imports"
IMPORT_PATH = f"/api/v1/admin/imports/{IMPORT_ID}"
IMPORT_ROWS = f"{IMPORT_PATH}/rows"

CSV_CONTENT = (
    "name,lat,lon,value,modes\nalpha,40.4,-3.7,12.5,[1]\nbeta,40.5,-3.6,14.0,[2]\n"
)

SUPPLIED_MAPPING = {
    "latitude": "lat",
    "longitude": "lon",
    "properties": {"name": "name"},
}

IMPORT_RESPONSE = {
    "id": IMPORT_ID,
    "layer_id": LAYER_ID,
    "filename": "dataset.csv",
    "format": "csv",
    "status": "validated",
    "row_count": 2,
    "valid_count": 2,
    "invalid_count": 0,
    "candidate_count": 0,
    "resolved_candidate_count": 0,
    "unresolved_candidate_count": 0,
    "mapping_version": "2",
}


def payload(exc: pytest.ExceptionInfo) -> dict:
    return json.loads(str(exc.value))


def infer(client, **kwargs):
    return build_tools(client)["infer_csv_mapping"](**kwargs)


def compare(client, mode="read", **kwargs):
    return build_tools(client, mode)["compare_dataset_to_layer"](**kwargs)


def stage_client(routes=None):
    return RoutingClient(
        routes={LAYER_PATH: LAYER, IMPORT_PATH: IMPORT_RESPONSE, **(routes or {})},
        write_routes={("POST", POST_IMPORTS): {"id": IMPORT_ID}},
    )


# --- infer_csv_mapping: coordinates ----------------------------------------


def test_infer_common_coordinate_aliases():
    out = infer(
        RoutingClient(),
        headers=["name", "lat", "lon", "value", "modes"],
        sample_rows=[
            ["alpha", "40.4", "-3.7", "12.5", "[1]"],
            ["beta", "40.5", "-3.6", "14.0", "[2]"],
        ],
        desired_properties=["name", "value", "modes"],
    )
    assert out["latitude"] == "lat"
    assert out["longitude"] == "lon"
    assert out["confidence"]["latitude"] == "high"
    assert out["confidence"]["longitude"] == "high"


@pytest.mark.parametrize("header", ["latitude", "y"])
def test_infer_latitude_aliases(header):
    out = infer(
        RoutingClient(),
        headers=["lat_check", header, "lon"],
        sample_rows=[["x", "1.0", "2.0"]],
    )
    assert out["latitude"] == header


@pytest.mark.parametrize("header", ["longitude", "lng", "long", "x"])
def test_infer_longitude_aliases(header):
    out = infer(
        RoutingClient(),
        headers=["lat", header],
        sample_rows=[["1.0", "2.0"]],
    )
    assert out["longitude"] == header


def test_infer_missing_coordinates_returns_null_and_explains():
    out = infer(
        RoutingClient(),
        headers=["name", "value"],
        sample_rows=[["alpha", "1"]],
    )
    assert out["latitude"] is None
    assert out["longitude"] is None
    assert any("latitude" in note for note in out["notes"])
    assert "latitude" not in out["confidence"]


def test_infer_non_numeric_coordinates_are_not_trusted():
    out = infer(
        RoutingClient(),
        headers=["name", "lat", "lon"],
        sample_rows=[["alpha", "north", "west"]],
    )
    assert out["latitude"] is None
    assert out["longitude"] is None
    assert out["confidence"]["latitude"] == "low"
    assert any("not numeric" in note for note in out["notes"])


# --- infer_csv_mapping: external_id ----------------------------------------


@pytest.mark.parametrize("header", ["external_id", "source_record_id", "id"])
def test_infer_external_id_aliases(header):
    out = infer(
        RoutingClient(),
        headers=[header, "lat", "lon"],
        sample_rows=[["a1", "1.0", "2.0"]],
    )
    assert out["external_id"] == header


# --- infer_csv_mapping: type inference -------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("7", "integer"),
        ("7.5", "number"),
        ("true", "boolean"),
        ("[1]", "json"),
    ],
)
def test_infer_structured_types(value, expected):
    out = infer(
        RoutingClient(),
        headers=["lat", "lon", "v"],
        sample_rows=[["1.0", "2.0", value], ["3.0", "4.0", value]],
        desired_properties=["v"],
    )
    assert out["properties"]["v"] == {"column": "v", "type": expected}


def test_infer_string_falls_back_to_plain_column():
    out = infer(
        RoutingClient(),
        headers=["lat", "lon", "v"],
        sample_rows=[["1.0", "2.0", "alpha"]],
        desired_properties=["v"],
    )
    assert out["properties"]["v"] == "v"
    assert "v" not in out["confidence"]


def test_infer_mixed_samples_fall_back_to_string_with_note():
    out = infer(
        RoutingClient(),
        headers=["lat", "lon", "v"],
        sample_rows=[["1.0", "2.0", "7"], ["3.0", "4.0", "alpha"]],
        desired_properties=["v"],
    )
    assert out["properties"]["v"] == "v"
    assert any("defaulted to string" in note for note in out["notes"])


def test_infer_empty_values_do_not_dominate():
    out = infer(
        RoutingClient(),
        headers=["lat", "lon", "v"],
        sample_rows=[["1.0", "2.0", ""], ["3.0", "4.0", "7"]],
        desired_properties=["v"],
    )
    assert out["properties"]["v"] == {"column": "v", "type": "integer"}


def test_infer_empty_samples_default_to_string():
    out = infer(
        RoutingClient(),
        headers=["lat", "lon", "v"],
        sample_rows=[["", "", ""]],
        desired_properties=["v"],
    )
    assert out["properties"]["v"] == "v"
    assert any("no non-empty samples" in note for note in out["notes"])


def test_infer_single_sample_lowers_confidence():
    out = infer(
        RoutingClient(),
        headers=["lat", "lon", "v"],
        sample_rows=[["1.0", "2.0", "7"]],
        desired_properties=["v"],
    )
    assert out["confidence"]["v"] == "low"
    assert any("single sample" in note for note in out["notes"])


# --- infer_csv_mapping: desired_properties and isolation --------------------


def test_infer_desired_properties_filter():
    out = infer(
        RoutingClient(),
        headers=["name", "lat", "lon", "value"],
        sample_rows=[["alpha", "1.0", "2.0", "7"]],
        desired_properties=["value"],
    )
    assert set(out["properties"]) == {"value"}


def test_infer_empty_desired_properties_maps_nothing():
    out = infer(
        RoutingClient(),
        headers=["name", "lat", "lon"],
        sample_rows=[["alpha", "1.0", "2.0"]],
        desired_properties=[],
    )
    assert out["properties"] == {}


def test_infer_missing_desired_property_is_not_invented():
    out = infer(
        RoutingClient(),
        headers=["name", "lat", "lon"],
        sample_rows=[["alpha", "1.0", "2.0"]],
        desired_properties=["ghost"],
    )
    assert "ghost" not in out["properties"]
    assert any("ghost" in note for note in out["notes"])


def test_infer_coordinates_not_duplicated_as_properties():
    out = infer(
        RoutingClient(),
        headers=["name", "lat", "lon"],
        sample_rows=[["alpha", "1.0", "2.0"]],
    )
    assert set(out["properties"]) == {"name"}


def test_infer_makes_no_network_calls():
    client = RoutingClient()
    infer(client, headers=["lat", "lon"], sample_rows=[["1", "2"]])
    assert client.calls == []
    assert client.write_calls == []


def test_infer_rejects_bad_headers():
    with pytest.raises(ToolError) as exc:
        infer(RoutingClient(), headers=[])
    assert payload(exc)["code"] == "invalid_input"


# --- compare stage=false ----------------------------------------------------


def test_compare_advisory_zero_writes_supplied_mapping():
    client = RoutingClient({LAYER_PATH: LAYER})
    out = compare(
        client,
        layer_id=LAYER_ID,
        filename="dataset.csv",
        csv_content=CSV_CONTENT,
        mapping=SUPPLIED_MAPPING,
    )
    assert out["authoritative"] is False
    assert out["mapping"] == SUPPLIED_MAPPING
    assert out["mapping_source"] == "supplied"
    assert out["dataset"] == {"format": "csv", "estimated_rows": 2}
    assert out["layer"] == {"id": LAYER_ID, "slug": "radio", "feature_count": 270}
    assert client.write_calls == []
    assert any("not authoritative" in note for note in out["notes"])


def test_compare_advisory_infers_mapping_when_absent():
    client = RoutingClient({LAYER_PATH: LAYER})
    out = compare(
        client,
        layer_id=LAYER_ID,
        filename="dataset.csv",
        csv_content=CSV_CONTENT,
    )
    assert out["authoritative"] is False
    assert out["mapping_source"] == "inferred"
    assert out["mapping"]["latitude"] == "lat"
    assert out["mapping"]["longitude"] == "lon"
    assert out["mapping"]["properties"]["value"] == {
        "column": "value",
        "type": "number",
    }
    assert client.write_calls == []


def test_compare_advisory_labels_are_non_authoritative():
    feature = {
        "id": "f1",
        "external_id": "alpha",
        "properties": {"callsign": "alpha"},
        "geometry": None,
        "status": "draft",
    }
    client = RoutingClient(
        {LAYER_PATH: LAYER, LAYER_FEATURES: {"items": [feature], "next_cursor": None}}
    )
    out = compare(
        client,
        layer_id=LAYER_ID,
        filename="dataset.csv",
        csv_content="external_id,lat,lon,callsign\nalpha,40.4,-3.7,alpha\n",
        mapping={
            "latitude": "lat",
            "longitude": "lon",
            "external_id": "external_id",
            "properties": {"callsign": "callsign"},
        },
    )
    labels = {match["label"] for match in out["advisory_matches"]}
    assert labels == {"advisory_existing_external_id", "advisory_identity_match"}
    assert all(label.startswith("advisory_") for label in labels)
    assert out["authoritative"] is False
    assert client.write_calls == []


def test_compare_advisory_ambiguous_coordinates_block_staging():
    client = RoutingClient({LAYER_PATH: LAYER})
    out = compare(
        client,
        mode="staging",
        layer_id=LAYER_ID,
        filename="dataset.csv",
        csv_content="name,value\nalpha,1\n",
        stage=True,
    )
    assert out["authoritative"] is False
    assert out["mapping"]["latitude"] is None
    assert client.write_calls == []
    assert any("explicit mapping" in note for note in out["notes"])


def test_compare_geojson_advisory():
    client = RoutingClient({LAYER_PATH: LAYER})
    out = compare(
        client,
        layer_id=LAYER_ID,
        filename="dataset.geojson",
        geojson_content=(
            '{"type":"FeatureCollection","features":'
            '[{"type":"Feature","geometry":{},"properties":{}}]}'
        ),
    )
    assert out["authoritative"] is False
    assert out["dataset"] == {"format": "geojson", "estimated_rows": 1}
    assert client.write_calls == []


# --- compare stage=true -----------------------------------------------------


def test_compare_stage_true_creates_exactly_one_import():
    client = stage_client()
    out = compare(
        client,
        mode="staging",
        layer_id=LAYER_ID,
        filename="dataset.csv",
        csv_content=CSV_CONTENT,
        mapping=SUPPLIED_MAPPING,
        stage=True,
    )
    assert out["authoritative"] is True
    assert out["import"]["commit_ready"] is True
    assert out["candidate_preview"] == []
    assert out["candidate_preview_truncated"] is False
    assert len(client.write_calls) == 1
    method, path, body = client.write_calls[0]
    assert (method, path) == ("POST", POST_IMPORTS)
    assert body["format"] == "csv"
    assert body["csv_mapping"] == SUPPLIED_MAPPING
    assert all("/resolution" not in p for _, p, _ in client.write_calls)
    assert all("/commit" not in p for _, p, _ in client.write_calls)
    assert IMPORT_PATH in [path for path, _ in client.calls]


def test_compare_stage_true_uses_inferred_mapping():
    client = stage_client()
    compare(
        client,
        mode="staging",
        layer_id=LAYER_ID,
        filename="dataset.csv",
        csv_content=CSV_CONTENT,
        stage=True,
    )
    mapping = client.write_calls[-1][2]["csv_mapping"]
    assert mapping["latitude"] == "lat"
    assert mapping["longitude"] == "lon"
    assert mapping["properties"]["value"] == {"column": "value", "type": "number"}


def test_compare_stage_true_reuses_summarize_import_readiness():
    client = stage_client()
    out = compare(
        client,
        mode="staging",
        layer_id=LAYER_ID,
        filename="dataset.csv",
        csv_content=CSV_CONTENT,
        mapping=SUPPLIED_MAPPING,
        stage=True,
    )
    assert set(out["import"]) >= {
        "commit_ready",
        "reason",
        "unresolved_candidate_count",
    }
    assert out["import"]["reason"] is None


def test_compare_stage_true_candidate_preview_is_bounded():
    response = {
        **IMPORT_RESPONSE,
        "candidate_count": 11,
        "unresolved_candidate_count": 11,
    }
    rows = {
        "items": [
            {
                "row_number": number,
                "external_id": f"x{number}",
                "geometry": None,
                "properties": {},
                "validation_error": None,
                "candidate_feature_ids": ["f1"],
                "candidate_matches": [
                    {
                        "feature_id": "f1",
                        "reasons": [{"type": "external_id"}],
                        "summary": {"label": "alpha"},
                    }
                ],
                "resolution": None,
                "resolved_at": None,
            }
            for number in range(1, 4)
        ],
        "next_cursor": "more",
    }
    client = RoutingClient(
        routes={LAYER_PATH: LAYER, IMPORT_PATH: response, IMPORT_ROWS: rows},
        write_routes={("POST", POST_IMPORTS): {"id": IMPORT_ID}},
    )
    out = compare(
        client,
        mode="staging",
        layer_id=LAYER_ID,
        filename="dataset.csv",
        csv_content=CSV_CONTENT,
        mapping=SUPPLIED_MAPPING,
        stage=True,
    )
    assert out["import"]["commit_ready"] is False
    assert out["candidate_preview_truncated"] is True
    assert len(out["candidate_preview"]) == 3
    assert out["candidate_preview"][0]["candidate_matches"][0] == {
        "feature_id": "f1",
        "reasons": [{"type": "external_id"}],
    }
    assert (IMPORT_ROWS, {"limit": 10, "state": "candidate"}) in client.calls


def test_compare_geojson_stage_true():
    client = RoutingClient(
        routes={
            LAYER_PATH: LAYER,
            IMPORT_PATH: {**IMPORT_RESPONSE, "format": "geojson"},
        },
        write_routes={("POST", POST_IMPORTS): {"id": IMPORT_ID}},
    )
    out = compare(
        client,
        mode="staging",
        layer_id=LAYER_ID,
        filename="dataset.geojson",
        geojson_content=(
            '{"type":"FeatureCollection","features":'
            '[{"type":"Feature","geometry":{},"properties":{}}]}'
        ),
        stage=True,
    )
    assert out["authoritative"] is True
    assert client.write_calls[-1][2]["format"] == "geojson"


# --- compare: validation and safety -----------------------------------------


def test_compare_stage_true_requires_staging_mode():
    client = RoutingClient({LAYER_PATH: LAYER})
    with pytest.raises(ToolError) as exc:
        compare(
            client,
            layer_id=LAYER_ID,
            filename="dataset.csv",
            csv_content=CSV_CONTENT,
            mapping=SUPPLIED_MAPPING,
            stage=True,
        )
    assert payload(exc)["code"] == "forbidden"
    assert client.write_calls == []


@pytest.mark.parametrize(
    ("csv_content", "geojson_content"),
    [
        (CSV_CONTENT, '{"type":"FeatureCollection","features":[]}'),
        (None, None),
    ],
)
def test_compare_requires_exactly_one_dataset(csv_content, geojson_content):
    client = RoutingClient({LAYER_PATH: LAYER})
    with pytest.raises(ToolError) as exc:
        compare(
            client,
            layer_id=LAYER_ID,
            filename="dataset.csv",
            csv_content=csv_content,
            geojson_content=geojson_content,
        )
    assert payload(exc)["code"] == "invalid_input"
    assert client.write_calls == []


def test_no_publication_tool_is_registered():
    names = set(build_tools(RoutingClient(), "staging"))
    forbidden = ("commit", "publish", "archive", "cancel", "sync", "delete")
    assert not any(term in name for name in names for term in forbidden)
