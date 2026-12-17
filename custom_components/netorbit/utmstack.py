"""Read-only UTMStack alert search contracts for 11.4.8 and 12.

Version 11 contract: v11.4.8 ElasticsearchResource.search, SearchUtil.applyPaginationAndSort,
UtilPagination.getFirstForElasticsearch and plugins/alerts/main.go.
Version 12 contract: https://docs.utmstack.com/api-documentation/api-documentation/alerts-api
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
import re
import ssl
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .collector_http import bounded_json
from .collector_tls import certificate_path, request_ssl
from .logic import normalize_mac
from .topology import CollectionStatus, ObservationSnapshot

SEARCH_PATH = "/api/v1/log-analyzer/search"
SEARCH_PATH_V11 = "/api/elasticsearch/search"
VERSIONS = ("12", "11.4.8")
MIN_POLL_SECONDS = 60
DEFAULT_POLL_SECONDS = 300
MAX_POLL_SECONDS = 3600
MAX_ALERTS = 100
MAX_PAGES = 2
WINDOW_HOURS = 24


@dataclass(frozen=True)
class UtmstackConnection:
    url: str
    api_key: str = field(repr=False)
    interval: int = DEFAULT_POLL_SECONDS
    ca_file: str | None = field(default=None, repr=False)
    ssl_context: ssl.SSLContext | None = field(default=None, repr=False, compare=False)
    version: str = "12"


class UtmstackReadError(ValueError):
    """A failure class that is safe to show. It never carries server text."""


def utmstack_connection(url: Any, api_key: Any, interval: Any, ca_file: Any = None, version: Any = "12") -> UtmstackConnection:
    if not isinstance(url, str) or not isinstance(api_key, str):
        raise ValueError("invalid_utmstack_url")
    base = url.strip().rstrip("/")
    try:
        parsed = urlsplit(base)
        port = parsed.port
    except ValueError:
        raise ValueError("invalid_utmstack_url") from None
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.path or parsed.query
        or parsed.fragment or port == 0 or "\\" in base or not base.isprintable() or any(char.isspace() for char in base)
    ):
        raise ValueError("invalid_utmstack_url")
    if not api_key or len(api_key) > 512 or not api_key.isascii() or not api_key.isprintable() or any(c.isspace() for c in api_key):
        raise ValueError("invalid_utmstack_key")
    if type(interval) is not int or not MIN_POLL_SECONDS <= interval <= MAX_POLL_SECONDS:
        raise ValueError("invalid_utmstack_interval")
    return UtmstackConnection(base, api_key, interval, certificate_path(ca_file), version=version)


async def utmstack_search(session: aiohttp.ClientSession, config: UtmstackConnection, body: dict) -> Any:
    """Read a bounded page using the selected API contract."""
    if config.version not in VERSIONS:
        raise UtmstackReadError("unsupported_utmstack_version")
    legacy = config.version == "11.4.8"
    params = {"page": body["page"] + 1, "size": MAX_ALERTS, "top": MAX_PAGES * MAX_ALERTS + 1,
              "indexPattern": "v11-alert-*", "sort": "@timestamp,desc"} if legacy else None
    query = [{"field": "parentId", "operator": "DOES_NOT_EXIST"},
             {"field": "@timestamp", "operator": "IS_BETWEEN", "value": [body["from"], body["to"]]}] if legacy else body
    async with session.post(
        config.url + (SEARCH_PATH_V11 if legacy else SEARCH_PATH),
        headers={"Utm-Api-Key": config.api_key, "Accept": "application/json"}, json=query,
        **({"params": params} if legacy else {}),
        allow_redirects=False, ssl=request_ssl(config.ca_file, config.ssl_context), timeout=aiohttp.ClientTimeout(total=10),
    ) as response:
        if response.status == 401:
            raise UtmstackReadError("api_key_rejected")
        if response.status == 403:
            raise UtmstackReadError("alert_search_access_denied" if legacy else "missing_loganalyzer_read")
        if response.status in (404, 405):
            raise UtmstackReadError("alert_search_not_available")
        if response.status == 400:
            raise UtmstackReadError("alert_search_rejected")
        if response.status != 200:
            raise UtmstackReadError("server_error")
        reply = await bounded_json(response)
        if not legacy:
            return reply
        if not isinstance(reply, list):
            raise UtmstackReadError("alert_schema_incompatible")
        total = response.headers.get("X-Total-Count", "")
        return {"data": reply, "total": int(total) if total.isascii() and total.isdecimal() and len(total) < 12 else None}


def alert_query(now: datetime) -> dict[str, Any]:
    """Top-level alerts of the last day. Times are absolute because UTMStack ignores relative ones here."""
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    return {
        "dataset": "alerts", "page": 0, "size": MAX_ALERTS, "sortBy": "@timestamp", "order": "desc",
        "from": (now - timedelta(hours=WINDOW_HOURS)).astimezone(UTC).strftime(stamp), "to": now.astimezone(UTC).strftime(stamp),
        "filters": [{"field": "parentId", "operator": "IS", "value": ""}],
    }


def _text(value: Any, limit: int = 160) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    return value[:limit] if value and value.isprintable() else None


def _stamp(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 48:
        return None
    # Go writes nanoseconds, which Python's parser does not accept.
    value = re.sub(r"(\.\d{6})\d+", r"\1", value.strip())
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).astimezone(UTC).isoformat()


def _side(value: Any) -> dict[str, Any]:
    raw = value if isinstance(value, dict) else {}
    try:
        address = str(ip_address(raw.get("ip")))
    except ValueError:
        address = None
    port = raw.get("port")
    return {
        "ip": address, "host": _text(raw.get("host"), 128), "mac": normalize_mac(raw.get("mac")),
        "port": port if type(port) is int and 0 < port < 65536 else None,
    }


def parse_alert(raw: Any, version: str = "12") -> dict[str, Any] | None:
    """Keep only the fields the Security view shows. Raw events, users and payloads are dropped."""
    if not isinstance(raw, dict):
        return None
    ident, name = _text(raw.get("id"), 80), _text(raw.get("name"))
    when = _stamp(raw.get("@timestamp"))
    if not ident or not name or not when or raw.get("parentId"):
        return None
    event = raw.get("lastEvent") if isinstance(raw.get("lastEvent"), dict) else {}
    echoes = raw.get("echoes")
    echoes = int(echoes) if isinstance(echoes, str) and echoes.isdigit() and len(echoes) < 12 else echoes
    tags = [tag for value in (raw.get("tags") or [])[:16] if (tag := _text(value, 48))] if isinstance(raw.get("tags"), list) else []
    legacy = version == "11.4.8"
    severity, status = raw.get("severity"), raw.get("status")
    if legacy:
        if type(severity) is not int or type(status) is not int:
            return None
        severity = {1: "low", 2: "medium", 3: "high"}.get(severity)
        status = {1: "Automatic review", 2: "Open", 3: "In review", 4: "Ignored", 5: "Completed", 6: "False positive"}.get(status)
    elif type(severity) is int or type(status) is int:
        return None
    return {
        "id": ident, "name": name, "category": _text(raw.get("category"), 80), "technique": _text(raw.get("technique"), 120),
        "reason": _text(raw.get("description"), 320),
        "severity": severity if severity in ("low", "medium", "high") else None,
        "status": _text(status, 32), "tags": tags, "version": version,
        "started_at": when, "updated_at": _stamp(raw.get("lastUpdate")),
        "data_type": _text(raw.get("dataType"), 64), "data_source": _text(raw.get("dataSource"), 128),
        "adversary": _side(raw.get("source") or raw.get("adversary") if legacy else raw.get("adversary")),
        "target": _side(raw.get("destination") or raw.get("target") if legacy else raw.get("target")),
        "protocol": _text(raw.get("protocol"), 32) or _text(event.get("protocol"), 32),
        "action": _text(event.get("actionResult"), 48) or _text(event.get("action"), 48),
        "repeats": echoes if type(echoes) is int and 0 < echoes < 10**9 else 0,
    }


async def collect_utmstack(
    search: Callable[[dict], Awaitable[Any]], previous: ObservationSnapshot[list[dict]], now: datetime, version: str = "12",
) -> ObservationSnapshot[list[dict]]:
    """Read at most two pages of the same absolute window with last-good fallback."""
    stamp = now.isoformat()

    def failed(reason: str) -> ObservationSnapshot[list[dict]]:
        last = previous.status.last_success_at if previous.status else None
        return ObservationSnapshot(previous.data, CollectionStatus("failed", stamp, last, (reason,)))

    if version not in VERSIONS:
        return failed("unsupported_utmstack_version")

    async def read(page):
        try:
            reply = await search({**alert_query(now), "page": page})
        except UtmstackReadError as error:
            return None, None, str(error)
        except (aiohttp.ClientConnectorCertificateError, aiohttp.ClientSSLError):
            return None, None, "tls_verification_failed"
        except TimeoutError:
            return None, None, "request_timeout"
        except (aiohttp.ClientError, OSError):
            return None, None, "connection_failed"
        except (ValueError, RecursionError):
            return None, None, "invalid_response"
        data = reply.get("data") if isinstance(reply, dict) else None
        total = reply.get("total") if isinstance(reply, dict) else None
        if data is None and total == 0:
            data = []
        return (data, total, None) if isinstance(data, list) else (None, None, "invalid_response")

    alerts, reasons = {}, []
    for page in range(MAX_PAGES):
        data, total, error = await read(page)
        if error:
            if not page:
                return failed(error)
            reasons.append(error)
            # A partial second read does not erase recent older alerts already known.
            since = (now - timedelta(hours=WINDOW_HOURS)).isoformat()
            retained = [row for row in previous.data or () if row.get("started_at") and row["started_at"] >= since]
            for row in retained:
                if len(alerts) >= MAX_PAGES * MAX_ALERTS:
                    break
                alerts.setdefault(row["id"], {**row, "freshness": "stale"})
            break
        records = [alert for raw in data[:MAX_ALERTS] if (alert := parse_alert(raw, version))]
        if data and not records and not page:
            return failed("alert_schema_incompatible")
        for row in records:
            alerts.setdefault(row["id"], row)
        if len(records) < min(len(data), MAX_ALERTS):
            reasons.append("some_alerts_unreadable")
        more = type(total) is int and total > page * MAX_ALERTS + len(data)
        if len(data) > MAX_ALERTS or more and (page + 1 == MAX_PAGES or len(data) < MAX_ALERTS) or (
            page + 1 == MAX_PAGES and total is None and len(data) == MAX_ALERTS
        ):
            reasons.append("alert_limit")
        if len(data) != MAX_ALERTS or type(total) is int and not more:
            break
    return ObservationSnapshot(
        list(alerts.values()), CollectionStatus("partial" if reasons else "success", stamp, stamp, tuple(dict.fromkeys(reasons))),
    )
