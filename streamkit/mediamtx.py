"""Standard-library client for the MediaMTX HTTP API v3.

Queries ``/v3/paths/list``, ``/v3/srtconns/list``, and ``/v3/rtmpconns/list``
with explicit timeouts, base-path preservation, pagination support, and
optional Basic authentication from ``MEDIAMTX_API_USER`` /
``MEDIAMTX_API_PASSWORD`` without ever exposing credentials in URLs or errors.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .metrics import (
    MediaMTXPathStatus,
    MediaMTXRTMPConn,
    MediaMTXSRTConn,
    parse_mediamtx_paths,
    parse_mediamtx_rtmp_conns,
    parse_mediamtx_srt_conns,
)

DEFAULT_MEDIAMTX_URL = "http://127.0.0.1:9997"
DEFAULT_TIMEOUT_S = 5.0
MAX_PAGES = 100


class MediaMTXError(ValueError):
    """Raised when querying or parsing the MediaMTX v3 API fails."""


def _validate_base_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise MediaMTXError("MediaMTX URL must not be empty")
    raw = url.strip()
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise MediaMTXError(f"invalid MediaMTX URL: {raw!r} (expected http:// or https:// with a host)")
    if parsed.username is not None or parsed.password is not None:
        raise MediaMTXError("do not embed credentials in MediaMTX URL; use MEDIAMTX_API_USER and MEDIAMTX_API_PASSWORD")
    if parsed.query or parsed.fragment:
        raise MediaMTXError("MediaMTX base URL must not include a query string or fragment")
    return raw.rstrip("/")


def _validate_timeout(timeout: float) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise MediaMTXError("timeout must be a number")
    value = float(timeout)
    if value <= 0 or value != value or value == float("inf"):
        raise MediaMTXError("timeout must be a positive finite number")
    return value


def _validate_nonneg_int(value: Optional[int], name: str, *, minimum: int = 0) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise MediaMTXError(f"{name} must be an integer >= {minimum}")
    return value


def _join_endpoint(base_url: str, endpoint: str, params: Mapping[str, int]) -> str:
    parsed = urllib.parse.urlsplit(base_url)
    base_path = parsed.path.rstrip("/")
    rel = endpoint if endpoint.startswith("/") else f"/{endpoint}"
    full_path = f"{base_path}{rel}"
    query = urllib.parse.urlencode(params)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, full_path, query, ""))


class MediaMTXClient:
    """Small standard-library client for the MediaMTX v3 HTTP API."""

    def __init__(
        self,
        base_url: str = DEFAULT_MEDIAMTX_URL,
        *,
        timeout: float = DEFAULT_TIMEOUT_S,
        username: Optional[str] = None,
        password: Optional[str] = None,
    ) -> None:
        self.base_url = _validate_base_url(base_url)
        self.timeout = _validate_timeout(timeout)
        env_user = os.environ.get("MEDIAMTX_API_USER")
        env_pass = os.environ.get("MEDIAMTX_API_PASSWORD")
        self._username = username if username is not None else (env_user or None)
        self._password = password if password is not None else (env_pass if env_pass is not None else None)
        if self._username is not None and self._password is None:
            self._password = ""

    def __repr__(self) -> str:
        return f"MediaMTXClient(base_url={self.base_url!r}, timeout={self.timeout!r})"

    def _auth_headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._username is not None:
            raw = f"{self._username}:{self._password or ''}".encode("utf-8")
            token = base64.b64encode(raw).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        return headers

    def _get_json(self, endpoint: str, *, page: Optional[int] = None, items_per_page: Optional[int] = None) -> Dict[str, Any]:
        params: Dict[str, int] = {}
        if page is not None:
            params["page"] = page
        if items_per_page is not None:
            params["itemsPerPage"] = items_per_page
        url = _join_endpoint(self.base_url, endpoint, params)
        request = urllib.request.Request(url, headers=self._auth_headers())
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise MediaMTXError(f"MediaMTX API returned HTTP {exc.code} for {endpoint}") from None
        except (TimeoutError, socket.timeout) as exc:
            raise MediaMTXError(f"MediaMTX API request timed out after {self.timeout:.1f}s for {endpoint}") from exc
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise MediaMTXError(f"MediaMTX API request timed out after {self.timeout:.1f}s for {endpoint}") from exc
            raise MediaMTXError(f"cannot reach MediaMTX API at {self.base_url}: {reason}") from exc
        except (OSError, UnicodeDecodeError) as exc:
            raise MediaMTXError(f"cannot read MediaMTX API response from {self.base_url}: {exc}") from exc

        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise MediaMTXError(f"MediaMTX API returned invalid JSON for {endpoint}: {exc}") from exc
        if not isinstance(payload, dict):
            raise MediaMTXError(f"MediaMTX API response for {endpoint} must be a JSON object")
        return payload

    def _fetch_paginated(
        self,
        endpoint: str,
        *,
        page: Optional[int] = None,
        items_per_page: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        page_num = _validate_nonneg_int(page, "page", minimum=0)
        per_page = _validate_nonneg_int(items_per_page, "items_per_page", minimum=1)

        if page_num is not None:
            payload = self._get_json(endpoint, page=page_num, items_per_page=per_page)
            return [payload]

        pages: List[Dict[str, Any]] = []
        current = 0
        while current < MAX_PAGES:
            req_page = current if (current > 0 or per_page is not None) else None
            payload = self._get_json(endpoint, page=req_page, items_per_page=per_page)
            pages.append(payload)
            raw_page_count = payload.get("pageCount", 1)
            if isinstance(raw_page_count, bool) or not isinstance(raw_page_count, int) or raw_page_count < 1:
                raise MediaMTXError(f"MediaMTX API returned invalid pageCount for {endpoint}: {raw_page_count!r}")
            if current + 1 >= raw_page_count:
                break
            current += 1
        return pages

    def list_paths(
        self, *, page: Optional[int] = None, items_per_page: Optional[int] = None
    ) -> List[MediaMTXPathStatus]:
        """List active paths from ``/v3/paths/list``."""
        items: List[MediaMTXPathStatus] = []
        seen: set[str] = set()
        for payload in self._fetch_paginated("/v3/paths/list", page=page, items_per_page=items_per_page):
            parsed = parse_mediamtx_paths(payload)
            for name, status in parsed.items():
                if name not in seen:
                    seen.add(name)
                    items.append(status)
        return items

    def list_srt_conns(
        self, *, page: Optional[int] = None, items_per_page: Optional[int] = None
    ) -> List[MediaMTXSRTConn]:
        """List SRT connections from ``/v3/srtconns/list``."""
        items: List[MediaMTXSRTConn] = []
        seen: set[str] = set()
        for payload in self._fetch_paginated("/v3/srtconns/list", page=page, items_per_page=items_per_page):
            for conn in parse_mediamtx_srt_conns(payload):
                if conn.id not in seen:
                    seen.add(conn.id)
                    items.append(conn)
        return items

    def list_rtmp_conns(
        self, *, page: Optional[int] = None, items_per_page: Optional[int] = None
    ) -> List[MediaMTXRTMPConn]:
        """List RTMP connections from ``/v3/rtmpconns/list``."""
        items: List[MediaMTXRTMPConn] = []
        seen: set[str] = set()
        for payload in self._fetch_paginated("/v3/rtmpconns/list", page=page, items_per_page=items_per_page):
            for conn in parse_mediamtx_rtmp_conns(payload):
                if conn.id not in seen:
                    seen.add(conn.id)
                    items.append(conn)
        return items


def format_mediamtx_summary(kind: str, items: List[Any]) -> str:
    """Format parsed MediaMTX paths or connections for terminal output."""
    if not items:
        return f"No MediaMTX {kind} reported."
    lines: List[str] = []
    if kind == "paths":
        for p in items:
            state = "ready" if p.ready else "not-ready"
            src = p.source_type or "-"
            lines.append(
                f"{p.name}\t{state}\tsource={src}\treaders={p.reader_count}\tin={p.bytes_received}B\tout={p.bytes_sent}B"
            )
    elif kind == "srt":
        for c in items:
            addr = c.remote_addr or "-"
            loss = f"{c.packet_loss_percent:.2f}%" if c.packet_loss_percent is not None else "-"
            lines.append(
                f"{c.id}\tpath={c.path}\tstate={c.state}\tremote={addr}\tloss={loss}\tin={c.bytes_received}B\tout={c.bytes_sent}B"
            )
    elif kind == "rtmp":
        for c in items:
            addr = c.remote_addr or "-"
            lines.append(
                f"{c.id}\tpath={c.path}\tstate={c.state}\tremote={addr}\tin={c.bytes_received}B\tout={c.bytes_sent}B"
            )
    return "\n".join(lines)
