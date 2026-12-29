"""Read-only Zabbix 8 monitoring inventory and evidence."""

from __future__ import annotations

import asyncio
import csv
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from ipaddress import ip_address
import math
import re
import ssl
from typing import Any
from urllib.parse import urlencode, urlsplit

import aiohttp

from .collector_http import bounded_json
from .collector_tls import certificate_path, request_ssl
from .logic import normalize_mac
from .physical import PhysicalEndpoints
from .topology import CollectionStatus, ObservationSnapshot, RelationshipEvidence

MIN_POLL_SECONDS = 30
DEFAULT_POLL_SECONDS = 60
MAX_POLL_SECONDS = 3600
MAX_HOSTS = 512
MAX_PROBLEMS = 256
MAX_ITEMS = 2048
_API_METHODS = frozenset({"host.get", "problem.get", "item.get", "trigger.get", "history.get", "event.get", "map.get"})
_METRIC_PREFIXES = ("net.if.", "icmpping", "system.uptime", "system.cpu.util", "system.cpu.load", "vm.memory.", "system.swap.size", "kernel.openfiles", "vfs.dev.", "vfs.fs.dependent.size", "vfs.fs.size", "vfs.fs.pused",
                    "fgate.cpu.util", "fgate.memory.util", "corelight.")
_PRIORITY_ITEM_PREFIXES = ("corelight.", "net.if.", "icmpping")
_USAGE = {
    "cpu": re.compile(r"^(?:system\.cpu\.util(?:\[(?:(?:all)?,(?:util|system,user)?(?:,avg1)?|snmp)?\])?|fgate\.cpu\.util(?:\[.*\])?)$"),
    "memory": re.compile(r"^(?:vm\.memory\.util(?:ization)?(?:\[.*\])?|vm\.memory\.size\[pused\]|fgate\.memory\.util(?:\[.*\])?)$"),
    "disk": re.compile(r"^(?:vfs\.fs\.(?:dependent\.)?size\[.*,pused\]|vfs\.fs\.pused(?:\[.*\])?)$"),
}
BASELINE_BATCH = 20
_BASELINE_WINDOW_S = 4200  # Long enough to hold a sample of an hourly item.
_RATE_UNITS = {"bps", "b/s", "pps", "packets/s", "octets/s", "bytes/s"}
_INTERFACE_MEASUREMENTS = {
    "net.if.adminstatus": "administrative_state",
    "net.if.status": "operational_state",
    "net.if.get.operstate": "operational_state",
    "net.if.speed": "link_speed",
    "net.if.get.speed": "link_speed",
}
_INTERFACE_INDEX = re.compile(r"^(?:if[A-Za-z]+\.|ifIndex[=:])([0-9]{1,10})$", re.I)
_CORELIGHT_STATUS = {
    "corelight.export.probe_state[humio]": {"fresh", "missing_credentials", "authentication_failure", "api_failure",
                                           "no_recent_events", "delayed_ingestion", "clock_mismatch", "unsupported_configuration"},
    "corelight.yara.configured": {"enabled", "disabled", "unknown"},
    "corelight.yara.configured_source": {"operator_setting", "unconfigured", "policy_projection", "policy_unavailable", "policy_incomplete"},
    "corelight.yara.broker_state": {"listening", "expected_disabled", "configuration_unknown",
                                   "unexpectedly_unavailable", "unexpected_listener", "unavailable"},
    **dict.fromkeys(("corelight.boot.state", "corelight.yara.state", "corelight.tcp.state", "corelight.processes.state", "corelight.ntp.state",
                     "corelight.system.disk_state", "corelight.system.kernel_state", "corelight.system.state"),
                    {"fresh", "incomplete", "unavailable", "unconfigured"}),
}
_CORELIGHT_STATUS.update(dict.fromkeys(
    (f"corelight.publication.{stream}.state" for stream in ("zeek", "loss", "peer_loss", "suricata", "bridge", "reporter")),
    {"unconfigured", "clock_mismatch", "on_schedule", "inspection_incomplete", "awaiting_first", "missed"},
))
_CORELIGHT_STATUS.update(dict.fromkeys(
    (f"corelight.source.{stream}.boot_epoch" for stream in ("zeek", "loss", "peer_loss", "suricata", "bridge", "reporter")),
    {"current", "previous"},
))
_CORELIGHT_STATUS.update(dict.fromkeys(
    (f"corelight.source.{stream}.inspection" for stream in ("zeek", "loss", "peer_loss", "suricata", "bridge", "reporter")),
    {"complete", "incomplete"},
))
_CORELIGHT_STATUS["corelight.export.probe_state[utmstack]"] = _CORELIGHT_STATUS["corelight.export.probe_state[humio]"]

_CORELIGHT_LIVE_METRIC = re.compile(r"^corelight\.(peer_loss|zeek|loss|suricata|bridge)_")
_CORELIGHT_SOURCE_STATE = {0: "unavailable", 1: "fresh", 2: "delayed_publication", 3: "conflicting", 4: "inspection_incomplete"}
_CORELIGHT_CAPABILITY_PREFIXES = {
    "archive_publication": "corelight.publication.",
    "source_inspection": "corelight.source.",
    "receiver_probe": "corelight.export.probe_state[",
    "receiver_timestamps": "corelight.export.last_received[",
}


@dataclass(frozen=True)
class ZabbixConnection:
    url: str
    token: str = field(repr=False)
    interval: int = DEFAULT_POLL_SECONDS
    ca_file: str | None = field(default=None, repr=False)
    ssl_context: ssl.SSLContext | None = field(default=None, repr=False, compare=False)


def zabbix_connection(url: Any, token: Any, interval: Any, ca_file: Any = None) -> ZabbixConnection:
    if not isinstance(url, str) or not isinstance(token, str):
        raise ValueError("invalid_zabbix_url")
    base = url.strip().rstrip("/")
    parsed = urlsplit(base)
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
        or parsed.query or parsed.fragment or parsed.port == 0 or not base.isprintable()
        or "\\" in base or any(char.isspace() for char in base)
        or not re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*", parsed.path)
    ):
        raise ValueError("invalid_zabbix_url")
    if not token or len(token) > 256 or not token.isascii() or not token.isprintable() or any(char.isspace() for char in token):
        raise ValueError("invalid_zabbix_token")
    if type(interval) is not int or not MIN_POLL_SECONDS <= interval <= MAX_POLL_SECONDS:
        raise ValueError("invalid_zabbix_interval")
    return ZabbixConnection(base, token, interval, certificate_path(ca_file))


async def zabbix_get(session: aiohttp.ClientSession, config: ZabbixConnection, method: str, params: dict) -> Any:
    if method not in _API_METHODS:
        raise ValueError("unsupported Zabbix read")
    async with session.post(
        f"{config.url}/api_jsonrpc.php",
        headers={"Authorization": f"Bearer {config.token}", "Content-Type": "application/json-rpc"},
        json={"jsonrpc": "2.0", "method": method, "params": params, "id": 1},
        allow_redirects=False, ssl=request_ssl(config.ca_file, config.ssl_context), timeout=aiohttp.ClientTimeout(total=6),
    ) as response:
        if response.status in (401, 403):
            raise ZabbixReadError("authentication_or_role_denied")
        if response.status != 200:
            return None
        reply = await bounded_json(response)
        if isinstance(reply, dict) and reply.get("id") == 1 and reply.get("jsonrpc") == "2.0":
            if isinstance(error := reply.get("error"), dict):
                # Match known diagnostic classes without relaying server-supplied text.
                details = error.get("data")
                text = details.lower() if isinstance(details, str) else ""
                if "no permissions to call" in text:
                    raise ZabbixReadError("method_not_allowed_by_role")
                if any(term in text for term in ("not authorized", "not authorised", "re-login", "session terminated", "api token expired")):
                    raise ZabbixReadError("token_rejected")
                if "permission" in text:
                    raise ZabbixReadError("authentication_or_role_denied")
                raise ZabbixReadError("api_method_or_parameters_rejected")
            return reply.get("result")
        return None


