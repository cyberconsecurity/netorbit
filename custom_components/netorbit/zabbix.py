"""Read-only Zabbix 8 monitoring inventory and evidence."""

from __future__ import annotations

import asyncio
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
from .topology import ObservationSnapshot, RelationshipEvidence

MIN_POLL_SECONDS = 30
DEFAULT_POLL_SECONDS = 60
MAX_POLL_SECONDS = 3600
MAX_HOSTS = 512
MAX_PROBLEMS = 256
MAX_ITEMS = 2048
_API_METHODS = frozenset({"host.get", "problem.get", "item.get", "trigger.get"})
_METRIC_PREFIXES = ("net.if.", "icmpping", "system.uptime", "system.cpu.util", "vm.memory.size", "corelight.")
_INTERFACE_INDEX = re.compile(r"^if[A-Za-z]+\.([0-9]{1,10})$")
_CORELIGHT_LIVE_METRIC = re.compile(r"^corelight\.(peer_loss|zeek|loss|suricata|bridge)_")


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
        if response.status != 200:
            return None
        reply = await bounded_json(response)
        if isinstance(reply, dict) and reply.get("id") == 1 and reply.get("jsonrpc") == "2.0" and "error" not in reply:
            return reply.get("result")
        return None


@dataclass
class ZabbixSnapshot:
    hosts: ObservationSnapshot[list[dict[str, Any]]] = field(default_factory=ObservationSnapshot)
    problems: ObservationSnapshot[list[dict[str, Any]]] = field(default_factory=ObservationSnapshot)
    items: ObservationSnapshot[list[dict[str, Any]]] = field(default_factory=ObservationSnapshot)
    triggers: ObservationSnapshot[dict[str, list[str]]] = field(default_factory=ObservationSnapshot)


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
    except (TypeError, ValueError, OverflowError):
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
    reported = raw.get("interfaces")
    for interface in reported[:64] if isinstance(reported, list) else ():
        if not isinstance(interface, dict) or not (ident := zabbix_id(interface.get("interfaceid"))):
            continue
        interfaces.append({
            "id": ident, "ip": _ip(interface.get("ip")), "dns": _text(interface.get("dns")),
            "use_ip": str(interface.get("useip")) == "1", "type": str(interface.get("type")),
            "availability": {"0": "unknown", "1": "available", "2": "unavailable"}.get(str(interface.get("available")), "unknown"),
        })
    return {
        "host_id": key, "technical_name": _text(raw.get("host")), "name": _text(raw.get("name")),
        "monitoring_enabled": {"0": True, "1": False}.get(str(raw.get("status"))),
        "macs": macs, "interfaces": interfaces,
    }


def _problem(raw: dict) -> dict[str, Any] | None:
    event, trigger = zabbix_id(raw.get("eventid")), zabbix_id(raw.get("objectid"))
    if not event or not trigger:
        return None
    severity = str(raw.get("severity"))
    return {
        "event_id": event, "trigger_id": trigger, "name": _text(raw.get("name")),
        "severity": int(severity) if severity in "012345" and len(severity) == 1 else None,
        "started_at": _timestamp(raw.get("clock")), "acknowledged": str(raw.get("acknowledged")) == "1",
        "suppressed": str(raw.get("suppressed")) == "1",
    }


def _metric(raw: dict) -> dict[str, Any] | None:
    host, item = zabbix_id(raw.get("hostid")), zabbix_id(raw.get("itemid"))
    key = _text(raw.get("key_"))
    if not host or not item or not key or key == "corelight.stats" or not key.startswith(_METRIC_PREFIXES):
        return None
    name, _, parameter = key.partition("[")
    interface = parameter.split(",", 1)[0].removesuffix("]").strip('"') if name.startswith("net.if.") else None
    if_index = _INTERFACE_INDEX.fullmatch(interface) if interface else None
    stamp = _timestamp(raw.get("lastclock"))
    sample = None
    value = raw.get("lastvalue")
    if stamp and isinstance(value, (str, int, float)) and len(str(value)) < 48:
        try:
            sample = int(value) if str(raw.get("value_type")) == "3" else float(value)
        except (ValueError, OverflowError):
            pass
        if sample is not None and not math.isfinite(sample):
            sample = None
    return {
        "host_id": host, "item_id": item, "key": key, "metric": name, "name": _text(raw.get("name")),
        "interface": interface, "if_index": int(if_index[1]) if if_index else None, "units": _text(raw.get("units")),
        "value": sample, "sample_at": stamp, "supported": {"0": True, "1": False}.get(str(raw.get("state"))),
    }


