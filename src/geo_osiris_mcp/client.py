"""Bounded, non-retrying HTTP client for the Geo Hub admin API.

The bearer token lives only here. Redirects are not followed, timeouts are
bounded, and every failure is mapped to an agent-safe GeoHubError.
"""

import json
import logging
import time
from typing import Any

import httpx

from geo_osiris_mcp.config import Config
from geo_osiris_mcp.errors import GeoHubError, code_for_status
from geo_osiris_mcp.security import redact

logger = logging.getLogger("geo_osiris_mcp.client")

CONNECT_TIMEOUT = 5.0
REQUEST_TIMEOUT = 15.0


class GeoHubClient:
    def __init__(
        self,
        config: Config,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._token = config.backend_token
        self._client = httpx.Client(
            base_url=config.geo_api_url,
            timeout=httpx.Timeout(
                connect=CONNECT_TIMEOUT,
                read=REQUEST_TIMEOUT,
                write=REQUEST_TIMEOUT,
                pool=CONNECT_TIMEOUT,
            ),
            follow_redirects=False,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/json",
            },
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def get(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        return self._request("GET", path, params=params)

    def post(self, path: str, *, json_body: Any | None = None) -> Any:
        return self._request("POST", path, json_body=json_body)

    def patch(self, path: str, *, json_body: Any | None = None) -> Any:
        return self._request("PATCH", path, json_body=json_body)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any | None = None,
    ) -> Any:
        start = time.monotonic()
        status: int | str = "-"
        try:
            response = self._client.request(method, path, params=params, json=json_body)
            status = response.status_code
        except httpx.TimeoutException as error:
            self._log(method, path, status, start)
            raise GeoHubError(
                "upstream_timeout", detail=redact(str(error), self._token)
            ) from None
        except httpx.HTTPError as error:
            self._log(method, path, status, start)
            raise GeoHubError(
                "unreachable", detail=redact(str(error), self._token)
            ) from None
        self._log(method, path, status, start)

        if 300 <= response.status_code < 400:
            raise GeoHubError(
                "upstream_error",
                detail="Geo Hub returned an unexpected redirect",
                status=response.status_code,
            )
        if response.status_code >= 400:
            raise self._map_error(response)

        try:
            return response.json()
        except ValueError as error:
            raise GeoHubError(
                "upstream_error",
                detail=redact(f"invalid JSON response: {error}", self._token),
                status=response.status_code,
            ) from None

    def _map_error(self, response: httpx.Response) -> GeoHubError:
        code = code_for_status(response.status_code)
        return GeoHubError(
            code,
            status=response.status_code,
            detail=redact(_extract_detail(response), self._token),
        )

    def _log(self, method: str, path: str, status: int | str, start: float) -> None:
        duration_ms = (time.monotonic() - start) * 1000
        logger.info(
            "geo_hub method=%s path=%s status=%s duration_ms=%.0f",
            method,
            path,
            status,
            duration_ms,
        )


def _extract_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:2_000]
    if isinstance(body, dict) and "detail" in body:
        detail = body["detail"]
        if isinstance(detail, str):
            return detail
        return json.dumps(detail)
    return response.text[:2_000]