@dataclass
class ZabbixSnapshot:
    hosts: ObservationSnapshot[list[dict[str, Any]]] = field(default_factory=ObservationSnapshot)
    problems: ObservationSnapshot[list[dict[str, Any]]] = field(default_factory=ObservationSnapshot)
    items: ObservationSnapshot[list[dict[str, Any]]] = field(default_factory=ObservationSnapshot)
    triggers: ObservationSnapshot[dict[str, list[str]]] = field(default_factory=ObservationSnapshot)
    events: ObservationSnapshot[list[dict[str, Any]]] = field(default_factory=ObservationSnapshot)
    maps: ObservationSnapshot[list[dict[str, Any]]] = field(default_factory=ObservationSnapshot)
    history: ObservationSnapshot[dict[str, list[list[int | float]]]] = field(default_factory=ObservationSnapshot)
    sweeps: dict[str, ZabbixSweep] = field(default_factory=dict)
    problem_cursor: int | None = None
    problem_rows: dict[str, dict] = field(default_factory=dict)
    event_cursor: int | None = None
    event_rows: dict[str, dict] = field(default_factory=dict)
    trigger_ids: tuple[str, ...] = ()
    trigger_position: int = 0
    history_position: int = 0
    master_cadences: dict[str, int] = field(default_factory=dict)
    baselines: dict[str, dict[str, Any]] = field(default_factory=dict)


def _text(value: Any) -> str | None:
    return value[:255] if isinstance(value, str) and value else None


def zabbix_id(value: Any) -> str | None:
    if type(value) is int:
        value = str(value)
    return value if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) else None


def _timestamp(value: Any) -> str | None:
    try:
        ticks = int(value)
        if ticks > 0:
            return datetime.fromtimestamp(ticks, UTC).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    return None


def _ip(value: Any) -> str | None:
    if isinstance(value, str) and value:
        try:
            address = ip_address(value)
        except ValueError:
            return None
        return None if address.is_unspecified else str(address)
    return None


def _host(raw: dict) -> dict[str, Any] | None:
    key = zabbix_id(raw.get("hostid"))
    if not key:
        return None
    inventory = raw.get("inventory") if isinstance(raw.get("inventory"), dict) else {}
    macs = [mac for name in ("macaddress_a", "macaddress_b") if (mac := normalize_mac(inventory.get(name)))]
    interfaces = []
    tags: dict[str, set[str]] = {}
    for tag in (raw["tags"][:64] if isinstance(raw.get("tags"), list) else ()):
        if isinstance(tag, dict) and tag.get("tag") in ("netorbit.kind", "netorbit.site", "netorbit.scope", "netorbit.depends_on"):
            if value := _text(tag.get("value")):
                tags.setdefault(tag["tag"], set()).add(value)
    def unique(name):
        values = tags.get(f"netorbit.{name}", ())
        return next(iter(values)) if len(values) == 1 else None
    reported = raw.get("interfaces")
    for interface in reported[:64] if isinstance(reported, list) else ():
        if not isinstance(interface, dict) or not (ident := zabbix_id(interface.get("interfaceid"))):
            continue
        address, dns = _ip(interface.get("ip")), _text(interface.get("dns"))
        use_ip = str(interface.get("useip")) == "1" if "useip" in interface else bool(address and not dns)
        interfaces.append({
            "id": ident, "ip": address, "dns": dns,
            "use_ip": use_ip, "type": str(interface.get("type")),
            "availability": {"0": "unknown", "1": "available", "2": "unavailable"}.get(str(interface.get("available")), "unknown"),
        })
    return {
        "host_id": key, "technical_name": _text(raw.get("host")), "name": _text(raw.get("name")),
        "monitoring_enabled": {"0": True, "1": False}.get(str(raw.get("status"))),
        "macs": macs, "interfaces": interfaces, "interfaces_truncated": isinstance(reported, list) and len(reported) > 64,
        "serials": [value for name in ("serialno_a", "serialno_b") if (value := _text(inventory.get(name)))],
        "object_kind": unique("kind"), "site": unique("site"), "scope": unique("scope"),
        "depends_on": sorted({ident for value in tags.get("netorbit.depends_on", ()) if (ident := zabbix_id(value))}),
    }


def _category(raw: dict) -> str:
    tags = raw.get("tags")
    values = {str(row.get("value", "")).casefold() for row in (tags[:64] if isinstance(tags, list) else ())
              if isinstance(row, dict) and str(row.get("tag", "")).casefold() in ("scope", "category", "component")}
    name = str(raw.get("name") or "")[:512].casefold()
    if values & {"security_control", "control_health", "subscription_health", "signature_health"} or (
        re.search(r"\b(?:fortiguard|security|antivirus|ips)\b", name)
        and (re.search(r"\bsubscription\b.*\bexpired\b|\bexpired\b.*\bsubscription\b", name)
             or re.search(r"\bsignature(?:s| database)?\b.*\b(?:stale|out.of.date)\b", name))
    ) or re.search(r"^fortigate: (?:service \[.*\]: licen[cs]e status|new available firmware)", name):
        return "security_control"
    if values & {"performance", "interface_performance"}:
        return "performance"
    if values & {"configuration_change", "administrative_change"}:
        return "administrative_change"
    if values & {"threat", "ids", "ips", "intrusion", "malware", "detection"}:
        return "security"
    # A generic security tag usually marks a control or hardening check, not an observed threat.
    if "security" in values:
        return "security_control"
    if values & {"application", "app", "sensor", "export", "yara", "reporter"}:
        return "application"
    return "operational"


_DETECTION_TAGS = {
    "src_ip": "source_ip", "source_ip": "source_ip", "srcip": "source_ip", "dst_ip": "destination_ip",
    "destination_ip": "destination_ip", "dstip": "destination_ip", "src_port": "source_port", "dst_port": "destination_port",
    "source_port": "source_port", "destination_port": "destination_port", "protocol": "protocol", "proto": "protocol",
    "direction": "direction", "signature": "signature", "disposition": "disposition",
    "action": "action", "action_result": "action_result", "event_severity": "event_severity",
    "authentication_result": "authentication_result", "session_id": "session_id", "flow_id": "flow_id",
    "original_source_ip": "original_source_ip", "original_source_port": "original_source_port",
    "original_destination_ip": "original_destination_ip", "original_destination_port": "original_destination_port",
    "session_at": "session_at",
}


def _detection(raw: dict) -> dict[str, Any]:
    """Flow details published as event tags. Ambiguous repeats are left out."""
    values: dict[str, set] = {}
    tags = raw.get("tags")
    for row in tags[:64] if isinstance(tags, list) else ():
        if not isinstance(row, dict) or not (field_name := _DETECTION_TAGS.get(str(row.get("tag", "")).casefold())):
            continue
        value = row.get("value")
        if field_name.endswith("_ip"):
            value = _ip(value)
        elif field_name.endswith("_port"):
            value = int(value) if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value) and 0 < int(value) < 65536 else None
        elif field_name == "session_at":
            value = _timestamp(value)
        else:
            value = value.strip()[:64] if isinstance(value, str) and value.strip() and value.isprintable() else None
        if value is not None:
            values.setdefault(field_name, set()).add(value)
    return {name: next(iter(found)) for name, found in values.items() if len(found) == 1}


def _map(raw: dict) -> dict | None:
    if ident := zabbix_id(raw.get("sysmapid")):
        return {"map_id": ident, "name": _text(raw.get("name")),
                "map_elements": len(raw["selements"]) if isinstance(raw.get("selements"), list) else None,
                "map_links": len(raw["links"]) if isinstance(raw.get("links"), list) else None}
    return None


def _event(raw: dict) -> dict | None:
    if row := _problem(raw):
        hosts = raw.get("hosts")
        row["host_ids"] = [ident for host in (hosts[:64] if isinstance(hosts, list) else ())
                           if isinstance(host, dict) and (ident := zabbix_id(host.get("hostid")))]
        row["event_value"] = {"0": "recovery", "1": "problem"}.get(str(raw.get("value")))
        return row
    return None


