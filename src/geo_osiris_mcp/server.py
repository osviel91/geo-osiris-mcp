"""MCP server entrypoint for Geo Hub read and controlled staging tools."""

import logging
import sys

from fastmcp import FastMCP
from fastmcp.server.auth import TokenVerifier

from geo_osiris_mcp import __version__
from geo_osiris_mcp.auth import ApiTokenVerifier, HashedTokenVerifier
from geo_osiris_mcp.client import GeoHubClient
from geo_osiris_mcp.config import Config, ConfigError, load_config
from geo_osiris_mcp.errors import GeoHubError
from geo_osiris_mcp.tools import features, imports, layers, orchestration, sources

logger = logging.getLogger("geo_osiris_mcp.server")

INSTRUCTIONS = (
    "Read and prepare OSIRIS Geo Hub data. Geo Hub owns all validation, "
    "duplicate detection, provenance, and publication rules; this server only "
    "translates requests. In staging mode this server can also stage imports and "
    "request human publication approval; it can never approve, publish, archive, "
    "delete, or sync."
)


def create_server(config: Config, *, client: GeoHubClient | None = None) -> FastMCP:
    client = client or GeoHubClient(config)
    auth = _build_auth(config, client) if config.is_http else None
    mcp = FastMCP(
        "geo-osiris-mcp",
        instructions=INSTRUCTIONS,
        version=__version__,
        auth=auth,
    )

    _register_health(mcp, client, config)
    layers.register(mcp, client, config)
    features.register(mcp, client, config)
    imports.register(mcp, client, config)
    sources.register(mcp, client, config)
    orchestration.register(mcp, client, config)

    if config.is_staging:
        # Registration gate: staging tools are registered only in staging mode
        # and each also carries the require_staging invocation guard.
        layers.register_staging(mcp, client, config)
        features.register_staging(mcp, client, config)
        imports.register_staging(mcp, client, config)

    return mcp


def _build_auth(config: Config, client: GeoHubClient) -> TokenVerifier:
    if config.auth_backend == "api":
        return ApiTokenVerifier(
            client,
            required_scope=config.required_scope,
            mode=config.mode,
        )
    return HashedTokenVerifier(
        config.client_tokens,
        required_scope=config.required_scope,
    )


def _register_health(mcp: FastMCP, client: GeoHubClient, config: Config) -> None:
    @mcp.tool
    def health() -> dict:
        """Report MCP liveness, Geo Hub reachability and readiness, and mode."""
        try:
            client.get("/health")
            geo_hub = "reachable"
        except GeoHubError:
            geo_hub = "unreachable"

        geo_hub_ready = False
        if geo_hub == "reachable":
            try:
                client.get("/ready")
                geo_hub_ready = True
            except GeoHubError:
                geo_hub_ready = False

        return {
            "status": "ok",
            "geo_hub": geo_hub,
            "geo_hub_ready": geo_hub_ready,
            "mode": config.mode,
        }


def main() -> None:
    logging.basicConfig(
        level="INFO",
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        config = load_config()
    except ConfigError as error:
        logger.error("Configuration error: %s", error)
        sys.exit(2)

    logger.info(
        "Starting geo-osiris-mcp mode=%s transport=%s", config.mode, config.transport
    )
    mcp = create_server(config)
    if config.is_http:
        mcp.run(
            transport="http",
            host=config.host,
            port=config.port,
            path=config.path,
            host_origin_protection=True,
            allowed_hosts=list(config.allowed_hosts),
            allowed_origins=[],
        )
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
