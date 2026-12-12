"""Process configuration and permission-mode validation (fail closed)."""

import json
import os
import re
from dataclasses import dataclass, field

VALID_MODES = frozenset({"read", "staging"})
DEFAULT_MODE = "read"

VALID_TRANSPORTS = frozenset({"stdio", "http"})
DEFAULT_TRANSPORT = "stdio"
DEFAULT_PATH = "/mcp"

VALID_SCOPES = frozenset({"read", "stage"})
VALID_AUTH_BACKENDS = frozenset({"api", "static"})
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True)
class ClientCredential:
    """A client-facing MCP credential, stored only as a SHA-256 hash."""

    client_id: str
    sha256: str
    scopes: frozenset[str]


@dataclass(frozen=True)
class Config:
    geo_api_url: str
    backend_token: str
    mode: str
    transport: str = DEFAULT_TRANSPORT
    host: str | None = None
    port: int | None = None
    path: str = DEFAULT_PATH
    allowed_hosts: tuple[str, ...] = ()
    auth_backend: str = "static"
    client_tokens: tuple[ClientCredential, ...] = field(default=())

    @property
    def is_staging(self) -> bool:
        return self.mode == "staging"

    @property
    def is_http(self) -> bool:
        return self.transport == "http"

    @property
    def required_scope(self) -> str:
        """Scope a client must hold to use this service."""
        return "stage" if self.is_staging else "read"


def load_config(environ: dict[str, str] | None = None) -> Config:
    """Build a Config from the environment.

    The mode is fixed by the server (GEO_HUB_MCP_MODE) and selects which backend
    credential is required: read mode needs GEO_READ_TOKEN, staging mode needs
    GEO_STAGE_TOKEN. Unknown or empty values abort startup rather than falling
    back to the most permissive option.
    """
    env = os.environ if environ is None else environ

    geo_api_url = (env.get("GEO_API_URL") or "").strip()
    if not geo_api_url:
        raise ConfigError("GEO_API_URL is required")

    raw = env.get("GEO_HUB_MCP_MODE")
    raw_mode = DEFAULT_MODE if raw is None else raw.strip().lower()
    if raw_mode not in VALID_MODES:
        raise ConfigError(
            f"Unknown GEO_HUB_MCP_MODE {raw_mode!r}; "
            f"expected one of {sorted(VALID_MODES)}"
        )

    token_var = "GEO_STAGE_TOKEN" if raw_mode == "staging" else "GEO_READ_TOKEN"
    backend_token = env.get(token_var) or ""
    if not backend_token:
        raise ConfigError(f"{token_var} is required for mode {raw_mode!r}")

    transport_raw = env.get("GEO_MCP_TRANSPORT")
    transport = (
        DEFAULT_TRANSPORT if transport_raw is None else transport_raw.strip().lower()
    )
    if transport not in VALID_TRANSPORTS:
        raise ConfigError(
            f"Unknown GEO_MCP_TRANSPORT {transport!r}; "
            f"expected one of {sorted(VALID_TRANSPORTS)}"
        )

    host: str | None = None
    port: int | None = None
    path = DEFAULT_PATH
    allowed_hosts: tuple[str, ...] = ()
    auth_backend = "static"
    client_tokens: tuple[ClientCredential, ...] = ()

    if transport == "http":
        host = (env.get("GEO_MCP_HOST") or "").strip()
        if not host:
            raise ConfigError("GEO_MCP_HOST is required when GEO_MCP_TRANSPORT=http")

        raw_port = (env.get("GEO_MCP_PORT") or "").strip()
        if not raw_port:
            raise ConfigError("GEO_MCP_PORT is required when GEO_MCP_TRANSPORT=http")
        try:
            port = int(raw_port)
        except ValueError:
            raise ConfigError(f"GEO_MCP_PORT {raw_port!r} is not an integer") from None
        if not 1 <= port <= 65535:
            raise ConfigError(f"GEO_MCP_PORT {port} is out of range")

        path = (env.get("GEO_MCP_PATH") or DEFAULT_PATH).strip() or DEFAULT_PATH
        if not path.startswith("/"):
            raise ConfigError("GEO_MCP_PATH must start with '/'")

        raw_hosts = (env.get("GEO_MCP_ALLOWED_HOSTS") or "").strip()
        allowed_hosts = tuple(
            item.strip() for item in raw_hosts.split(",") if item.strip()
        )
        if not allowed_hosts:
            raise ConfigError(
                "GEO_MCP_ALLOWED_HOSTS is required when GEO_MCP_TRANSPORT=http"
            )

        auth_backend = _resolve_auth_backend(env)
        if auth_backend == "static":
            client_tokens = _load_client_tokens(env)

    return Config(
        geo_api_url=geo_api_url.rstrip("/"),
        backend_token=backend_token,
        mode=raw_mode,
        transport=transport,
        host=host,
        port=port,
        path=path,
        allowed_hosts=allowed_hosts,
        auth_backend=auth_backend,
        client_tokens=client_tokens,
    )


