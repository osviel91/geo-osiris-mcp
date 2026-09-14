"""Structured errors surfaced to the agent.

Geo Hub meaning is preserved: the upstream status and bounded detail are kept,
never replaced with a generic message.
"""

MAX_DETAIL_CHARS = 4_000

# code -> (human message)
MESSAGES = {
    "auth_failed": "Geo Hub authentication or authorization failed",
    "not_found": "Geo Hub entity not found",
    "conflict": "Geo Hub rejected the operation in its current state",
    "validation_failed": "Geo Hub validation failed",
    "upstream_error": "Geo Hub returned an error",
    "unreachable": "Geo Hub is unreachable",
    "upstream_timeout": "Geo Hub request timed out",
    "invalid_cursor": "Invalid pagination cursor",
    "invalid_input": "Invalid tool input",
    "forbidden": "Tool is not available in the current permission mode",
    "publication_blocked": (
        "Publication and archive operations are not available in Phase 6A"
    ),
}

STATUS_CODES = {
    401: "auth_failed",
    403: "auth_failed",
    404: "not_found",
    409: "conflict",
    422: "validation_failed",
}


def code_for_status(status: int) -> str:
    if status in STATUS_CODES:
        return STATUS_CODES[status]
    if status >= 500:
        return "upstream_error"
    return "upstream_error"


class GeoHubError(Exception):
    """An error crossing the MCP boundary, always agent-safe."""

    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        status: int | None = None,
        detail: str | None = None,
    ) -> None:
        super().__init__(message or MESSAGES.get(code, code))
        self.code = code
        self.status = status
        self.detail = _bound(detail)

    def to_payload(self) -> dict:
        payload: dict = {"code": self.code, "message": str(self)}
        if self.status is not None:
            payload["status"] = self.status
        if self.detail:
            payload["detail"] = self.detail
        return payload


def _bound(detail: str | None) -> str | None:
    if not detail:
        return None
    detail = detail.strip()
    if len(detail) > MAX_DETAIL_CHARS:
        return detail[:MAX_DETAIL_CHARS] + "…[truncated]"
    return detail
