"""Per-client MCP authentication backed by hashed bearer credentials.

Two backends share one contract: clients present bearer credentials to MCP; the
verifier hashes them before remote verification and never logs or persists them.
The raw value is not sent upstream; downstream authorization uses the verified
``client_id`` and scopes.

- ``HashedTokenVerifier`` (static): compare against locally stored SHA-256 hashes.
- ``ApiTokenVerifier`` (api): ask the Geo API credential store to verify the hash.
"""

import asyncio
import hashlib
import hmac
import logging

from fastmcp.server.auth import AccessToken, TokenVerifier

from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import ClientCredential

logger = logging.getLogger("geo_osiris_mcp.auth")

VERIFY_PATH = "/api/v1/mcp-auth/verify"


class HashedTokenVerifier(TokenVerifier):
    """Verify client bearer tokens against stored SHA-256 hashes.

    Credentials are removed by deleting an entry from the configured set and
    restarting the service.
    """

    def __init__(
        self,
        credentials: tuple[ClientCredential, ...],
        *,
        required_scope: str,
    ) -> None:
        super().__init__()
        self._required_scope = required_scope
        self._by_hash = {cred.sha256: cred for cred in credentials}
        if not self._by_hash:
            raise ValueError("at least one client credential is required")

    async def verify_token(self, token: str) -> AccessToken | None:
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        match: ClientCredential | None = None
        for stored, credential in self._by_hash.items():
            if hmac.compare_digest(stored, digest):
                match = credential
        if match is None:
            logger.warning("mcp auth rejected: unknown client token")
            return None
        if self._required_scope not in match.scopes:
            logger.warning(
                "mcp auth rejected: client_id=%s lacks scope=%s",
                match.client_id,
                self._required_scope,
            )
            return None
        logger.info("mcp auth accepted: client_id=%s", match.client_id)
        return AccessToken(
            token=token,
            client_id=match.client_id,
            scopes=sorted(match.scopes),
        )


class ApiTokenVerifier(TokenVerifier):
    """Verify client bearer tokens against the Geo API credential store.

    Only the SHA-256 hash of the presented token is sent; the raw token never
    leaves the process. Every non-accepting outcome fails closed to ``None``,
    and only generic rejection/unavailable messages are logged.
    """

    def __init__(
        self,
        client: GeoHubClient,
        *,
        required_scope: str,
        mode: str,
    ) -> None:
        super().__init__()
        self._client = client
        self._required_scope = required_scope
        self._mode = mode

    async def verify_token(self, token: str) -> AccessToken | None:
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        try:
            result = await asyncio.to_thread(
                self._client.post, VERIFY_PATH, json_body={"token_hash": digest}
            )
        except Exception:
            # Fail closed: no token, hash, body, or error detail is logged.
            logger.warning("mcp auth unavailable: geo api verify failed")
            return None

        if not isinstance(result, dict):
            logger.warning("mcp auth rejected: malformed verify response")
            return None
        if result.get("active") is not True:
            logger.warning("mcp auth rejected: token inactive")
            return None
        if result.get("mode") != self._mode:
            logger.warning("mcp auth rejected: mode mismatch")
            return None
        scopes = result.get("scopes")
        if scopes != [self._required_scope]:
            logger.warning("mcp auth rejected: missing required scope")
            return None
        client_id = result.get("client_id")
        if not isinstance(client_id, str) or not client_id.strip():
            logger.warning("mcp auth rejected: invalid client_id")
            return None

        logger.info("mcp auth accepted: client_id=%s", client_id)
        return AccessToken(
            token=token,
            client_id=client_id,
            scopes=sorted(scopes),
        )