def _resolve_auth_backend(env: dict[str, str]) -> str:
    """Resolve the HTTP client-auth backend (api|static) with legacy inference.

    Explicit ``GEO_MCP_AUTH_BACKEND=api`` fails startup if the legacy static
    client-token config is still present, so a half-migrated service can never
    silently fall back to static hashes.
    """
    raw = (env.get("GEO_MCP_AUTH_BACKEND") or "").strip().lower()
    legacy_configured = bool(
        (env.get("GEO_MCP_CLIENT_TOKENS") or "").strip()
        or (env.get("GEO_MCP_CLIENT_TOKENS_FILE") or "").strip()
    )
    if not raw:
        return "static" if legacy_configured else "api"
    if raw not in VALID_AUTH_BACKENDS:
        raise ConfigError(
            f"Unknown GEO_MCP_AUTH_BACKEND {raw!r}; "
            f"expected one of {sorted(VALID_AUTH_BACKENDS)}"
        )
    if raw == "api" and legacy_configured:
        raise ConfigError(
            "GEO_MCP_AUTH_BACKEND=api conflicts with the legacy "
            "GEO_MCP_CLIENT_TOKENS/GEO_MCP_CLIENT_TOKENS_FILE config; "
            "remove the static client-token configuration"
        )
    return raw


def _load_client_tokens(env: dict[str, str]) -> tuple[ClientCredential, ...]:
    """Load client credentials from an inline JSON string or a JSON file.

    Only SHA-256 hashes are accepted; plaintext client tokens must never be
    placed in the server environment or config.
    """
    raw = (env.get("GEO_MCP_CLIENT_TOKENS") or "").strip()
    file_path = (env.get("GEO_MCP_CLIENT_TOKENS_FILE") or "").strip()
    if not raw and not file_path:
        raise ConfigError(
            "GEO_MCP_CLIENT_TOKENS_FILE or GEO_MCP_CLIENT_TOKENS is required "
            "when GEO_MCP_TRANSPORT=http"
        )
    if raw and file_path:
        raise ConfigError(
            "set only one of GEO_MCP_CLIENT_TOKENS_FILE or GEO_MCP_CLIENT_TOKENS"
        )
    if file_path:
        try:
            with open(file_path, encoding="utf-8") as handle:
                raw = handle.read()
        except OSError as error:
            raise ConfigError(
                f"cannot read GEO_MCP_CLIENT_TOKENS_FILE: {error}"
            ) from None

    try:
        parsed = json.loads(raw)
    except ValueError as error:
        raise ConfigError(f"client tokens are not valid JSON: {error}") from None
    if not isinstance(parsed, dict) or not parsed:
        raise ConfigError("client tokens must be a non-empty JSON object")

    credentials: list[ClientCredential] = []
    for client_id, entry in parsed.items():
        if not isinstance(client_id, str) or not client_id.strip():
            raise ConfigError("client token entries need a non-empty client id")
        if not isinstance(entry, dict):
            raise ConfigError(f"client {client_id!r} must map to an object")
        digest = entry.get("sha256")
        if not isinstance(digest, str) or not _SHA256_RE.match(digest):
            raise ConfigError(f"client {client_id!r} has an invalid sha256")
        scopes = entry.get("scopes")
        if (
            not isinstance(scopes, list)
            or not scopes
            or not all(isinstance(scope, str) for scope in scopes)
        ):
            raise ConfigError(f"client {client_id!r} needs a non-empty scopes list")
        unknown = set(scopes) - VALID_SCOPES
        if unknown:
            raise ConfigError(
                f"client {client_id!r} has unknown scopes {sorted(unknown)}"
            )
        credentials.append(
            ClientCredential(
                client_id=client_id,
                sha256=digest.lower(),
                scopes=frozenset(scopes),
            )
        )

    return tuple(credentials)