def _read_rows(raw: Any, limit: int, parser: Callable) -> tuple[list[dict] | None, bool]:
    if not isinstance(raw, list):
        return None, False
    parsed = [value for row in raw[:limit] if isinstance(row, dict) and (value := parser(row)) is not None]
    if raw and not parsed:
        return None, False
    return parsed, len(parsed) != len(raw)


async def collect_zabbix(
    get: Callable[[str, dict], Awaitable[Any]], previous: ZabbixSnapshot, now: str,
) -> ZabbixSnapshot:
    async def read(method: str, params: dict) -> Any:
        try:
            return await get(method, params)
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
            return None

    host_raw, problem_raw = await asyncio.gather(
        read("host.get", {
            "output": ["hostid", "host", "name", "status"],
            "selectInterfaces": ["interfaceid", "ip", "dns", "useip", "type", "available"],
            "selectInventory": ["macaddress_a", "macaddress_b"], "sortfield": "hostid", "limit": MAX_HOSTS + 1,
        }),
        read("problem.get", {
            "output": ["eventid", "objectid", "name", "severity", "clock", "acknowledged", "suppressed"],
            "object": 0, "source": 0, "sortfield": "eventid", "sortorder": "DESC", "limit": MAX_PROBLEMS + 1,
        }),
    )
    hosts, partial_hosts = _read_rows(host_raw, MAX_HOSTS, _host)
    problems, partial_problems = _read_rows(problem_raw, MAX_PROBLEMS, _problem)
    host_ids = [host["host_id"] for host in (hosts if hosts is not None else previous.hosts.data or ())]
    trigger_ids = sorted({p["trigger_id"] for p in (problems if problems is not None else previous.problems.data or ())})

    async def items():
        if not host_ids:
            return [] if hosts is not None else None
        return await read("item.get", {
            "hostids": host_ids, "monitored": True, "filter": {"value_type": [0, 3]},
            "search": {"key_": _METRIC_PREFIXES}, "searchByAny": True, "startSearch": True,
            "output": ["itemid", "hostid", "key_", "name", "units", "lastclock", "lastvalue", "value_type", "state"],
            "sortfield": "itemid", "limit": MAX_ITEMS + 1,
        })

    async def triggers():
        if not trigger_ids:
            return [] if problems is not None else None
        return await read("trigger.get", {"triggerids": trigger_ids, "output": ["triggerid"], "selectHosts": ["hostid"]})

    item_raw, trigger_raw = await asyncio.gather(items(), triggers())
    metrics, partial_items = _read_rows(item_raw, MAX_ITEMS, _metric)
    dependencies = None
    if isinstance(trigger_raw, list):
        dependencies = {
            trigger_id: [hostid for h in row.get("hosts", ()) if isinstance(h, dict) and (hostid := zabbix_id(h.get("hostid")))]
            for row in trigger_raw[:MAX_PROBLEMS] if isinstance(row, dict) and (trigger_id := zabbix_id(row.get("triggerid")))
            and isinstance(row.get("hosts"), list)
        }
    return ZabbixSnapshot(
        previous.hosts.with_result(hosts, now, partial=partial_hosts),
        previous.problems.with_result(problems, now, partial=partial_problems),
        previous.items.with_result(metrics, now, partial=partial_items or partial_hosts),
        previous.triggers.with_result(
            dependencies, now, partial=dependencies is not None and bool(set(trigger_ids) - dependencies.keys()),
        ),
    )


