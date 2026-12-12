import json

import pytest

from geo_osiris_mcp.config import ConfigError, load_config

HASH = "a" * 64


def _read_env(**extra):
    return {"GEO_API_URL": "http://geo", "GEO_READ_TOKEN": "r", **extra}


def _stage_env(**extra):
    return {
        "GEO_API_URL": "http://geo",
        "GEO_STAGE_TOKEN": "s",
        "GEO_HUB_MCP_MODE": "staging",
        **extra,
    }


def _http_env(**extra):
    return {
        **_read_env(),
        "GEO_MCP_TRANSPORT": "http",
        "GEO_MCP_HOST": "192.168.31.144",
        "GEO_MCP_PORT": "8765",
        "GEO_MCP_ALLOWED_HOSTS": "192.168.31.144:8765",
        "GEO_MCP_CLIENT_TOKENS": json.dumps(
            {"hermes-mac-read": {"sha256": HASH, "scopes": ["read"]}}
        ),
        **extra,
    }


def test_defaults_to_read_mode_and_read_token():
    config = load_config(_read_env())
    assert config.mode == "read"
    assert config.is_staging is False
    assert config.backend_token == "r"
    assert config.geo_api_url == "http://geo"


def test_read_mode_rejects_stage_token_only():
    with pytest.raises(ConfigError):
        load_config({"GEO_API_URL": "http://geo", "GEO_STAGE_TOKEN": "s"})


def test_staging_mode_uses_stage_token():
    config = load_config(_stage_env())
    assert config.mode == "staging"
    assert config.is_staging is True
    assert config.backend_token == "s"


def test_staging_mode_rejects_read_token_only():
    with pytest.raises(ConfigError):
        load_config(
            {
                "GEO_API_URL": "http://geo",
                "GEO_READ_TOKEN": "r",
                "GEO_HUB_MCP_MODE": "staging",
            }
        )


def test_mode_is_case_insensitive_and_trimmed():
    config = load_config({**_stage_env(), "GEO_HUB_MCP_MODE": " STAGING "})
    assert config.mode == "staging"


def test_unknown_mode_fails_closed():
    with pytest.raises(ConfigError):
        load_config(
            {
                "GEO_API_URL": "http://geo",
                "GEO_STAGE_TOKEN": "s",
                "GEO_HUB_MCP_MODE": "admin",
            }
        )


def test_empty_mode_fails_closed():
    with pytest.raises(ConfigError):
        load_config(
            {
                "GEO_API_URL": "http://geo",
                "GEO_STAGE_TOKEN": "s",
                "GEO_HUB_MCP_MODE": "",
            }
        )


def test_missing_url_fails():
    with pytest.raises(ConfigError):
        load_config({"GEO_READ_TOKEN": "r"})


def test_missing_backend_token_fails():
    with pytest.raises(ConfigError):
        load_config({"GEO_API_URL": "http://geo"})


def test_trailing_slash_removed():
    config = load_config(_read_env(GEO_API_URL="http://geo/"))
    assert config.geo_api_url == "http://geo"


def test_default_transport_is_stdio():
    config = load_config(_read_env())
    assert config.transport == "stdio"
    assert config.is_http is False


def test_unknown_transport_fails_closed():
    with pytest.raises(ConfigError):
        load_config(_read_env(GEO_MCP_TRANSPORT="tcp"))


def test_http_requires_host_port_and_hosts():
    with pytest.raises(ConfigError):
        load_config(_read_env(GEO_MCP_TRANSPORT="http"))
    with pytest.raises(ConfigError):
        load_config({**_http_env(), "GEO_MCP_HOST": ""})
    with pytest.raises(ConfigError):
        load_config({**_http_env(), "GEO_MCP_PORT": "not-a-port"})
    with pytest.raises(ConfigError):
        load_config({**_http_env(), "GEO_MCP_ALLOWED_HOSTS": ""})


def test_http_defaults_to_api_backend_without_legacy_tokens():
    env = {k: v for k, v in _http_env().items() if k != "GEO_MCP_CLIENT_TOKENS"}
    config = load_config(env)
    assert config.auth_backend == "api"
    assert config.client_tokens == ()


