"""Security detections, kept apart from control health and from operational monitoring. Pure Python."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from ipaddress import ip_address
import re
from typing import Any

from .logic import normalize_mac
from .topology import RelationshipEvidence

MAX_DETECTIONS = 200
CORROBORATION_WINDOW = 900
_CLOSED = {"completed", "merged", "ignored", "false positive"}
# Ad and tracker filtering is an ordinary DNS policy result, not a threat.
_FILTERING = re.compile(r"\b(ad[- ]?block\w*|ad[- ]?guard|pi-?hole|advertis\w*|tracker (?:domain|block)\w*)\b", re.I)


def _scope(address: str | None) -> str | None:
    if not address:
        return None
    value = ip_address(address)
    return "internal" if value.is_private or value.is_link_local else "external"


def _direction(source: str | None, destination: str | None) -> str | None:
    scopes = _scope(source), _scope(destination)
    return {
        ("external", "internal"): "inbound", ("internal", "external"): "outbound", ("internal", "internal"): "internal",
    }.get(scopes)


def is_filtering(*values: str | None) -> bool:
    return any(value and _FILTERING.search(value) for value in values)


def utmstack_detections(alerts: Iterable[dict]) -> list[dict[str, Any]]:
    out = []
    for alert in alerts:
        if is_filtering(alert["name"], alert["category"], alert["data_type"]):
            continue
        status = (alert["status"] or "").casefold()
        false_positive = status == "false positive" or any(tag.casefold() == "false positive" for tag in alert["tags"])
        source, target = alert["adversary"], alert["target"]
        out.append({
            "provider": "utmstack", "source": "utmstack_alerts", "record_id": alert["id"], "name": alert["name"],
            "reason": alert["reason"] or " · ".join(v for v in (alert["category"], alert["technique"]) if v) or None,
            "category_name": alert["category"], "technique": alert["technique"],
            "severity_label": alert["severity"], "severity_rank": {"low": 1, "medium": 2, "high": 3}.get(alert["severity"], 0),
            "workflow_status": alert["status"], "disposition": alert.get("traffic_disposition"),
            **{field: alert.get(field) for field in ("event_severity", "rule_title", "signature", "action",
                                                    "action_result", "authentication_result", "service", "event_at", "flow_basis")},
            "active": not false_positive and status not in _CLOSED,
            "started_at": alert["started_at"], "updated_at": alert["updated_at"], "repeats": alert["repeats"],
            "source_ip": source["ip"], "source_host": source["host"], "source_mac": source["mac"], "source_port": source["port"],
            "destination_ip": target["ip"], "destination_host": target["host"], "destination_mac": target["mac"],
            "destination_port": target["port"], "protocol": alert["protocol"],
            "direction": _direction(source["ip"], target["ip"]), "direction_basis": "address_scope", "provider_version": alert.get("version"),
            "reported_by": " · ".join(v for v in (alert["data_type"], alert["data_source"]) if v) or None,
            "freshness": alert.get("freshness", "current"),
        })
    return out


def zabbix_detections(rows: Iterable[dict]) -> list[dict[str, Any]]:
    """Zabbix problems count only when their own tags name a threat, intrusion or malware detection."""
    labels = ["not classified", "information", "warning", "average", "high", "disaster"]
    out = {}
    rows = list(rows)
    # Current problems take precedence when the same event is also in bounded event history.
    rows.sort(key=lambda row: row["relationship_type"] != "monitoring_problem")
    for row in rows:
        context = row["context"]
        current = row["relationship_type"] == "monitoring_problem"
        if context.get("category") != "security" or not (current or
                row["relationship_type"] == "monitoring_event" and context.get("event_value") == "problem"):
            continue
        if context["event_id"] in out or is_filtering(context.get("name")):
            continue
        flow, severity = context.get("detection") or {}, context.get("severity")
        out[context["event_id"]] = {
            "provider": "zabbix", "source": "zabbix_problems", "record_id": context["event_id"],
            "name": flow.get("signature") or context.get("name") or "Tagged security event", "reason": context.get("name"),
            "rule_title": context.get("name"),
            **{field: flow.get(field) for field in ("signature", "action", "action_result", "event_severity")},
            "severity_label": labels[severity] if severity is not None else None,
            "severity_rank": {0: 0, 1: 1, 2: 1, 3: 2, 4: 3, 5: 3}.get(severity, 0),
            "workflow_status": ("Resolved" if context.get("recovery_event_id") else "Suppressed" if current and context.get("suppressed")
                                else "Historical" if not current else "Acknowledged" if context.get("acknowledged") else "Open"),
            "disposition": flow.get("disposition"), "active": current and not context.get("suppressed") and not context.get("recovery_event_id"),
            "started_at": context.get("started_at"), "updated_at": None, "repeats": 0,
            **{name: flow.get(name) for name in ("source_ip", "destination_ip", "source_port", "destination_port", "protocol")},
            "source_host": None, "destination_host": None, "source_mac": None, "destination_mac": None,
            "direction": flow.get("direction") or _direction(flow.get("source_ip"), flow.get("destination_ip")),
            "direction_basis": "reported" if flow.get("direction") else "address_scope",
            "reported_by": "Zabbix", "reporting_device": row["local_device"], "url": context.get("url"),
            "freshness": row["freshness"],
        }
    return list(out.values())


def _at(value: str | None) -> float | None:
    try:
        return datetime.fromisoformat(value).timestamp() if value else None
    except ValueError:
        return None


def corroborate(records: list[dict]) -> list[list[dict]]:
    """Group reports of one detection. Every report stays available inside its group.

    Reports join when they name the same detection and endpoint pair within fifteen minutes.
    """
    groups: list[list[dict]] = []
    ordered = sorted(records, key=lambda row: (-row["severity_rank"], row["started_at"] or "", row["record_id"]))
    used = set()
    for record in ordered:
        identity = record["provider"], record["record_id"]
        if identity in used:
            continue
        used.add(identity)
        home = None
        pair = record["source_ip"], record["destination_ip"]
        when = _at(record["started_at"])
        for group in groups if all(pair) else ():
            first = group[0]
            if (first["source_ip"], first["destination_ip"]) != pair or first["active"] != record["active"]:
                continue
            ports = {row["destination_port"] for row in (first, record)} - {None}
            other = _at(first["started_at"])
            near = when is not None and other is not None and abs(when - other) <= CORROBORATION_WINDOW
            same_name = first["name"].casefold() == record["name"].casefold()
            protocols = {row["protocol"].casefold() for row in (first, record) if row.get("protocol")}
            if near and len(ports) < 2 and len(protocols) < 2 and same_name and first["provider"] != record["provider"]:
                home = group
                break
        if home is None:
            groups.append([record])
        else:
            home.append(record)
    return groups


def virtual_endpoints(rows: Iterable[dict]) -> dict[str, set[str]]:
    """Current addresses and MACs of Proxmox hosts and guests, by node key."""
    found: dict[str, set[str]] = {}
    for row in rows:
        if row["relationship_type"] not in ("virtual_host", "virtual_host_interface", "virtual_interface") or row["freshness"] != "current":
            continue
        context = row["context"]
        addresses = (value.split("/", 1)[0] for value in context.get("addresses") or ())
        for value in (context.get("ip"), normalize_mac(context.get("mac")), *addresses):
            if value:
                found.setdefault(value, set()).add(row["local_device"])
    return found


def detection_evidence(
    records: list[dict], statuses: dict[str, dict], endpoints: dict[str, set[str]],
    administrative_context: dict[str, dict] | None = None,
) -> tuple[list[RelationshipEvidence], bool]:
    """Evidence rows for grouped detections. `endpoints` maps current IPs and MACs to map nodes."""
    def locate(record: dict, side: str) -> tuple[str | None, str | None]:
        mac = endpoints.get(record[f"{side}_mac"] or "", set())
        addresses = endpoints.get(record[f"{side}_ip"] or "", set())
        if mac and addresses and not (mac & addresses):
            return None, "Conflicting address and MAC"
        if len(mac & addresses) == 1:
            return next(iter(mac & addresses)), "Matching MAC and IP address"
        for matches, basis in ((mac, "reported MAC"), (addresses, "current IP address")):
            if len(matches) == 1:
                return next(iter(matches)), basis
        return None, "Ambiguous endpoint" if mac or addresses else None

    administrative_context = administrative_context or {}
    rows = []
    groups = corroborate(records)
    for group in groups[:MAX_DETECTIONS]:
        lead = group[0]
        source, source_basis = locate(lead, "source")
        target, target_basis = locate(lead, "destination")
        source_scope = "internal" if source else _scope(lead.get("source_ip"))
        target_scope = "internal" if target else _scope(lead.get("destination_ip"))
        direction = "host_local" if lead.get("flow_basis") == "host_local" else lead.get("direction") if lead.get("direction_basis") == "reported" else {
            ("external", "internal"): "inbound", ("internal", "external"): "outbound", ("internal", "internal"): "internal",
        }.get((source_scope, target_scope))
        stale = any(row.get("freshness") == "stale" for row in group) or statuses.get(lead["source"], {}).get("status") == "failed"
        times = sorted(row["started_at"] for row in group if row["started_at"])
        rows.append(RelationshipEvidence(
            source or target or f"detection:{lead['provider']}:{lead['record_id']}", None, None, "security_detection", lead["source"],
            lead["started_at"], "stale" if stale else "current", "confirmed", target if source else None, None,
            {
                "layer": "security", **{key: value for key, value in lead.items() if key != "source"},
                "first_seen": times[0] if times else None, "last_seen": times[-1] if times else None,
                "source_node": source, "source_match": source_basis, "destination_node": target, "destination_match": target_basis,
                "source_scope": source_scope, "destination_scope": target_scope, "direction": direction,
                "source_admin_context": administrative_context.get(source),
                "destination_admin_context": administrative_context.get(target),
                "providers": sorted({row["provider"] for row in group}), "report_count": len(group),
                "reports": [{key: row.get(key) for key in (
                    "provider", "record_id", "name", "severity_label", "event_severity", "workflow_status", "disposition",
                    "rule_title", "signature", "action", "action_result", "started_at", "reported_by", "url",
                )} for row in group[:12]],
            },
        ))
    return rows, len(groups) > MAX_DETECTIONS
