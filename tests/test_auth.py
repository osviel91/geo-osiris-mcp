import asyncio
import hashlib

import pytest

from geo_osiris_mcp.auth import HashedTokenVerifier
from geo_osiris_mcp.config import ClientCredential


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
