import asyncio

from geo_osiris_mcp.config import Config
from geo_osiris_mcp.server import create_server

LAYER_ID = "11111111-1111-1111-1111-111111111111"
FEATURE_ID = "22222222-2222-2222-2222-222222222222"
IMPORT_ID = "33333333-3333-3333-3333-333333333333"
SOURCE_ID = "44444444-4444-4444-4444-444444444444"

LAYER = {
    "id": LAYER_ID,
    "slug": "radio",
    "name": "Radio",
    "description": "Amateur radio",
    "category": "RADIO",
    "mode": "managed",
    "geometry_types": ["Point"],
    "enabled": True,
    "style": {"label_property": "callsign"},
    "metadata_": {"duplicate_detection": {"identity_properties": ["callsign"]}},
    "revision": 4,
    "data_updated_at": "2026-09-13T00:00:00Z",
    "feature_count": 270,
    "created_at": "2026-01-01T00:00:00Z",
    "updated_at": "2026-09-13T00:00:00Z",
}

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


class RoutingClient:
    """Fake GeoHubClient that routes by path (GET) and (method, path) (writes)."""

    def __init__(self, routes=None, write_routes=None):
        self.routes = dict(routes or {})
        self.write_routes = dict(write_routes or {})
        self.calls = []
        self.write_calls = []

    def get(self, path, *, params=None):
        self.calls.append((path, params))
        if path not in self.routes:
            raise AssertionError(f"unexpected path: {path}")
        value = self.routes[path]
        return value(params) if callable(value) else value

    def post(self, path, *, json_body=None):
        return self._write("POST", path, json_body)

    def patch(self, path, *, json_body=None):
        return self._write("PATCH", path, json_body)

    def _write(self, method, path, json_body):
        self.write_calls.append((method, path, json_body))
        key = (method, path)
        if key not in self.write_routes:
            raise AssertionError(f"unexpected write: {method} {path}")
        value = self.write_routes[key]
        return value(json_body) if callable(value) else value


def make_config(mode="read"):
    return Config(geo_api_url="http://geo.test", backend_token="t", mode=mode)


def build_tools(client, mode="read"):
    server = create_server(make_config(mode), client=client)
    return {tool.name: tool.fn for tool in asyncio.run(server.list_tools())}


def tool_names(client, mode="read"):
    return set(build_tools(client, mode))
