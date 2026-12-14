"""Shared HTTP plumbing: one pooled client, bounded retries, typed upstream errors."""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "Waycast/1.0 (weather-aware truck routing)"
RETRY_STATUS = {500, 502, 503, 504}


class UpstreamError(Exception):
    """An external API failed. `service` names which one, for the error message."""

    def __init__(self, service: str, message: str, status: int | None = None):
        super().__init__(f"{service}: {message}")
        self.service = service
        self.message = message
        self.status = status


_client: httpx.Client | None = None


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(
            timeout=httpx.Timeout(20.0, connect=6.0),
            headers={"User-Agent": USER_AGENT},
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            follow_redirects=True,
        )
    return _client


def request_json(
    service: str,
    method: str,
    url: str,
    *,
    retries: int = 2,
    backoff_s: float = 0.6,
    **kwargs: Any,
) -> Any:
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = client().request(method, url, **kwargs)
            if resp.status_code in RETRY_STATUS and attempt < retries:
                time.sleep(backoff_s * (2**attempt))
                continue
            if resp.status_code == 429:
                raise UpstreamError(service, "rate limit reached. Please try later or use the simulated storm demo", 429)
            if resp.status_code >= 400:
                detail = _detail(resp)
                raise UpstreamError(service, f"HTTP {resp.status_code}{': ' + detail if detail else ''}", resp.status_code)
            return resp.json()
        except UpstreamError:
            raise
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last = exc
            log.warning("%s request failed (attempt %d): %s", service, attempt + 1, exc)
            if attempt < retries:
                time.sleep(backoff_s * (2**attempt))
        except ValueError as exc:  # invalid JSON
            raise UpstreamError(service, "returned an invalid response") from exc
    raise UpstreamError(service, f"unreachable ({type(last).__name__})")


def _detail(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return ""
    if isinstance(body, dict):
        for key in ("reason", "message", "error"):
            v = body.get(key)
            if isinstance(v, str):
                return v[:200]
            if isinstance(v, dict) and isinstance(v.get("message"), str):
                return v["message"][:200]
    return ""