def test_legacy_tokens_infer_static_backend():
    config = load_config(_http_env())
    assert config.auth_backend == "static"


def test_explicit_static_backend():
    config = load_config({**_http_env(), "GEO_MCP_AUTH_BACKEND": " STATIC "})
    assert config.auth_backend == "static"
    assert len(config.client_tokens) == 1


def test_explicit_api_with_legacy_tokens_fails():
    with pytest.raises(ConfigError):
        load_config({**_http_env(), "GEO_MCP_AUTH_BACKEND": "api"})


def test_explicit_static_without_tokens_fails():
    env = {k: v for k, v in _http_env().items() if k != "GEO_MCP_CLIENT_TOKENS"}
    with pytest.raises(ConfigError):
        load_config({**env, "GEO_MCP_AUTH_BACKEND": "static"})


def test_unknown_auth_backend_fails():
    with pytest.raises(ConfigError):
        load_config({**_http_env(), "GEO_MCP_AUTH_BACKEND": "ldap"})


def test_api_backend_does_not_require_client_tokens_file():
    env = {k: v for k, v in _http_env().items() if k != "GEO_MCP_CLIENT_TOKENS"}
    env["GEO_MCP_AUTH_BACKEND"] = "api"
    config = load_config(env)
    assert config.auth_backend == "api"
    assert config.client_tokens == ()


def test_http_config_parses_credentials_and_scope():
    config = load_config(_http_env())
    assert config.is_http is True
    assert config.host == "192.168.31.144"
    assert config.port == 8765
    assert config.path == "/mcp"
    assert config.allowed_hosts == ("192.168.31.144:8765",)
    assert config.required_scope == "read"
    assert len(config.client_tokens) == 1
    credential = config.client_tokens[0]
    assert credential.client_id == "hermes-mac-read"
    assert credential.sha256 == HASH
    assert credential.scopes == frozenset({"read"})


def test_staging_service_requires_stage_scope_clients():
    config = load_config(
        {
            **_stage_env(),
            "GEO_MCP_TRANSPORT": "http",
            "GEO_MCP_HOST": "192.168.31.144",
            "GEO_MCP_PORT": "8766",
            "GEO_MCP_ALLOWED_HOSTS": "192.168.31.144:8766",
            "GEO_MCP_CLIENT_TOKENS": json.dumps(
                {"hermes-mac-stage": {"sha256": HASH, "scopes": ["stage"]}}
            ),
        }
    )
    assert config.required_scope == "stage"
    assert config.client_tokens[0].scopes == frozenset({"stage"})


def test_bad_client_token_hash_fails():
    with pytest.raises(ConfigError):
        load_config(
            {
                **_http_env(),
                "GEO_MCP_CLIENT_TOKENS": json.dumps(
                    {"c": {"sha256": "nope", "scopes": ["read"]}}
                ),
            }
        )


def test_bad_client_scopes_fail():
    with pytest.raises(ConfigError):
        load_config(
            {
                **_http_env(),
                "GEO_MCP_CLIENT_TOKENS": json.dumps(
                    {"c": {"sha256": HASH, "scopes": ["admin"]}}
                ),
            }
        )


def test_client_tokens_file_is_read(tmp_path):
    path = tmp_path / "tokens.json"
    path.write_text(
        json.dumps({"hermes-zima-read": {"sha256": HASH, "scopes": ["read"]}}),
        encoding="utf-8",
    )
    env = {k: v for k, v in _http_env().items() if k != "GEO_MCP_CLIENT_TOKENS"}
    env["GEO_MCP_CLIENT_TOKENS_FILE"] = str(path)
    config = load_config(env)
    assert config.client_tokens[0].client_id == "hermes-zima-read"


def test_both_token_sources_rejected():
    with pytest.raises(ConfigError):
        load_config({**_http_env(), "GEO_MCP_CLIENT_TOKENS_FILE": "/tmp/x.json"})
