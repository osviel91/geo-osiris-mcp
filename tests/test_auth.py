import asyncio
import hashlib
import json

import httpx
import pytest

from geo_osiris_mcp.auth import ApiTokenVerifier, HashedTokenVerifier
from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import ClientCredential, Config


def _credential(client_id: str, token: str, scopes) -> ClientCredential:
    return ClientCredential(
        client_id=client_id,
        sha256=hashlib.sha256(token.encode()).hexdigest(),
        scopes=frozenset(scopes),
    )


def _verify(verifier: HashedTokenVerifier, token: str):
    return asyncio.run(verifier.verify_token(token))


def test_read_service_accepts_read_client():
    verifier = HashedTokenVerifier(
        (_credential("hermes-mac-read", "read-token", ["read"]),),
        required_scope="read",
    )
    access = _verify(verifier, "read-token")
    assert access is not None
    assert access.client_id == "hermes-mac-read"
    assert "read" in access.scopes


def test_unknown_token_is_rejected():
    verifier = HashedTokenVerifier(
        (_credential("hermes-mac-read", "read-token", ["read"]),),
        required_scope="read",
    )
    assert _verify(verifier, "wrong-token") is None


def test_stage_client_is_rejected_by_read_service():
    verifier = HashedTokenVerifier(
        (_credential("hermes-mac-stage", "stage-token", ["stage"]),),
        required_scope="read",
    )
    assert _verify(verifier, "stage-token") is None


def test_read_only_client_is_rejected_by_stage_service():
    verifier = HashedTokenVerifier(
        (_credential("hermes-mac-read", "read-token", ["read"]),),
        required_scope="stage",
    )
    assert _verify(verifier, "read-token") is None


def test_stage_client_is_accepted_by_stage_service():
    verifier = HashedTokenVerifier(
        (_credential("hermes-mac-stage", "stage-token", ["stage"]),),
        required_scope="stage",
    )
    access = _verify(verifier, "stage-token")
    assert access is not None
    assert access.client_id == "hermes-mac-stage"


def test_empty_credentials_fail_closed():
    with pytest.raises(ValueError):
        HashedTokenVerifier((), required_scope="read")


def _api(handler, *, mode="read", required_scope="read") -> ApiTokenVerifier:
    config = Config(
        geo_api_url="http://geo.test",
        backend_token="backend",
        mode=mode,
    )
    client = GeoHubClient(config, transport=httpx.MockTransport(handler))
    return ApiTokenVerifier(client, required_scope=required_scope, mode=mode)


def _active_response(mode="read", scopes=("read",), client_id="hermes-mac-read"):
    return httpx.Response(
        200,
        json={
            "active": True,
            "client_id": client_id,
            "mode": mode,
            "scopes": list(scopes),
        },
    )


def test_api_accepts_active_token_and_hashes_before_sending():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _active_response()

    verifier = _api(handler)
    access = _verify(verifier, "read-token")
    assert access is not None
    assert access.client_id == "hermes-mac-read"
    assert access.scopes == ["read"]

    sent = json.loads(requests[0].content)
    assert sent == {"token_hash": hashlib.sha256(b"read-token").hexdigest()}
    assert b"read-token" not in requests[0].content
    assert requests[0].headers["Authorization"] == "Bearer backend"


def test_api_rejects_inactive_token():
    verifier = _api(lambda request: httpx.Response(200, json={"active": False}))
    assert _verify(verifier, "read-token") is None


def test_api_rejects_mode_mismatch():
    verifier = _api(
        lambda request: _active_response(mode="staging"), required_scope="read"
    )
    assert _verify(verifier, "read-token") is None


def test_api_rejects_missing_required_scope():
    verifier = _api(lambda request: _active_response(scopes=("stage",)))
    assert _verify(verifier, "read-token") is None


def test_api_rejects_extra_scope():
    verifier = _api(lambda request: _active_response(scopes=("read", "stage")))
    assert _verify(verifier, "read-token") is None


def test_api_rejects_missing_client_id():
    verifier = _api(
        lambda request: httpx.Response(
            200,
            json={"active": True, "mode": "read", "scopes": ["read"]},
        )
    )
    assert _verify(verifier, "read-token") is None


def test_api_rejects_malformed_response():
    verifier = _api(lambda request: httpx.Response(200, json=["not", "an", "object"]))
    assert _verify(verifier, "read-token") is None


def test_api_fails_closed_on_http_error():
    verifier = _api(lambda request: httpx.Response(500, json={}))
    assert _verify(verifier, "read-token") is None


def test_api_fails_closed_on_network_error(caplog):
    token = "read-token"
    token_hash = hashlib.sha256(token.encode()).hexdigest()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    verifier = _api(handler)
    assert _verify(verifier, token) is None
    assert token not in caplog.text
    assert token_hash not in caplog.text


def test_api_stage_service_accepts_stage_scope():
    verifier = _api(
        lambda request: _active_response(mode="staging", scopes=("stage",)),
        mode="staging",
        required_scope="stage",
    )
    access = _verify(verifier, "stage-token")
    assert access is not None
    assert access.scopes == ["stage"]


def test_api_read_service_rejects_stage_scope():
    verifier = _api(lambda request: _active_response(scopes=("stage",)))
    assert _verify(verifier, "read-token") is None
