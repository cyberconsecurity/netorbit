"""Read-only UTMStack alert search contracts for legacy v11 and v12.

Version 11 contract: v11.4.8 and v11.4.11 ElasticsearchResource.search, SearchUtil.applyPaginationAndSort,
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
LEGACY_VERSIONS = ("11.4.8", "11.4.11")
VERSIONS = ("12", *LEGACY_VERSIONS)
MIN_POLL_SECONDS = 60
DEFAULT_POLL_SECONDS = 300
MAX_POLL_SECONDS = 3600
MAX_ALERTS = 100
MAX_PAGES = 5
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


@dataclass(frozen=True)
class AlertCoverage(CollectionStatus):
    """Count only unique parsed alerts from the current bounded search."""

    adapter: str = ""
    window_start: str = ""
    window_end: str = ""
    pages: int = 0
    rows_read: int = 0
    unique_alerts: int = 0
    reported_total: int | None = None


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
    if version not in VERSIONS:
        raise ValueError("unsupported_utmstack_version")
    return UtmstackConnection(base, api_key, interval, certificate_path(ca_file), version=version)


async def utmstack_search(session: aiohttp.ClientSession, config: UtmstackConnection, body: dict) -> Any:
    """Read a bounded page using the selected API contract."""
    if config.version not in VERSIONS:
        raise UtmstackReadError("unsupported_utmstack_version")
    legacy = config.version in LEGACY_VERSIONS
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
    # Drop reflected credential-bearing text, including community values in alert descriptions.
    if re.search(r"\b(?:authorization|(?:utm[- ]?)?api[-_ ]?key|community(?:[-_ ]?string)?|password|passwd|"
                 r"access[-_ ]?token|refresh[-_ ]?token|secret|credential|cookie|private[-_ ]?key|token)\b[\"']?\s*[:=]"
                 r"|\bbearer\s+\S+|\bbasic\s+[A-Za-z0-9+/_.=-]{8,}|://[^/\s]+:[^/\s]+@"
                 r"|-----BEGIN [A-Z ]*PRIVATE KEY-----", value, re.I):
        return None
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
    if isinstance(port, str) and port.isascii() and port.isdecimal() and len(port) <= 5:
        port = int(port)
    return {
        "ip": address, "host": _text(raw.get("host"), 128), "mac": normalize_mac(raw.get("mac")),
        "port": port if type(port) is int and 0 < port < 65536 else None,
    }


def _event_identifier(value: Any) -> str | None:
    if type(value) is int and 0 <= value < 2**64:
        return str(value)
    return _text(value, 96)


def parse_alert(raw: Any, version: str = "12") -> dict[str, Any] | None:
    """Keep only the fields the Security view shows. Raw events, users and payloads are dropped."""
    if not isinstance(raw, dict):
        return None
    ident, name = _text(raw.get("id"), 80), _text(raw.get("name"))
    when = _stamp(raw.get("@timestamp"))
    if not ident or not name or not when or raw.get("parentId"):
        return None
    legacy = version in LEGACY_VERSIONS
    event = raw.get("lastEvent") if isinstance(raw.get("lastEvent"), dict) else {}
    if not event and legacy and isinstance(raw.get("events"), list):
        dated = [(stamp, row) for row in raw["events"][:100] if isinstance(row, dict)
                 and (stamp := _stamp(row.get("@timestamp")))]
        event = max(dated, key=lambda item: item[0], default=(None, {}))[1]
    details = event.get("event") if isinstance(event.get("event"), dict) else event.get("log")
    details = details if isinstance(details, dict) else {}
    alert_details = details["alert"] if isinstance(details.get("alert"), dict) else {}
    origin = _side(event.get("origin"))
    destination = _side(event.get("target"))
    source_side = _side((raw.get("source") if legacy else None) or raw.get("adversary"))
    target_side = _side((raw.get("destination") if legacy else None) or raw.get("target"))
    flow_reported = bool((origin["ip"] or origin["mac"]) and (destination["ip"] or destination["mac"]))
    if flow_reported:
        source_side, target_side = origin, destination
    category = _text(event.get("category") or details.get("category"), 64)
    event_type = _text(event.get("type") or details.get("type") or details.get("eventType"), 64)
    local_execution = not flow_reported and (category or "").casefold() in {"process", "execution"} and (
        (event_type or "").casefold() in {"start", "creation", "process_start", "execution", "exec"} or bool(event.get("process"))
    )
    if local_execution:
        source_side = origin if any(origin.values()) else source_side
        target_side = _side(None)
    action = _text(event.get("action"), 48)
    result = _text(event.get("actionResult"), 48)
    authentication = _text(event.get("authenticationResult") or details.get("authenticationResult"), 48)
    if not authentication and ((category or "").casefold() in {"authentication", "auth"}
                               or (action or "").casefold() in {"login", "logon", "authenticate"}):
        authentication = result
    signature = event.get("signature") or details.get("signature") or alert_details.get("signature")
    if isinstance(signature, dict):
        signature = signature.get("name") or signature.get("title")
    disposition = _text(event.get("trafficDisposition") or details.get("trafficDisposition"), 32)
    if not disposition or disposition.casefold() not in {"allow", "allowed", "accept", "accepted", "deny", "denied", "drop", "dropped", "block", "blocked", "reject", "rejected"}:
        disposition = None
    echoes = raw.get("echoes")
    echoes = int(echoes) if isinstance(echoes, str) and echoes.isdigit() and len(echoes) < 12 else echoes
    tags = [tag for value in (raw.get("tags") or [])[:16] if (tag := _text(value, 48))] if isinstance(raw.get("tags"), list) else []
    severity, status = raw.get("severity"), raw.get("status")
    original_severity = severity if type(severity) is int else _text(severity, 48)
    if legacy:
        if any(value is not None and type(value) is not int for value in (severity, status)):
            return None
        severity = {1: "low", 2: "medium", 3: "high"}.get(severity)
        status = {1: "Automatic review", 2: "Open", 3: "In review", 4: "Ignored", 5: "Completed", 6: "False positive"}.get(status)
    elif type(severity) is int or type(status) is int:
        return None
    return {
        "id": ident, "name": name, "category": _text(raw.get("category"), 80), "technique": _text(raw.get("technique"), 120),
        "reason": _text(raw.get("description"), 8192),
        "severity": severity if severity in ("low", "medium", "high") else None,
        "original_severity": original_severity,
        "status": _text(status, 32), "tags": tags, "version": version,
        "started_at": when, "updated_at": _stamp(raw.get("lastUpdate")),
        "data_type": _text(event.get("dataType") or raw.get("dataType"), 64),
        "data_source": _text(event.get("dataSource") or raw.get("dataSource"), 128),
        "adversary": source_side, "target": target_side,
        "flow_basis": "host_local" if local_execution else "last_event" if flow_reported else "alert_endpoints",
        "service": _text(event.get("service") or details.get("service"), 48),
        "authentication_result": authentication,
        "protocol": _text(event.get("protocol") or details.get("protocol") or details.get("proto"), 32) or _text(raw.get("protocol"), 32),
        "event_severity": _text(event.get("severity"), 48) or (event["severity"] if type(event.get("severity")) is int else None),
        "rule_title": name, "signature": _text(signature),
        "event_message": _text(event.get("message") or details.get("message") or details.get("msg"), 1024),
        "subject": _text(event.get("subject") or details.get("subject"), 256),
        "event_category": category, "event_type": event_type,
        "session_id": _event_identifier(event.get("sessionId") or details.get("sessionId") or details.get("session_id")),
        "flow_id": _event_identifier(event.get("flowId") or details.get("flowId") or details.get("flow_id")),
        "reported_direction": _text(event.get("direction") or details.get("direction"), 48),
        "sensor": _text(event.get("sensor") or details.get("sensor"), 128),
        # Only explicit translated endpoints paired with this event's complete observed flow.
        "nat_original": {side: _side(values.get("original")) for side, values in (
            ("source", event.get("origin")), ("destination", event.get("target")),
        ) if isinstance(values, dict) and isinstance(values.get("original"), dict)} if flow_reported else {},
        "action": action, "action_result": result,
        "traffic_disposition": disposition, "event_at": _stamp(event.get("@timestamp")) or _stamp(event.get("deviceTime")),
        "repeats": echoes if type(echoes) is int and 0 < echoes < 10**9 else 0,
    }


async def collect_utmstack(
    search: Callable[[dict], Awaitable[Any]], previous: ObservationSnapshot[list[dict]], now: datetime, version: str = "12",
    *, api_key: str | None = None,
) -> ObservationSnapshot[list[dict]]:
    """Read a bounded absolute window and account for gaps and duplicate rows."""
    stamp = now.isoformat()
    query = alert_query(now)
    pages = rows_read = 0
    reported_total = None

    def status(state, last, reasons, unique=0):
        adapter = f"Legacy v11 ({version} selected)" if version in LEGACY_VERSIONS else version
        return AlertCoverage(state, stamp, last, tuple(dict.fromkeys(reasons)), adapter, query["from"], query["to"],
                             pages, rows_read, unique, reported_total)

    def failed(reason: str) -> ObservationSnapshot[list[dict]]:
        last = previous.status.last_success_at if previous.status else None
        return ObservationSnapshot(previous.data, status("failed", last, (reason,)))

    if version not in VERSIONS:
        return failed("unsupported_utmstack_version")

    async def read(page):
        try:
            reply = await search({**query, "page": page})
        except UtmstackReadError as error:
            return None, None, str(error)
        except (aiohttp.ClientConnectorCertificateError, aiohttp.ClientSSLError):
            return None, None, "tls_verification_failed"
        except aiohttp.ClientConnectorDNSError:
            return None, None, "dns_resolution_failed"
        except TimeoutError:
            return None, None, "request_timeout"
        except (aiohttp.ClientConnectorError, OSError):
            return None, None, "tcp_connection_failed"
        except aiohttp.ClientError:
            return None, None, "http_response_failed"
        except (ValueError, RecursionError):
            return None, None, "invalid_response"
        data = reply.get("data") if isinstance(reply, dict) else None
        total = reply.get("total") if isinstance(reply, dict) else None
        if data is None and total == 0:
            data = []
        return (data, total if type(total) is int and total >= 0 else None, None) if isinstance(data, list) else (None, None, "invalid_response")

    alerts, reasons = {}, []
    retain = False

    def contains_key(value):
        if isinstance(value, dict):
            return any(contains_key(item) for item in value.values())
        if isinstance(value, list):
            return any(contains_key(item) for item in value)
        return isinstance(value, str) and (api_key == value or len(api_key) >= 8 and api_key in value)

    for page in range(MAX_PAGES):
        data, total, error = await read(page)
        if error:
            if not page:
                return failed(error)
            reasons.append(error)
            retain = True
            break
        pages += 1
        rows_read += min(len(data), MAX_ALERTS)
        if total is not None:
            if reported_total is not None and reported_total != total:
                reasons.append("pagination_total_changed")
            reported_total = total
        records = [alert for raw in data[:MAX_ALERTS] if (alert := parse_alert(raw, version))
                   and (not api_key or not contains_key(alert))]
        if data and not records and not page:
            return failed("alert_schema_incompatible")
        before = len(alerts)
        for row in records:
            alerts.setdefault(row["id"], row)
        if len(alerts) - before < len(records):
            reasons.append("pagination_duplicate_alerts")
            if len(alerts) == before:
                reasons.append("pagination_no_progress")
                retain = True
                break
        if len(records) < min(len(data), MAX_ALERTS):
            reasons.append("some_alerts_unreadable")
        more = type(total) is int and total > page * MAX_ALERTS + len(data)
        if len(data) > MAX_ALERTS:
            reasons.append("pagination_oversized_page")
        if len(data) < MAX_ALERTS:
            if more:
                reasons.extend(("alert_limit", "pagination_short_page"))
                retain = True
            break
        if total is not None and not more:
            break
        if page + 1 == MAX_PAGES:
            reasons.append("alert_limit")
    unique = len(alerts)
    if retain:
        since = (now - timedelta(hours=WINDOW_HOURS)).isoformat()
        for row in previous.data or ():
            if len(alerts) >= MAX_PAGES * MAX_ALERTS:
                break
            if row.get("started_at") and row["started_at"] >= since:
                alerts.setdefault(row["id"], {**row, "freshness": "stale"})
    return ObservationSnapshot(
        list(alerts.values()), status("partial" if reasons else "success", stamp, reasons, unique),
    )
