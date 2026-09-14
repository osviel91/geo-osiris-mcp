import httpx
import pytest

from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import Config
from geo_osiris_mcp.errors import GeoHubError

TOKEN = "super-secret-token"


def make_client(handler) -> tuple[GeoHubClient, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    config = Config(geo_api_url="http://geo.test", backend_token=TOKEN, mode="read")
    return GeoHubClient(config, transport=httpx.MockTransport(wrapped)), requests


def test_get_returns_json_and_sends_bearer():
    client, requests = make_client(
        lambda request: httpx.Response(200, json={"ok": True})
    )
    assert client.get("/api/v1/admin/layers") == {"ok": True}
    assert requests[0].headers["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "auth_failed"),
        (403, "auth_failed"),
        (404, "not_found"),
        (409, "conflict"),
        (422, "validation_failed"),
        (500, "upstream_error"),
        (503, "upstream_error"),
    ],
)
def test_status_mapping(status, code):
    client, _ = make_client(
        lambda request: httpx.Response(status, json={"detail": "boom"})
    )
    with pytest.raises(GeoHubError) as exc:
        client.get("/api/v1/admin/layers")
    assert exc.value.code == code
    assert exc.value.status == status
    assert exc.value.detail == "boom"


def test_validation_detail_list_is_preserved():
    body = {"detail": [{"loc": ["body", "limit"], "msg": "bad"}]}
    client, _ = make_client(lambda request: httpx.Response(422, json=body))
    with pytest.raises(GeoHubError) as exc:
        client.get("/api/v1/admin/layers")
    assert "bad" in exc.value.detail


def test_token_never_appears_in_error_detail():
    client, _ = make_client(
        lambda request: httpx.Response(401, json={"detail": f"bad token {TOKEN}"})
    )
    with pytest.raises(GeoHubError) as exc:
        client.get("/api/v1/admin/layers")
    assert TOKEN not in str(exc.value)
    assert TOKEN not in (exc.value.detail or "")


def test_timeout_maps_to_upstream_timeout():
    def handler(request):
        raise httpx.ConnectTimeout("timed out")

    client, _ = make_client(handler)
    with pytest.raises(GeoHubError) as exc:
        client.get("/api/v1/admin/layers")
    assert exc.value.code == "upstream_timeout"


def test_connection_error_maps_to_unreachable():
    def handler(request):
        raise httpx.ConnectError("refused")

    client, _ = make_client(handler)
    with pytest.raises(GeoHubError) as exc:
        client.get("/api/v1/admin/layers")
    assert exc.value.code == "unreachable"


def test_redirects_are_not_followed():
    client, requests = make_client(
        lambda request: httpx.Response(302, headers={"location": "http://evil.test"})
    )
    with pytest.raises(GeoHubError) as exc:
        client.get("/api/v1/admin/layers")
    assert exc.value.code == "upstream_error"
    assert len(requests) == 1


def test_writes_are_not_retried():
    client, requests = make_client(lambda request: httpx.Response(503, json={}))
    with pytest.raises(GeoHubError):
        client._request("POST", "/api/v1/admin/layers", json_body={})
    assert len(requests) == 1


def test_invalid_json_body_maps_to_upstream_error():
    client, _ = make_client(lambda request: httpx.Response(200, text="not json"))
    with pytest.raises(GeoHubError) as exc:
        client.get("/api/v1/admin/layers")
    assert exc.value.code == "upstream_error"