def _problem(raw: dict) -> dict[str, Any] | None:
    event, trigger = zabbix_id(raw.get("eventid")), zabbix_id(raw.get("objectid"))
    if not event or not trigger:
        return None
    severity = str(raw.get("severity"))
    tags = raw.get("tags")
    planned = any(isinstance(tag, dict) and str(tag.get("tag")).casefold() == "disposition"
                  and str(tag.get("value")).casefold() in {"planned_replacement", "planned replacement"}
                  for tag in (tags[:64] if isinstance(tags, list) else ()))
    return {
        "event_id": event, "trigger_id": trigger, "name": _text(raw.get("name")),
        "severity": int(severity) if severity in "012345" and len(severity) == 1 else None,
        "started_at": _timestamp(raw.get("clock")), "acknowledged": str(raw.get("acknowledged")) == "1",
        "recovery_event_id": zabbix_id(raw.get("r_eventid")),
        "suppressed": str(raw.get("suppressed")) == "1", "category": (category := _category(raw)),
        **({"detection": _detection(raw)} if category == "security" else {}),
        **({"administrative_disposition": "planned_replacement"} if planned else {}),
    }


def _cadence(value: Any) -> int | None:
    match = re.fullmatch(r"([1-9][0-9]{0,7})([smhdw]?)", str(value))
    if not match:
        return None
    return int(match[1]) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[match[2]]


def _unsigned(value: Any) -> int | None:
    if type(value) is int or isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value):
        number = int(value)
        if 0 <= number < 2**64:
            return number
    return None


def _metric(raw: dict) -> dict[str, Any] | None:
    host, item = zabbix_id(raw.get("hostid")), zabbix_id(raw.get("itemid"))
    key = _text(raw.get("key_"))
    if not host or not item or not key or key in ("corelight.stats", "corelight.operations") or not key.startswith(_METRIC_PREFIXES):
        return None
    name, _, parameter = key.partition("[")
    interface = None
    if name.startswith("net.if.") and parameter.endswith("]"):
        try:
            interface = next(iter(next(csv.reader([parameter[:-1]], strict=True))), None)
        except csv.Error:
            pass
    if_index = _INTERFACE_INDEX.fullmatch(interface) if interface else None
    stamp = _timestamp(raw.get("lastclock"))
    sample = None
    value = raw.get("lastvalue")
    status_value = value if stamp and isinstance(value, str) and value in _CORELIGHT_STATUS.get(key, ()) else None
    if stamp and isinstance(value, (str, int, float)) and len(str(value)) < 48 and str(raw.get("value_type")) in ("0", "3"):
        try:
            if str(raw.get("value_type")) == "3":
                sample = _unsigned(value)
            elif type(value) is not bool:
                sample = float(value)
        except (ValueError, OverflowError):
            pass
        if sample is not None and not math.isfinite(sample):
            sample = None
    return {
        "host_id": host, "item_id": item, "value_type": 3 if str(raw.get("value_type")) == "3" else 0, "key": key, "metric": name, "name": _text(raw.get("name")),
        "interface": interface, "if_index": int(if_index[1]) if if_index else None, "units": _text(raw.get("units")),
        "value": sample, "status_value": status_value, "sample_at": stamp, "supported": {"0": True, "1": False}.get(str(raw.get("state"))),
        "exact_value": str(sample) if type(sample) is int and abs(sample) >= 2**53 else None,
        "sampling_interval_s": _cadence(raw.get("delay")), "master_item_id": zabbix_id(raw.get("master_itemid")),
    }


_INTERFACE_LABEL = re.compile(r"^Interface (.+?)(?:\(([^()]*)\))?:\s")


def _interface_names(metric: dict) -> tuple[str, ...]:
    """The port name and alias Zabbix's own interface templates put in front of the item name."""
    match = _INTERFACE_LABEL.match(metric.get("name") or "")
    return tuple(value.strip() for value in match.groups() if value and value.strip()) if match else ()


def reported_interfaces(items: ObservationSnapshot, now: datetime) -> dict[str, list[dict]]:
    """Interface tables a device reported to Zabbix through its SNMP interface items.

    Each row pairs the ifIndex in an item key with the port name Zabbix's interface template
    put in front of the item name. An index or a name reported inconsistently is left out
    rather than guessed. Rows are current while one of their items was sampled recently.
    """
    failed = items.status is not None and items.status.status == "failed"
    claims: dict[str, dict[int, set[tuple[str, str | None]]]] = {}
    samples: dict[tuple[str, int], list] = {}
    for metric in items.data or ():
        labels = _interface_names(metric)
        if not metric["metric"].startswith("net.if.") or metric["if_index"] is None or not labels or not metric["supported"]:
            continue
        host, index = metric["host_id"], metric["if_index"]
        claims.setdefault(host, {}).setdefault(index, set()).add((labels[0], labels[1] if len(labels) > 1 else None))
        samples.setdefault((host, index), []).append(metric)
    result = {}
    for host, indexes in claims.items():
        named = {
            index: (min(name for name, _ in names), aliases.pop() if len(aliases := {alias for _, alias in names}) == 1 else None)
            for index, names in indexes.items() if len({name.casefold() for name, _ in names}) == 1
        }
        counts: dict[str, int] = {}
        for name, _alias in named.values():
            counts[name.casefold()] = counts.get(name.casefold(), 0) + 1
        rows = []
        for index, (name, alias) in sorted(named.items()):
            if counts[name.casefold()] != 1:
                continue
            current = not failed and any(
                metric["sample_at"] and (now - datetime.fromisoformat(metric["sample_at"])).total_seconds()
                <= max(900, (metric["sampling_interval_s"] or 0) * 3) for metric in samples[(host, index)]
            )
            status = next((metric["value"] for metric in samples[(host, index)] if metric["metric"] == "net.if.status"
                           and metric["value"] in (1, 2, 7) and current), None)
            rows.append({"name": name, "alias": alias or None, "if_index": index, "if_index_source": "zabbix",
                         "source": "zabbix_interfaces", "freshness": "current" if current else "stale",
                         **({"oper_status": int(status)} if status is not None else {})})
        if rows:
            result[host] = rows
    return result


def _interface_measurement(metric: dict) -> dict:
    name = metric["metric"]
    if kind := _INTERFACE_MEASUREMENTS.get(name):
        return {"measurement_kind": kind}
    parts = name.removeprefix("net.if.").removeprefix("get.").split(".")
    if not name.startswith("net.if.") or parts[0] not in ("in", "out"):
        return {}
    units = (metric["units"] or "").casefold()
    kind = ("rate" if units in _RATE_UNITS else "cumulative_counter" if parts[-1] == "total"
            or units in {"packets", "octets", "bytes"} else "reported_counter")
    return {"measurement_kind": kind, "direction": "rx" if parts[0] == "in" else "tx"}


def _read_rows(raw: Any, limit: int, parser: Callable) -> tuple[list[dict] | None, bool]:
    if not isinstance(raw, list):
        return None, False
    parsed = [value for row in raw[:limit] if isinstance(row, dict) and (value := parser(row)) is not None]
    if raw and not parsed:
        return None, False
    return parsed, len(parsed) != len(raw)


@dataclass
class ZabbixSweep:
    keys: list[str]
    position: int = 0
    rows: dict[str, dict] = field(default_factory=dict)
    reasons: set[str] = field(default_factory=set)


# Expected behavior of a bounded read. These explain the data without marking the read incomplete.
_NOTICES = frozenset({"rotating_selected_history", "history_window_limit"})


def _status(previous, rows, now, reasons=(), *, complete=True):
    if rows is None:
        last = previous.status.last_success_at if previous.status else None
        return ObservationSnapshot(previous.data, CollectionStatus("failed", now, last, tuple(reasons)))
    last = now if complete else previous.status.last_success_at if previous.status else None
    return ObservationSnapshot(rows, CollectionStatus("partial" if set(reasons) - _NOTICES else "success", now, last, tuple(reasons)))


class ZabbixReadError(ValueError):
    pass


