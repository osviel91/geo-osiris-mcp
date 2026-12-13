import json

from helpers import RoutingClient, build_tools, tool_names

READ_TOOLS = {
    "list_layers",
    "get_layer",
    "list_features",
    "get_feature",
    "list_imports",
    "get_import",
    "list_import_rows",
    "list_sources",
    "get_source",
    "inspect_layer",
    "summarize_import",
    "infer_csv_mapping",
    "compare_dataset_to_layer",
    "health",
}

STAGING_TOOLS = {
    "propose_managed_layer",
    "create_feature",
    "stage_csv_import",
    "stage_geojson_import",
    "resolve_import_row",
    "request_import_publication",
    "request_import_batch_publication",
    "validate_external_geojson_source",
    "create_external_geojson_source",
    "sync_external_source",
}

FORBIDDEN = {
    "create_managed_layer",
    "update_layer",
    "patch_feature",
    "commit_import",
    "archive_feature",
    "delete_feature",
    "trigger_external_sync",
    "cancel_import",
}


def test_read_mode_registers_read_tools():
    names = tool_names(RoutingClient())
    assert names == READ_TOOLS
    assert names.isdisjoint(STAGING_TOOLS)
    assert names.isdisjoint(FORBIDDEN)


def test_staging_mode_adds_only_staging_tools():
    names = tool_names(RoutingClient(), mode="staging")
    assert names == READ_TOOLS | STAGING_TOOLS
    assert names.isdisjoint(FORBIDDEN)


def test_health_reachable_and_ready():
    client = RoutingClient({"/health": {"status": "ok"}, "/ready": {"status": "ok"}})
    result = build_tools(client)["health"]()
    assert result == {
        "status": "ok",
        "geo_hub": "reachable",
        "geo_hub_ready": True,
        "mode": "read",
    }


def test_health_reachable_but_not_ready():
    from geo_osiris_mcp.errors import GeoHubError

    def not_ready(params):
        raise GeoHubError("upstream_error", status=503, detail="Database unavailable")

    client = RoutingClient({"/health": {"status": "ok"}, "/ready": not_ready})
    result = build_tools(client)["health"]()
    assert result == {
        "status": "ok",
        "geo_hub": "reachable",
        "geo_hub_ready": False,
        "mode": "read",
    }


def test_health_unreachable():
    from geo_osiris_mcp.errors import GeoHubError

    def down(params):
        raise GeoHubError("unreachable")

    client = RoutingClient({"/health": down})
    result = build_tools(client)["health"]()
    assert result == {
        "status": "ok",
        "geo_hub": "unreachable",
        "geo_hub_ready": False,
        "mode": "read",
    }


def test_health_leaks_no_configuration():
    client = RoutingClient({"/health": {"status": "ok"}, "/ready": {"status": "ok"}})
    result = build_tools(client)["health"]()
    assert set(result) == {"status", "geo_hub", "geo_hub_ready", "mode"}
    blob = json.dumps(result)
    assert "http" not in blob
    assert "token" not in blob.lower()


def test_staging_mode_health_reports_mode():
    client = RoutingClient({"/health": {"status": "ok"}, "/ready": {"status": "ok"}})
    result = build_tools(client, mode="staging")["health"]()
    assert result["mode"] == "staging"
