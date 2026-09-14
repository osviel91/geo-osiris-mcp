"""Per-client MCP authentication backed by hashed bearer credentials.

The Geo API backend credential is never exposed here: clients present their own
MCP credential, which is hashed and compared in constant time. Only the
resulting client_id (and its scopes) is attached to the request.
"""

import hashlib
import hmac
import logging

from fastmcp.server.auth import AccessToken, TokenVerifier

from geo_osiris_mcp.config import ClientCredential

logger = logging.getLogger("geo_osiris_mcp.auth")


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