async def collect_zabbix(
    get: Callable[[str, dict], Awaitable[Any]], previous: ZabbixSnapshot, now: str,
) -> ZabbixSnapshot:
    """Use explicit ID batches where Zabbix has no offset and keyset paging for events."""
    async def read(method, params):
        try:
            result = await get(method, params)
            return (result, None) if isinstance(result, list) else (None, "invalid_or_unsupported_response")
        except ZabbixReadError as error:
            return None, str(error)
        except (aiohttp.ClientConnectorCertificateError, aiohttp.ClientSSLError):
            return None, "tls_verification_failed"
        except TimeoutError:
            return None, "request_timeout"
        except (aiohttp.ClientError, OSError):
            return None, "connection_failed"
        except (ValueError, RecursionError):
            return None, "invalid_response"

    async def inventory(scope, method, params, key, ids_param, parser, limit):
        old = getattr(previous, scope)
        pending = previous.sweeps.get(scope)
        if pending is None:
            raw, error = await read(method, {**params, "limit": limit + 1, "sortfield": key})
            if raw is None and error not in ("request_timeout", "invalid_or_unsupported_response"):
                return _status(old, None, now, [error]), None
            rows, malformed = _read_rows(raw, limit, parser)
            if raw is not None and len(raw) <= limit:
                invalid = malformed or rows is None
                return _status(old, rows, now, ["invalid_rows"] if invalid else [], complete=not invalid), None
            detail_error = error
            id_limit = limit * 8
            index_params = {name: value for name, value in params.items() if not name.startswith("select") and name != "limitSelects"}
            is_items = scope == "items"
            ids, error = await read(method, {**index_params, "output": [key, "key_"] if is_items else [key],
                                             "limit": id_limit + 1, "sortfield": ["key_", key] if is_items else key})
            if ids is None:
                return _status(old, rows, now, ["detail_limit", error], complete=False), None
            indexed = {id_: row for row in ids[:id_limit] if isinstance(row, dict) and (id_ := zabbix_id(row.get(key)))}
            keys = list(indexed)
            if is_items:
                def priority(ident):
                    item_key = indexed[ident].get("key_")
                    return next((rank for rank, prefix in enumerate(_PRIORITY_ITEM_PREFIXES)
                                 if isinstance(item_key, str) and item_key.startswith(prefix)), len(_PRIORITY_ITEM_PREFIXES)), int(ident)

                keys.sort(key=priority)
            reasons = {"inventory_id_limit"} if len(ids) > id_limit else set()
            if detail_error:
                reasons.add("detail_response_too_large_or_timed_out")
            if len(keys) != min(id_limit, len(ids)):
                reasons.add("invalid_inventory_ids")
            if not keys:
                return _status(old, rows, now, ["detail_limit", "invalid_inventory_ids"], complete=False), None
            # Retain already-read rows for the first batch and fetch all remaining IDs in bounded polls.
            initial = {str(row[key]): row for row in (raw or ())[:limit] if isinstance(row, dict) and zabbix_id(row.get(key))}
            pending = ZabbixSweep(keys, rows=initial, reasons=reasons)
        # Copy incremental state so a canceled coordinator refresh leaves the prior snapshot intact.
        current = ZabbixSweep(pending.keys, pending.position, dict(pending.rows), set(pending.reasons))
        page = current.keys[current.position:current.position + limit]
        missing = [ident for ident in page if ident not in current.rows]
        if missing:
            # Large host/interface responses need smaller bounded requests than numeric items.
            size = 64 if scope == "hosts" else 256
            groups = [missing[start:start + size] for start in range(0, len(missing), size)]
            if len(groups) > 4:
                groups = groups[:4]
                page = page[:page.index(groups[-1][-1]) + 1]
            replies = await asyncio.gather(*(read(method, {
                **params, ids_param: batch, "limit": len(batch) + 1,
            }) for batch in groups))
            for batch, (raw, error) in zip(groups, replies, strict=True):
                if raw is None:
                    current.reasons.add(error)
                    continue
                requested = set(batch)
                returned = {ident: row for row in raw if isinstance(row, dict)
                            and (ident := zabbix_id(row.get(key))) in requested}
                current.rows.update(returned)
                if len(returned) != len(batch) or len(raw) != len(returned):
                    current.reasons.add("inventory_changed_or_inaccessible")
        current.position += len(page)
        done = current.position >= len(current.keys)
        collected = [current.rows[ident] for ident in current.keys[:current.position] if ident in current.rows]
        rows, malformed = _read_rows(collected, len(collected), parser)
        if malformed or rows is None:
            current.reasons.add("invalid_rows")
        if scope == "hosts" and any(len(row.get("interfaces") or []) > 64 for row in current.rows.values()):
            current.reasons.add("host_interface_limit")
        if not done or current.reasons - {"detail_response_too_large_or_timed_out"}:
            id_name = "host_id" if scope == "hosts" else "item_id"
            merged = {row[id_name]: row for row in old.data or ()}
            merged.update((row[id_name], row) for row in rows or ())
            rows = list(merged.values())[-limit * 8:]
        reasons = sorted(current.reasons - {"detail_response_too_large_or_timed_out"} if done else
                         current.reasons | {"inventory_sweep_in_progress"})
        return _status(old, rows, now, reasons, complete=done and not reasons), None if done else current

    host_params = {
        "output": ["hostid", "host", "name", "status"],
        "selectInterfaces": ["interfaceid", "ip", "dns", "useip", "type", "available"],
        "selectInventory": ["macaddress_a", "macaddress_b", "serialno_a", "serialno_b"], "limitSelects": 65,
        "selectTags": ["tag", "value"],
    }
    problem_params = {
        "output": ["eventid", "objectid", "name", "severity", "clock", "acknowledged", "suppressed"],
        "selectTags": ["tag", "value"], "object": 0, "source": 0, "sortfield": "eventid", "sortorder": "ASC",
        "limit": MAX_PROBLEMS + 1,
    }

    async def event_page(method, old, params, parser, cursor, buffered, maximum):
        if cursor is not None:
            params = {**params, "eventid_from": str(cursor)}
        raw, error = await read(method, params)
        if raw is None:
            return _status(old, None, now, [error]), cursor, buffered
        rows, malformed = _read_rows(raw[:maximum], maximum, parser)
        window = dict(buffered)
        if method == "event.get":
            from_clock = _timestamp(params["time_from"])
            window = {key: row for key, row in window.items() if row["started_at"] and row["started_at"] >= from_clock}
        rows = window | {row["event_id"]: row for row in rows or ()}
        limited = len(raw) > maximum
        reasons = {"invalid_rows"} if malformed and not limited else set()
        if limited:
            last = raw[maximum - 1]
            ident = zabbix_id(last.get("eventid")) if isinstance(last, dict) else None
            if ident is None or cursor is not None and int(ident) < cursor:
                reasons.add("event_order_invalid")
                return _status(old, list(rows.values()), now, sorted(reasons), complete=False), None, {}
            if len(rows) >= maximum * 8:
                reasons.add("event_inventory_limit")
                if method == "problem.get":
                    return _status(old, list(rows.values()), now, sorted(reasons), complete=False), None, {}
                rows = dict(list(rows.items())[-(maximum * 8 - maximum):])
            reasons.add("event_sweep_in_progress")
            in_view = {row["event_id"]: row for row in old.data or ()} | rows
            return _status(old, list(in_view.values())[-maximum * 8:], now, sorted(reasons), complete=False), int(ident) + 1, rows
        if method == "event.get":
            high = str(max(map(int, rows), default=0))
            next_event = int(high) + 1 if rows else cursor
            if len(rows) >= maximum * 8 - maximum:
                reasons.add("event_inventory_limit")
            return _status(old, list(rows.values()), now, sorted(reasons)), next_event, rows
        return _status(old, list(rows.values()), now, sorted(reasons)), None, {}

    host_read, problem_read = await asyncio.gather(
        inventory("hosts", "host.get", host_params, "hostid", "hostids", _host, MAX_HOSTS),
        event_page("problem.get", previous.problems, problem_params, _problem,
                   previous.problem_cursor, previous.problem_rows, MAX_PROBLEMS),
    )
    hosts, host_sweep = host_read
    problems, problem_cursor, problem_rows = problem_read
    if hosts.status.status == "success" and any(h.get("interfaces_truncated") for h in hosts.data or ()):
        hosts = _status(previous.hosts, hosts.data, now, ["host_interface_limit"], complete=False)
    host_ids = [host["host_id"] for host in hosts.data or ()]
    item_params = {
        "hostids": host_ids, "monitored": True, "filter": {"value_type": [0, 3]},
        "search": {"key_": _METRIC_PREFIXES}, "searchByAny": True, "startSearch": True,
        "output": ["itemid", "hostid", "key_", "name", "units", "lastclock", "lastvalue", "value_type", "state", "delay", "master_itemid"],
    }

    async def items_read():
        if not host_ids:
            ready = hosts.data is not None
            return _status(previous.items, [] if ready else None, now, [] if ready else ["host_inventory_unavailable"]), None
        snapshot, sweep = await inventory("items", "item.get", item_params, "itemid", "itemids", _metric, MAX_ITEMS)
        status_raw, error = await read("item.get", {
            **item_params, "filter": {"key_": list(_CORELIGHT_STATUS), "value_type": [1]}, "search": {},
            "searchByAny": False, "limit": MAX_ITEMS + 1, "sortfield": "itemid",
        })
        if snapshot.data is not None:
            states, partial = _read_rows(status_raw, MAX_ITEMS, _metric)
            reasons = list(snapshot.status.reasons)
            if status_raw is None:
                reasons.append(error)
            elif partial:
                reasons.append("corelight_status_limit")
            elif states is None:
                reasons.append("invalid_corelight_status_rows")
            if hosts.status.status != "success":
                reasons.append("host_inventory_partial")
            numeric = [row for row in snapshot.data if row["key"] not in _CORELIGHT_STATUS]
            previous_states = [row for row in previous.items.data or () if row["key"] in _CORELIGHT_STATUS]
            if states is None:
                states = previous_states
            elif partial:
                retained = {row["item_id"]: row for row in previous_states}
                retained.update((row["item_id"], row) for row in states)
                states = list(retained.values())[-MAX_ITEMS:]
            if snapshot.status.status != "failed":
                snapshot = _status(previous.items, numeric + states, now, reasons, complete=not reasons)
        return snapshot, sweep

    async def trigger_read():
        trigger_ids = {row["trigger_id"] for row in problems.data or ()}
        if problems.data is None:
            return _status(previous.triggers, None, now, ["problem_inventory_unavailable"]), 0
        cached = {key: value for key, value in (previous.triggers.data or {}).items() if key in trigger_ids}
        missing = sorted(trigger_ids - cached.keys(), key=int)
        # Cycle cached and inaccessible triggers too. An unresolved first page cannot block the rest.
        if trigger_ids != set(previous.trigger_ids):
            order, position = missing + sorted(cached, key=int), 0
        else:
            order, position = list(previous.trigger_ids), previous.trigger_position
        batch = order[position:position + MAX_PROBLEMS]
        if not batch:
            return _status(previous.triggers, {}, now), 0
        raw, error = await read("trigger.get", {
            "triggerids": batch, "output": ["triggerid"], "selectHosts": ["hostid"],
            "selectItems": ["itemid", "hostid"], "limitSelects": 65, "limit": len(batch) + 1,
        })
        if raw is None:
            return _status(previous.triggers, None, now, [error]), position
        returned = {}
        for row in raw:
            if not isinstance(row, dict) or (ident := zabbix_id(row.get("triggerid"))) not in batch:
                continue
            direct, via_items = row.get("hosts"), row.get("items")
            matches = {host for entries in (direct, via_items) if isinstance(entries, list)
                       for entry in entries if isinstance(entry, dict) and (host := zabbix_id(entry.get("hostid")))}
            if matches:
                returned[ident] = sorted(matches, key=int)
        cached.update(returned)
        reasons = []
        if trigger_ids - cached.keys():
            reasons.append("trigger_host_mappings_missing")
        if len(order) > len(batch) and position + len(batch) < len(order):
            reasons.append("trigger_sweep_in_progress")
        if any(len(row.get("hosts") or ()) >= 65 for row in raw if isinstance(row, dict)):
            reasons.append("trigger_host_limit")
        return _status(previous.triggers, cached, now, reasons), (position + len(batch)) % len(order)

    async def maps_read():
        raw, error = await read("map.get", {
            "output": ["sysmapid", "name"], "selectSelements": ["selementid"], "selectLinks": ["linkid"],
            "sortfield": "name", "limit": 65,
        })
        if raw is None:
            return _status(previous.maps, None, now, [error])
        rows, partial = _read_rows(raw, 64, _map)
        if not raw:
            # Zabbix returns an empty list both without maps and when none are shared with this user.
            return ObservationSnapshot([], CollectionStatus("success", now, now, ("no_maps_shared",)))
        return _status(previous.maps, rows, now, ["map_inventory_limit" if len(raw) > 64 else "invalid_rows"]
                       if partial or rows is None else [])

    time_from = int(datetime.fromisoformat(now).timestamp()) - 86400
    events_params = {**problem_params, "output": ["eventid", "objectid", "clock", "value", "severity", "name", "r_eventid", "acknowledged", "suppressed"],
                     "selectHosts": ["hostid"], "limit": 129, "time_from": time_from}
    item_read, trigger_result, maps, event_result = await asyncio.gather(
        items_read(), trigger_read(), maps_read(),
        event_page("event.get", previous.events, events_params, _event,
                   previous.event_cursor, previous.event_rows, 128),
    )
    metrics, item_sweep = item_read
    triggers, trigger_position = trigger_result
    events, event_cursor, event_rows = event_result
    new_triggers = {row["trigger_id"] for row in problems.data or ()}
    trigger_order = tuple(previous.trigger_ids) if set(previous.trigger_ids) == new_triggers else tuple(
        sorted(new_triggers - (previous.triggers.data or {}).keys(), key=int)
        + sorted(new_triggers & (previous.triggers.data or {}).keys(), key=int))
    history, history_position = await collect_history(read, previous, metrics, now)
    baselines = await collect_baselines(read, previous, metrics, now)
    masters = sorted({row["master_item_id"] for row in metrics.data or () if row["key"].startswith("corelight.")
                      and row["master_item_id"] and not row["sampling_interval_s"]}, key=int)[:64]
    master_cadences = {item: previous.master_cadences[item] for item in masters if item in previous.master_cadences}
    if masters:
        cadence_rows, _error = await read("item.get", {
            "itemids": masters, "output": ["itemid", "delay"], "limit": len(masters),
        })
        if isinstance(cadence_rows, list):
            requested = set(masters)
            master_cadences = {ident: cadence for row in cadence_rows[:len(masters)] if isinstance(row, dict)
                               and (ident := zabbix_id(row.get("itemid"))) in requested
                               and (cadence := _cadence(row.get("delay")))}
    return ZabbixSnapshot(
        hosts, problems, metrics, triggers, events, maps, history,
        {name: sweep for name, sweep in (("hosts", host_sweep), ("items", item_sweep)) if sweep},
        problem_cursor, problem_rows, event_cursor, event_rows, trigger_order, trigger_position, history_position, master_cadences,
        baselines,
    )