def zabbix_evidence(
    config: ZabbixConnection, snapshot: ZabbixSnapshot, devices: dict[str, dict[str, Any]], now: datetime,
) -> tuple[dict[str | None, list[RelationshipEvidence]], dict[str, dict]]:
    """Keep monitoring records available when identity correlation is missing or ambiguous."""
    snapshots = {
        "zabbix_hosts": snapshot.hosts, "zabbix_problems": snapshot.problems,
        "zabbix_items": snapshot.items, "zabbix_triggers": snapshot.triggers,
    }
    collections = {key: asdict(value.status) for key, value in snapshots.items() if value.status}
    rows: dict[str | None, list[RelationshipEvidence]] = {}
    addresses: dict[str, set[str]] = {}
    macs: dict[str, set[str]] = {}
    dns_names: dict[str, set[str]] = {}
    explicit: dict[str, set[str]] = {}
    for key, device in devices.items():
        if address := _ip(device.get("ip")):
            addresses.setdefault(address, set()).add(key)
        if mac := normalize_mac(device.get("mac")):
            macs.setdefault(mac, set()).add(key)
        for dns in device.get("dns", ()):
            if isinstance(dns, str) and dns:
                dns_names.setdefault(dns.casefold().rstrip("."), set()).add(key)
        if hostid := zabbix_id(device.get("zabbix_host_id")):
            explicit.setdefault(hostid, set()).add(key)

    def add(
        source: str, kind: str, hostid: str | None, device: str | None, *,
        classification: str = "confirmed", interface: str | None = None, timestamp: str | None = None,
        stale: bool = False, **context: Any,
    ) -> None:
        info = collections[source]
        monitored = f"zabbix:host:{hostid}" if hostid else None
        rows.setdefault(device, []).append(RelationshipEvidence(
            device or monitored or "zabbix", interface, None, kind, source, timestamp or info["last_success_at"],
            "stale" if stale or info["status"] == "failed" else "current", classification, monitored, None,
            {"layer": "monitoring", **context},
        ))

    matching = {}
    for host in snapshot.hosts.data or ():
        ident = host["host_id"]
        candidates = set(explicit.get(ident, ()))
        classification = "confirmed" if candidates else "inferred"
        if not candidates:
            for mac in host["macs"]:
                candidates.update(macs.get(mac, ()))
            for interface in host["interfaces"]:
                if interface["use_ip"] and interface["ip"]:
                    candidates.update(addresses.get(interface["ip"], ()))
                if not interface["use_ip"] and interface["dns"]:
                    candidates.update(dns_names.get(interface["dns"].casefold().rstrip("."), ()))
            if not candidates and host["technical_name"]:
                candidates.update(dns_names.get(host["technical_name"].casefold().rstrip("."), ()))
        device = next(iter(candidates)) if len(candidates) == 1 else None
        matching[ident] = device
        add(
            "zabbix_hosts", "monitoring_host", ident, device,
            classification=classification if device else "conflicting" if candidates else "unknown",
            candidate_nodes=sorted(candidates),
            url=f"{config.url}/zabbix.php?" + urlencode({"action": "problem.view", "hostids[0]": ident}), **host,
        )
    for problem in snapshot.problems.data or ():
        trigger_id, event_id = problem["trigger_id"], problem["event_id"]
        impacted = (snapshot.triggers.data or {}).get(trigger_id, []) or [None]
        for ident in impacted:
            add(
                "zabbix_problems", "monitoring_problem", ident, matching.get(ident), timestamp=problem["started_at"],
                trigger_mapping_freshness=collections["zabbix_triggers"]["status"],
                url=f"{config.url}/tr_events.php?" + urlencode({"triggerid": trigger_id, "eventid": event_id}), **problem,
            )
    speeds = {
        (m["host_id"], m["if_index"] or m["interface"]): m
        for m in snapshot.items.data or ()
        if m["metric"] == "net.if.speed" and m["supported"] and m["units"] == "bps"
        and m["interface"] and m["value"] and m["value"] > 0 and m["sample_at"]
    }
    corelight_states = {
        (m["host_id"], m["key"]): m for m in snapshot.items.data or ()
        if m["key"].startswith("corelight.source.") and m["key"].endswith(".state")
        and m["supported"] and m["sample_at"] and m["value"] is not None
    }
    for metric in snapshot.items.data or ():
        ident = metric["host_id"]
        device = matching.get(ident)
        interface = None
        if device:
            names = [
                i for i in devices[device].get("interfaces", ())
                if (metric["if_index"] is not None and i.get("if_index") == metric["if_index"])
                or (metric["if_index"] is None and metric["interface"] is not None and i.get("name") == metric["interface"])
            ]
            if len(names) == 1:
                interface = names[0].get("name")
        stamp = metric["sample_at"]
        stale = bool(stamp and (now - datetime.fromisoformat(stamp)).total_seconds() > max(300, config.interval * 3))
        if stamp and not metric["key"].endswith("_sample_age_s") and (
            stream := _CORELIGHT_LIVE_METRIC.match(metric["key"])
        ):
            state = corelight_states.get((ident, f"corelight.source.{stream[1]}.state"))
            if state and state["sample_at"] >= stamp and (state["value"] != 1 or state["sample_at"] > stamp):
                stale = True
        context = {key: value for key, value in metric.items() if key not in ("interface",)}
        if metric["metric"] in ("net.if.in", "net.if.out") and metric["units"] == "bps" and stamp and not stale:
            speed = speeds.get((ident, metric["if_index"] or metric["interface"]))
            if speed and metric["value"] is not None and 0 <= metric["value"] <= speed["value"]:
                sample_skew = abs((datetime.fromisoformat(stamp) - datetime.fromisoformat(speed["sample_at"])).total_seconds())
                if sample_skew <= max(300, config.interval * 3):
                    context["utilization_pct"] = round(100 * metric["value"] / speed["value"], 2)
        add(
            "zabbix_items", "monitoring_metric", ident, device, interface=interface,
            timestamp=stamp, stale=stale, classification="confirmed" if stamp and metric["supported"] else "unknown",
            reported_interface=metric["interface"], **context,
        )
    return rows, collections
