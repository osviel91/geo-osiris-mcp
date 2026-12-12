import asyncio
import hashlib
import json

import httpx

from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import ClientCredential, Config
from geo_osiris_mcp.server import create_server

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}


def _credential(client_id: str, token: str, scopes) -> ClientCredential:
    return ClientCredential(
        client_id=client_id,
        sha256=hashlib.sha256(token.encode()).hexdigest(),
        scopes=frozenset(scopes),
    )


def _config(mode: str, backend_token: str, credentials) -> Config:
    return Config(
        geo_api_url="http://geo.test",
        backend_token=backend_token,
        mode=mode,
        transport="http",
        host="127.0.0.1",
        port=8765,
        path="/mcp",
        allowed_hosts=("127.0.0.1:8765",),
        client_tokens=tuple(credentials),
    )


def _app(config: Config):
    return create_server(config, client=object()).http_app(
        host_origin_protection=True,
        allowed_hosts=list(config.allowed_hosts),
        allowed_origins=[],
    )


async def _post(
    app,
    token: str | None,
    *,
    host: str = "127.0.0.1:8765",
    origin: str | None = None,
):
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "Host": host,
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if origin is not None:
        headers["Origin"] = origin
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=transport, base_url=f"http://{host}"
        ) as client:
            return await client.post("/mcp", json=INITIALIZE, headers=headers)


def _status(app, token, *, host="127.0.0.1:8765", origin=None) -> int:
    return asyncio.run(_post(app, token, host=host, origin=origin)).status_code


def test_missing_token_is_401():
    app = _app(_config("read", "backend", [_credential("c", "tok", ["read"])]))
    assert _status(app, None) == 401


def test_unknown_token_is_401():
    app = _app(_config("read", "backend", [_credential("c", "tok", ["read"])]))
    assert _status(app, "nope") == 401


def test_valid_read_token_is_accepted():
    app = _app(_config("read", "backend", [_credential("c", "tok", ["read"])]))
    assert _status(app, "tok") in (200, 202)


def test_stage_service_rejects_read_only_client():
    app = _app(_config("staging", "backend", [_credential("c", "tok", ["read"])]))
    assert _status(app, "tok") == 401


def test_stage_service_accepts_stage_client():
    app = _app(_config("staging", "backend", [_credential("c", "tok", ["stage"])]))
    assert _status(app, "tok") in (200, 202)


def _api_handler(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if body.get("token_hash") == hashlib.sha256(b"tok").hexdigest():
        return httpx.Response(
            200,
            json={
                "active": True,
                "client_id": "c",
                "mode": "read",
                "scopes": ["read"],
            },
        )
    return httpx.Response(200, json={"active": False})


def _api_app():
    config = Config(
        geo_api_url="http://geo.test",
        backend_token="backend",
        mode="read",
        transport="http",
        host="127.0.0.1",
        port=8765,
        path="/mcp",
        allowed_hosts=("127.0.0.1:8765",),
        auth_backend="api",
    )
    client = GeoHubClient(config, transport=httpx.MockTransport(_api_handler))
    return _app_with(config, client)


def _app_with(config: Config, client):
    return create_server(config, client=client).http_app(
        host_origin_protection=True,
        allowed_hosts=list(config.allowed_hosts),
        allowed_origins=[],
    )


def test_api_backend_accepts_valid_token():
    assert _status(_api_app(), "tok") in (200, 202)


def test_api_backend_rejects_unknown_token():
    assert _status(_api_app(), "nope") == 401


def test_api_backend_rejects_missing_token():
    assert _status(_api_app(), None) == 401