def _usage(metric: dict) -> str | None:
    """CPU, memory or disk use as a percentage of what the device has."""
    return next((kind for kind, pattern in _USAGE.items() if pattern.match(metric["key"])), None) if metric["units"] == "%" else None


async def collect_baselines(read, previous, metrics, now) -> dict[str, dict[str, Any]]:
    """Average use over the last hour, the same hour yesterday and a week ago. A few items each poll, each item hourly."""
    stamp = int(datetime.fromisoformat(now).timestamp())
    items = {row["item_id"]: row for row in metrics.data or () if row["supported"] and row["value"] is not None and _usage(row)}
    kept = {ident: value for ident, value in previous.baselines.items() if ident in items}
    due = sorted((ident for ident in items if stamp - kept.get(ident, {}).get("checked", 0) >= 3600),
                 key=lambda ident: (kept.get(ident, {}).get("checked", 0), int(ident)))
    if not due:
        return kept
    # history.get reads one value type at a time.
    batch = [ident for ident in due if items[ident]["value_type"] == items[due[0]]["value_type"]][:BASELINE_BATCH]
    windows = {"average_1h": 0, "average_1d_ago": 86400, "average_7d_ago": 7 * 86400}
    replies = await asyncio.gather(*(read("history.get", {
        "history": items[batch[0]]["value_type"], "itemids": batch, "output": ["itemid", "clock", "value"],
        "time_from": stamp - ago - _BASELINE_WINDOW_S, "time_till": stamp - ago, "sortfield": "clock", "sortorder": "DESC", "limit": 3000,
    }) for ago in windows.values()))
    fresh = {ident: {**kept.get(ident, {}), "checked": stamp} for ident in batch}
    for name, (raw, _error) in zip(windows, replies, strict=True):
        if raw is None:
            continue
        samples: dict[str, list[float]] = {}
        for row in raw[:3000]:
            try:
                value = float(row["value"])
                if row["itemid"] in fresh and math.isfinite(value):
                    samples.setdefault(row["itemid"], []).append(value)
            except (KeyError, ValueError, TypeError):
                continue
        for ident, entry in fresh.items():
            entry[name] = round(sum(samples[ident]) / len(samples[ident]), 2) if ident in samples else None
    return kept | fresh


