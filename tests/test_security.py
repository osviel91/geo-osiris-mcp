import pytest

from geo_osiris_mcp.errors import GeoHubError
from geo_osiris_mcp.security import (
    redact,
    require_staging,
    validate_limit,
    validate_slug,
    validate_uuid,
)


def test_redact_removes_secret():
    assert redact("token=supersecret", "supersecret") == "token=***"


def test_redact_removes_authorization_header():
    assert "Bearer abc" not in redact("Authorization: Bearer abc")


def test_redact_handles_empty():
    assert redact("", "x") == ""


def test_validate_limit_caps_at_max():
    assert validate_limit(10_000) == 500


def test_validate_limit_rejects_non_int():
    with pytest.raises(GeoHubError) as exc:
        validate_limit(True)
    assert exc.value.code == "invalid_input"


def test_validate_limit_rejects_zero():
    with pytest.raises(GeoHubError):
        validate_limit(0)


def test_validate_uuid_accepts_and_normalizes():
    value = "12345678-1234-5678-1234-567812345678"
    assert validate_uuid(value.upper(), "layer_id") == value


def test_validate_uuid_rejects_garbage():
    with pytest.raises(GeoHubError) as exc:
        validate_uuid("not-a-uuid", "layer_id")
    assert exc.value.code == "invalid_input"


def test_validate_slug_accepts():
    assert validate_slug("geo-mcp-smoke") == "geo-mcp-smoke"


@pytest.mark.parametrize("bad", ["Uppercase", "-leading", "has space", "a" * 101, ""])
def test_validate_slug_rejects(bad):
    with pytest.raises(GeoHubError):
        validate_slug(bad)


def test_require_staging_blocks_in_read_mode():
    @require_staging("read")
    def tool():
        return "ran"

    with pytest.raises(GeoHubError) as exc:
        tool()
    assert exc.value.code == "forbidden"


def test_require_staging_allows_in_staging_mode():
    @require_staging("staging")
    def tool():
        return "ran"

    assert tool() == "ran"