async def collect_history(read, previous, metrics, now):
    candidates = [row for row in metrics.data or () if row["supported"] and row["value"] is not None
                  and row["metric"] in {"net.if.in", "net.if.out", "system.cpu.util", "vm.memory.size",
                                       "corelight.storage.growth", "corelight.loss_percent", "corelight.suricata_drops_s"}]
    candidates.sort(key=lambda row: (row["host_id"], row["item_id"]))
    if not candidates:
        return _status(previous.history, {}, now), 0
    start = previous.history_position % len(candidates)
    window = (candidates[start:] + candidates[:start])[:8]
    stamp = int(datetime.fromisoformat(now).timestamp())
    cache = {key: values for key, values in (previous.history.data or {}).items()
             if values and values[-1][0] >= stamp - 3600}
    reasons, failed = set(), 0
    if len(candidates) > len(window):
        reasons.add("rotating_selected_history")
    replies = await asyncio.gather(*(read("history.get", {
        "history": row["value_type"], "itemids": [row["item_id"]],
        "time_from": max(stamp - 3600, cache.get(row["item_id"], [[0]])[-1][0]), "time_till": stamp,
        "output": ["clock", "ns", "value"], "sortfield": ["clock", "ns"], "sortorder": "DESC", "limit": 25,
    }) for row in window))
    for metric, (raw, error) in zip(window, replies, strict=True):
        if raw is None:
            reasons.add(error)
            failed += 1
            continue
        points = []
        for row in raw[:24]:
            try:
                at = int(row["clock"])
                value = _unsigned(row["value"]) if metric["value_type"] == 3 else float(row["value"])
                if stamp - 3600 <= at <= stamp and value is not None and math.isfinite(value):
                    points.append([at, value])
                else:
                    reasons.add("invalid_history_value")
            except (KeyError, ValueError, TypeError, OverflowError):
                reasons.add("invalid_history_value")
        retained = cache.pop(metric["item_id"], ())
        merged = {tuple(point) for point in [*retained, *points] if point[0] >= stamp - 3600}
        if merged:
            cache[metric["item_id"]] = [list(point) for point in sorted(merged)[-24:]]
        if len(raw) > 24:
            reasons.add("history_window_limit")
    if len(cache) > 256:
        cache = dict(list(cache.items())[-256:])
        reasons.add("history_cache_limit")
    if failed == len(window):
        # Nothing was read. Say so, keep what is cached and do not present it as a partial refresh.
        return _status(previous.history, None, now, sorted(reasons - _NOTICES)), start
    return _status(previous.history, cache, now, sorted(reasons)), (start + len(window)) % len(candidates)


MAX_HISTORY_HOURS = 24
MAX_HISTORY_POINTS = 120


async def item_history(get, item: dict, hours: int, now: datetime) -> dict[str, Any]:
    """Read one already collected numeric item for a bounded window, thinned for display."""
    result = {"item_id": item["item_id"], "name": item["name"] or item["key"], "units": item["units"], "hours": hours, "points": []}
    if not 1 <= hours <= MAX_HISTORY_HOURS:
        raise ValueError("history_window")
    stamp = int(now.timestamp())
    try:
        raw = await get("history.get", {
            "history": item["value_type"], "itemids": [item["item_id"]], "time_from": stamp - hours * 3600, "time_till": stamp,
            "output": ["clock", "value"], "sortfield": ["clock"], "sortorder": "DESC", "limit": 2001,
        })
    except ZabbixReadError as error:
        return {**result, "status": "failed", "reason": str(error)}
    except TimeoutError:
        return {**result, "status": "failed", "reason": "request_timeout"}
    except (aiohttp.ClientError, OSError, ValueError, RecursionError):
        return {**result, "status": "failed", "reason": "connection_failed"}
    if not isinstance(raw, list):
        return {**result, "status": "failed", "reason": "invalid_or_unsupported_response"}
    points = []
    for row in raw[:2000]:
        try:
            at = int(row["clock"])
            value = _unsigned(row["value"]) if item["value_type"] == 3 else float(row["value"])
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        valid = value is not None and math.isfinite(value)
        if valid and stamp - hours * 3600 <= at <= stamp:
            points.append((at, value))
    points.sort()
    intervals = sorted(second[0] - first[0] for first, second in zip(points, points[1:]) if second[0] > first[0])
    cadence = intervals[len(intervals) // 2] if len(intervals) >= 3 else None
    gaps = [[first[0], second[0]] for first, second in zip(points, points[1:])
            if cadence is not None and second[0] - first[0] > cadence * 3]
    if points:
        values = [value for _at, value in points]
        result["summary"] = {"latest": values[-1], "minimum": min(values), "maximum": max(values),
                             "average": math.fsum(value / len(values) for value in values)}
        result["summary_exact"] = {key: str(value) for key, value in result["summary"].items()
                                   if type(value) is int and abs(value) >= 2**53}
    result["window"] = [stamp - hours * 3600, stamp]
    result["gaps"] = gaps[:64]
    size = max(1, math.ceil(len(points) / MAX_HISTORY_POINTS))
    result["points"] = [
        [group[-1][0], math.fsum(value / len(group) for _at, value in group)]
        for group in (points[start:start + size] for start in range(0, len(points), size))
    ]
    if item["value_type"] == 3 and any(value >= 2**53 for _, value in points):
        result["points_exact"] = [[at, str(value)] for at, value in points[-MAX_HISTORY_POINTS:]]
    return {**result, "status": "partial" if len(raw) > 2000 else "success",
            "reason": "history_window_limit" if len(raw) > 2000 else None if points else "no_samples_in_window",
            "samples": len(points), "averaged": size > 1}


_DEVICE_OBJECTS = {"infrastructure", "endpoint", "unknown"}
_SERVICE_OBJECTS = {"service", "application", "cloud_service", "synthetic_check", "aggregate_health"}


def _physical_address(value):
    address = _ip(value)
    if address:
        parsed = ip_address(address)
        if not (getattr(parsed, "ipv4_mapped", None) or parsed).is_loopback:
            return address
    return None


def _host_dns(interface):
    dns = (interface.get("dns") or "").casefold().rstrip(".")
    return dns if dns and dns != "localhost" and not dns.endswith(".localhost") else None


def _unmapped_reason(host: dict) -> str:
    if host["macs"] or any(_physical_address(i["ip"]) and i["use_ip"] or _host_dns(i) for i in host["interfaces"]):
        return "no_device_with_this_address"
    return "host_reports_no_address"


def zabbix_evidence(
    config: ZabbixConnection, snapshot: ZabbixSnapshot, devices: dict[str, dict[str, Any]], now: datetime,
) -> tuple[dict[str | None, list[RelationshipEvidence]], dict[str, dict]]:
    """Keep monitoring records available when identity correlation is missing or ambiguous."""
    snapshots = {
        "zabbix_hosts": snapshot.hosts, "zabbix_problems": snapshot.problems,
        "zabbix_items": snapshot.items, "zabbix_triggers": snapshot.triggers,
        "zabbix_events": snapshot.events, "zabbix_maps": snapshot.maps, "zabbix_history": snapshot.history,
    }
    collections = {key: asdict(value.status) for key, value in snapshots.items() if value.status}
    rows: dict[str | None, list[RelationshipEvidence]] = {}
    addresses: dict[str, set[str]] = {}
    macs: dict[str, set[str]] = {}
    serials: dict[str, set[str]] = {}
    dns_names: dict[str, set[str]] = {}
    explicit: dict[str, set[str]] = {}
    for key, device in devices.items():
        for address in (device.get("ip"), *device.get("ips", ())):
            if value := _physical_address(address):
                addresses.setdefault(value, set()).add(key)
        for mac in (device.get("mac"), *device.get("macs", ())):
            if value := normalize_mac(mac):
                macs.setdefault(value, set()).add(key)
        if serial := device.get("serial"):
            serials.setdefault(serial.casefold(), set()).add(key)
        for dns in device.get("dns", ()):
            if isinstance(dns, str) and dns:
                dns_names.setdefault(dns.casefold().rstrip("."), set()).add(key)
        for value in (*device.get("zabbix_host_ids", ()), *str(device.get("zabbix_host_id") or "").split(",")):
            if hostid := zabbix_id(value.strip()):
                explicit.setdefault(hostid, set()).add(key)

    def add(
        source: str, kind: str, hostid: str | None, device: str | None, *,
        classification: str = "confirmed", interface: str | None = None, timestamp: str | None = None,
        stale: bool = False, related_host_id: str | None = None, **context: Any,
    ) -> None:
        info = collections[source]
        monitored = f"zabbix:host:{hostid}" if hostid else None
        related = f"zabbix:host:{related_host_id}" if related_host_id else monitored
        missing_measurement = kind == "monitoring_metric" and timestamp is None
        freshness = ("unknown" if missing_measurement else "stale" if stale or info["status"] == "failed"
                     else "unknown" if info["status"] == "partial" and timestamp is None else "current")
        rows.setdefault(device, []).append(RelationshipEvidence(
            device or monitored or "zabbix", interface, None, kind, source,
            timestamp if missing_measurement else timestamp or info["last_success_at"],
            freshness, classification, related, None,
            {"layer": "monitoring", **context},
        ))

    matching = {}
    known_hosts = {host["host_id"] for host in snapshot.hosts.data or ()}
    corelight_capabilities: dict[str, set[str]] = {}
    for metric in snapshot.items.data or ():
        if metric["key"].startswith("corelight."):
            declared = corelight_capabilities.setdefault(metric["host_id"], set())
            declared.update(capability for capability, prefix in _CORELIGHT_CAPABILITY_PREFIXES.items()
                            if metric["key"].startswith(prefix))
    interface_metrics = {metric["host_id"] for metric in snapshot.items.data or ()
                         if metric["supported"] and metric["metric"] in {"net.if.in", "net.if.out", "net.if.speed",
                                                                        "net.if.get.in", "net.if.get.out", "net.if.get.speed"}
                         and (metric["if_index"] is not None or metric["interface"])}
    for host in snapshot.hosts.data or ():
        ident = host["host_id"]
        candidates = set(explicit.get(ident, ()))
        classification = "confirmed" if candidates else "inferred"
        kind = (host.get("object_kind") or "").casefold().replace(" ", "_").replace("-", "_")
        if kind == "device":
            kind = "endpoint"
        kind = kind if kind in _DEVICE_OBJECTS | _SERVICE_OBJECTS else "unknown"
        site = (host.get("site") or "").casefold()
        outside = (host.get("scope") or "").casefold() == "out_of_scope"
        reason = _unmapped_reason(host)
        if kind == "unknown" and any(i["use_ip"] and i["ip"] and
                                     ip_address(i["ip"]).is_loopback for i in host["interfaces"]) and reason == "host_reports_no_address":
            kind = "synthetic_check"
        hardware = {key for mac in host["macs"] for key in macs.get(mac, ())}
        hardware.update(key for serial in host.get("serials", ()) for key in serials.get(serial.casefold(), ()))
        if kind == "unknown" and host.get("depends_on") and not host["macs"] and ident not in interface_metrics:
            kind = "service"
        if not candidates and kind in _DEVICE_OBJECTS and not outside:
            candidates.update(hardware)
            for interface in host["interfaces"]:
                if interface["use_ip"] and _physical_address(interface["ip"]):
                    candidates.update(addresses.get(interface["ip"], ()))
                if not interface["use_ip"] and (dns := _host_dns(interface)):
                    candidates.update(dns_names.get(dns, ()))
            if site:
                candidates = {key for key in candidates if site in devices[key].get("sites", ())}
            if host["technical_name"]:
                by_name = dns_names.get(host["technical_name"].casefold().rstrip("."), set())
                if site:
                    by_name = {key for key in by_name if site in devices[key].get("sites", ())}
                if not candidates:
                    candidates.update(by_name)
                elif not hardware and len(candidates) > 1 and len(candidates & by_name) == 1:
                    candidates.intersection_update(by_name)
        device = next(iter(candidates)) if len(candidates) == 1 else None
        if device and kind == "unknown":
            kind = devices[device].get("object_kind") or "unknown"
        disposition = ("matched" if device else "out_of_scope" if outside else "service_object"
                       if kind in _SERVICE_OBJECTS or reason == "host_reports_no_address" and not candidates
                       else "ambiguous" if candidates else "unmatched_device")
        matching[ident] = device
        add(
            "zabbix_hosts", "monitoring_host", ident, device,
            classification=classification if device else "conflicting" if candidates else "unknown",
            candidate_nodes=sorted(candidates)[:8],
            mapping_basis="manual" if explicit.get(ident) and device else "identity" if device else None,
            mapping_reason=None if device else "several_devices_match" if candidates else reason,
            reconciliation=disposition, monitored_object_kind=kind,
            device_sites=sorted(devices[device].get("sites", ())) if device else [],
            **({"corelight_reported_capabilities": sorted(corelight_capabilities[ident])}
               if ident in corelight_capabilities else {}),
            url=f"{config.url}/zabbix.php?" + urlencode({"action": "problem.view", "hostids[0]": ident}), **host,
        )
        for dependency in host.get("depends_on", ()):
            if dependency != ident:
                add("zabbix_hosts", "monitoring_dependency", ident, device, related_host_id=dependency,
                    classification="confirmed" if dependency in known_hosts else "unknown",
                    host_id=ident, dependency_host_id=dependency, site=host.get("site"))
    for problem in snapshot.problems.data or ():
        trigger_id, event_id = problem["trigger_id"], problem["event_id"]
        impacted = (snapshot.triggers.data or {}).get(trigger_id, []) or [None]
        for ident in impacted:
            trigger_status = collections.get("zabbix_triggers", {}).get("status")
            add(
                "zabbix_problems", "monitoring_problem", ident, matching.get(ident), timestamp=problem["started_at"],
                stale=snapshot.problem_cursor is not None and event_id not in snapshot.problem_rows,
                classification="confirmed" if ident and trigger_status != "failed" else "unknown",
                trigger_mapping_freshness=trigger_status if ident else "unresolved",
                url=f"{config.url}/tr_events.php?" + urlencode({"triggerid": trigger_id, "eventid": event_id}), **problem,
            )
    for event in snapshot.events.data or ():
        for ident in event["host_ids"] or (snapshot.triggers.data or {}).get(event["trigger_id"], ()) or [None]:
            add("zabbix_events", "monitoring_event", ident, matching.get(ident), timestamp=event["started_at"],
                classification="confirmed" if ident else "unknown",
                url=f"{config.url}/tr_events.php?" + urlencode({"triggerid": event["trigger_id"], "eventid": event["event_id"]}),
                **event)
    for zmap in snapshot.maps.data or ():
        add("zabbix_maps", "monitoring_map", None, None,
            url=f"{config.url}/zabbix.php?" + urlencode({"action": "map.view", "sysmapid": zmap["map_id"]}), **zmap)
    speeds = {
        (m["host_id"], m["if_index"] or m["interface"]): m
        for m in snapshot.items.data or ()
        if m["metric"] == "net.if.speed" and m["supported"] and m["units"] == "bps"
        and m["interface"] and m["value"] and m["value"] > 0 and m["sample_at"]
    }
    stream_evidence = {
        (m["host_id"], m["key"]): m for m in snapshot.items.data or ()
        if m["key"].startswith(("corelight.source.", "corelight.publication.", "corelight.export.probe_state["))
        and m["supported"] and m["sample_at"]
    }
    boot_times = {
        m["host_id"]: m["value"] for m in snapshot.items.data or ()
        if m["key"] == "corelight.boot.started_at" and m["supported"] and m["value"] is not None
    }
    intervals = {**snapshot.master_cadences,
                 **{m["item_id"]: m["sampling_interval_s"] for m in snapshot.items.data or () if m.get("sampling_interval_s")}}
    inventory = PhysicalEndpoints(devices)
    for metric in snapshot.items.data or ():
        ident = metric["host_id"]
        device = matching.get(ident)
        interface = basis = None
        interface_state = "unresolved" if metric["interface"] else None
        if device:
            labels = _interface_names(metric)
            mapping = devices[device].get("interface_map") or {}
            mapped = {mapping[label.casefold()] for label in (metric["interface"], *labels)
                      if label and label.casefold() in mapping}
            references = [(value, "manual") for value in sorted(mapped)] if mapped else [
                (f"if-index:{metric['if_index']}" if metric["if_index"] is not None else None, "if_index"),
                *((label, "name") for label in labels or (metric["interface"],)),
            ]
            claims = {}
            ambiguous = len(mapped) > 1
            for reference, method in references:
                reported, state = inventory.interface(device, reference)
                if state == "resolved":
                    claims.setdefault(reported, method)
                ambiguous |= state == "ambiguous"
            if ambiguous or len(claims) > 1:
                interface_state = "ambiguous"
            elif claims:
                interface, basis = next(iter(claims.items()))
                interface_state = "resolved"
        stamp = metric["sample_at"]
        cadence = metric.get("sampling_interval_s") or intervals.get(metric.get("master_item_id"))
        points = (snapshot.history.data or {}).get(metric["item_id"])
        observed_cadence = None
        if not cadence and points and len(points) >= 3:
            intervals_seen = sorted({t for t, _value in points})
            gaps = sorted(b - a for a, b in zip(intervals_seen, intervals_seen[1:]))
            if gaps:
                observed_cadence = gaps[len(gaps) // 2]
                cadence = observed_cadence
        threshold = max(300, config.interval * 3, (cadence or 0) * 2 + config.interval)
        stale = bool(stamp and (now - datetime.fromisoformat(stamp)).total_seconds() > threshold)
        stream_state = publication_state = inspection_state = measurement_at = None
        stream_match = _CORELIGHT_LIVE_METRIC.match(metric["key"])
        stream = stream_match[1] if stream_match else None
        if metric["key"] == "corelight.export_error_at":
            stream = "reporter"
            if metric["value"] is not None:
                event_age = now.timestamp() - metric["value"]
                stale = stale or not -30 <= event_age <= 1800 or metric["value"] < boot_times.get(ident, 0)
        if stamp and stream and not metric["key"].endswith("_sample_age_s"):
            state = stream_evidence.get((ident, f"corelight.source.{stream}.state"), {})
            publication = stream_evidence.get((ident, f"corelight.publication.{stream}.state"), {})
            inspection = stream_evidence.get((ident, f"corelight.source.{stream}.inspection"), {})
            event = stream_evidence.get((ident, f"corelight.source.{stream}.event_at"), {})
            if state.get("sample_at", "") >= stamp:
                stream_state = _CORELIGHT_SOURCE_STATE.get(state.get("value"))
                stale = stale or stream_state not in (None, "fresh")
            if publication.get("sample_at", "") >= stamp:
                publication_state = publication.get("status_value")
            if inspection.get("sample_at", "") >= stamp:
                inspection_state = inspection.get("status_value")
            # Only attach event time from the same dependent update or a later
            # observation that explicitly reports older source data.
            event_time = event.get("value")
            if event_time and (event.get("sample_at") == stamp or stream_state not in (None, "fresh")):
                measurement_at = _timestamp(event_time)
                stale = stale or event_time < boot_times.get(ident, 0) or event_time > now.timestamp() + 30
        epoch = datetime.fromisoformat(stamp).timestamp() if stamp else None
        preboot = epoch is not None and epoch < boot_times.get(ident, 0)
        future = epoch is not None and epoch > now.timestamp() + 30
        stale = stale or preboot or future
        context = {key: value for key, value in metric.items() if key not in ("interface", "value_type")}
        if metric["key"].startswith("corelight.export.last_received[") and metric["value"] is not None:
            receipt_age = now.timestamp() - metric["value"]
            context["receipt_age_s"] = max(0, int(receipt_age))
            receipt_limit = max(900, threshold)
            probe = stream_evidence.get((ident, metric["key"].replace(".last_received[", ".probe_state[")), {})
            probe_state = probe.get("status_value") if probe and probe["sample_at"] >= stamp else None
            context.update(receipt_freshness_limit_s=receipt_limit, receiver_probe_state=probe_state)
            stale = stale or not -30 <= receipt_age <= receipt_limit or probe_state not in (None, "fresh")
        label = _interface_names(metric)
        context.update(sampling_interval_s=cadence, interface_resolution=interface_state,
                       interface_basis=basis if interface else None, interface_label=label[0] if label else None,
                       interface_alias=label[1] if len(label) > 1 else None,
                       category="application" if metric["key"].startswith("corelight.") else "operational",
                       source_state=stream_state, publication_state=publication_state, inspection_state=inspection_state,
                       measurement_at=measurement_at,
                       cadence_basis="observed_history" if observed_cadence else "configuration" if cadence else "unknown",
                       freshness_limit_s=threshold,
                       sample_state="unsupported" if metric["supported"] is False else "not_yet_collected" if not stamp else
                       "pre_reboot" if preboot else "clock_mismatch" if future else
                       (stream_state if stream_state != "fresh" else None) or ("stale" if stale else None)
                       or metric["status_value"] or ("unavailable" if metric["value"] is None else "fresh"))
        if metric["interface"]:
            context.update(_interface_measurement(metric))
        if points:
            context["history"] = points
        if usage := _usage(metric):
            context["usage"] = usage
            context.update({name: value for name, value in snapshot.baselines.get(metric["item_id"], {}).items()
                            if name != "checked" and value is not None})
        if (metric["metric"] in ("net.if.in", "net.if.out") and metric["units"] == "bps" and stamp and not stale
                and metric["supported"] and collections["zabbix_items"]["status"] != "failed"):
            speed = speeds.get((ident, metric["if_index"] or metric["interface"]))
            if speed and metric["value"] is not None and 0 <= metric["value"] <= speed["value"]:
                speed_at = datetime.fromisoformat(speed["sample_at"])
                speed_limit = max(300, config.interval * 3, (speed["sampling_interval_s"] or 0) * 2 + config.interval)
                sample_skew = abs((datetime.fromisoformat(stamp) - speed_at).total_seconds())
                if -30 <= (now - speed_at).total_seconds() <= speed_limit and sample_skew <= max(300, config.interval * 3):
                    context["utilization_pct"] = round(100 * metric["value"] / speed["value"], 2)
        add(
            "zabbix_items", "monitoring_metric", ident, device, interface=interface,
            timestamp=stamp, stale=stale, classification="confirmed" if stamp and metric["supported"] else "unknown",
            reported_interface=metric["interface"], **context,
        )
    return rows, collections
