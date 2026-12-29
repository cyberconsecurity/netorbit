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
SESSION_WINDOW = 30
_CLOSED = {"completed", "merged", "ignored", "false positive"}
_ADMIN_CATEGORIES = {"configuration", "configuration_change", "configuration change",
                     "administrative_change", "administrative change"}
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
        direction = alert.get("reported_direction")
        out.append({
            "provider": "utmstack", "source": "utmstack_alerts", "record_id": alert["id"], "name": alert["name"],
            "reason": alert["reason"] or " · ".join(v for v in (alert["category"], alert["technique"]) if v) or None,
            "category_name": alert["category"], "technique": alert["technique"],
            "severity_label": alert["severity"], "severity_rank": {"low": 1, "medium": 2, "high": 3}.get(alert["severity"], 0),
            "workflow_status": alert["status"], "disposition": alert.get("traffic_disposition"),
            **{field: alert.get(field) for field in ("event_severity", "rule_title", "signature", "action",
                "action_result", "authentication_result", "service", "event_at", "flow_basis", "original_severity",
                "event_message", "subject", "session_id", "flow_id", "nat_original", "reported_direction")},
            "event_role": "administrative_change" if {
                (alert.get(field) or "").casefold() for field in ("event_category", "event_type", "category")
            } & _ADMIN_CATEGORIES else "detection",
            "active": not false_positive and status not in _CLOSED,
            "started_at": alert["started_at"], "updated_at": alert["updated_at"], "repeats": alert["repeats"],
            "source_ip": source["ip"], "source_host": source["host"], "source_mac": source["mac"], "source_port": source["port"],
            "destination_ip": target["ip"], "destination_host": target["host"], "destination_mac": target["mac"],
            "destination_port": target["port"], "protocol": alert["protocol"],
            "direction": direction.casefold() if direction else _direction(source["ip"], target["ip"]),
            "direction_basis": "reported" if direction else "address_scope", "provider_version": alert.get("version"),
            "reported_by": alert.get("sensor") or " · ".join(v for v in (alert["data_type"], alert["data_source"]) if v) or None,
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
        if context.get("category") not in ("security", "administrative_change") or not (current or
                row["relationship_type"] == "monitoring_event" and context.get("event_value") == "problem"):
            continue
        if context["event_id"] in out or is_filtering(context.get("name")):
            continue
        flow, severity = context.get("detection") or {}, context.get("severity")
        event_at, session_at = _at(context.get("started_at")), _at(flow.get("session_at"))
        has_session = bool(flow.get("session_id") and event_at is not None and session_at is not None
                           and abs(event_at - session_at) <= SESSION_WINDOW)
        out[context["event_id"]] = {
            "provider": "zabbix", "source": "zabbix_problems", "record_id": context["event_id"],
            "name": flow.get("signature") or context.get("name") or "Tagged security event", "reason": context.get("name"),
            "rule_title": context.get("name"),
            "event_role": "administrative_change" if context["category"] == "administrative_change" else "detection",
            "original_severity": severity,
            "event_at": context.get("started_at"),
            "flow_basis": "last_event" if has_session else None,
            "nat_original": {side: {"ip": flow.get(f"original_{side}_ip"), "port": flow.get(f"original_{side}_port")}
                             for side in ("source", "destination")} if has_session else {},
            **{field: flow.get(field) for field in ("signature", "action", "action_result", "event_severity",
                "authentication_result", "session_id", "flow_id", "session_at")},
            "reported_direction": flow.get("direction"),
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
            "reported_by": "Zabbix", "monitoring_object": row.get("remote_device"), "url": context.get("url"),
            "reporting_device": row["local_device"],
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
            if ((first["source_ip"], first["destination_ip"]) != pair or first["active"] != record["active"]
                    or first.get("event_role", "detection") != record.get("event_role", "detection")):
                continue
            ports = {row["destination_port"] for row in (first, record)} - {None}
            source_ports = {row.get("source_port") for row in (first, record)} - {None}
            other = _at(first["started_at"])
            near = when is not None and other is not None and abs(when - other) <= CORROBORATION_WINDOW
            same_name = first["name"].casefold() == record["name"].casefold()
            protocols = {row["protocol"].casefold() for row in (first, record) if row.get("protocol")}
            if near and len(ports) < 2 and len(source_ports) < 2 and len(protocols) < 2 and same_name and first["provider"] != record["provider"]:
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
    nat_boundaries: set[str] | None = None,
    wan_addresses: dict[str, set[str]] | None = None,
    address_since: dict[tuple[str, str], float] | None = None,
) -> tuple[list[RelationshipEvidence], bool]:
    """Evidence rows for grouped detections. `endpoints` maps current IPs and MACs to map nodes."""
    def address_owners(address: str | None, observed: str | None) -> set[str]:
        owners = endpoints.get(address, set())
        if not address_since:
            return owners
        when = _at(observed)
        return {key for key in owners if (address, key) not in address_since
                or when is not None and when >= address_since[address, key]}

    def locate(record: dict, side: str) -> tuple[str | None, str | None]:
        mac = endpoints.get(record[f"{side}_mac"] or "", set())
        addresses = address_owners(record[f"{side}_ip"], record.get("event_at") or record.get("started_at"))
        if mac and addresses and not (mac & addresses):
            return None, "Conflicting address and MAC"
        if len(mac & addresses) == 1:
            return next(iter(mac & addresses)), "Matching MAC and IP address"
        for matches, basis in ((mac, "reported MAC"), (addresses, "current IP address")):
            if len(matches) == 1:
                return next(iter(matches)), basis
        return None, "Ambiguous endpoint" if mac or addresses else None

    def attribution(record: dict, side: str) -> dict:
        address = record.get(f"{side}_ip")
        owners = address_owners(address, record.get("event_at") or record.get("started_at"))
        owner = next(iter(owners)) if len(owners) == 1 else None
        node, basis = locate(record, side)
        gateway_owned_source = side == "source" and record.get("flow_basis") != "host_local"
        boundaries = (wan_addresses or {}).get(address, set()) | (
            owners & (nat_boundaries or set()) if address and (gateway_owned_source or ip_address(address).is_global) else set()
        )
        boundary = next(iter(boundaries)) if len(boundaries) == 1 else None
        original = (record.get("nat_original") or {}).get(side, {})
        original_node = None
        matched = False
        # Embedded translation evidence shares the event timestamp and the observed flow.
        # An alert summary, or a timestamp without both ports and protocol, is insufficient.
        if record.get("freshness") != "stale" and record.get("flow_basis") == "last_event" and _at(record.get("event_at")) is not None and (
            all(record.get(field) for field in ("source_ip", "destination_ip", "source_port", "destination_port", "protocol"))
            and original.get("ip") and original.get("port")
            and (original["ip"], original["port"]) != (address, record.get(f"{side}_port"))
        ):
            matched = True
            original_node, _ = locate({f"{side}_ip": original["ip"], f"{side}_mac": original.get("mac"),
                                       "event_at": record["event_at"]}, side)
            node, basis = original_node, "Original endpoint reported in the same flow event"
        elif boundaries:
            node, basis = None, "Unresolved attribution at the NAT boundary"
        return {
            f"{side}_node": node, f"{side}_match": basis, f"{side}_address_owner": owner,
            f"{side}_nat_boundary": boundary, f"{side}_original_node": original_node,
            f"{side}_original_ip": original.get("ip") if matched else None,
            f"{side}_original_port": original.get("port") if matched else None,
        }

    administrative_context = administrative_context or {}
    rows = []
    # The limit drops from the end: open ones stay before closed ones, then the more severe, then the newer.
    groups = sorted(corroborate(records), key=lambda group: (
        not group[0]["active"], -group[0]["severity_rank"], -(_at(group[0]["started_at"]) or 0)))
    for group in groups[:MAX_DETECTIONS]:
        lead = group[0]
        parties = {**attribution(lead, "source"), **attribution(lead, "destination")}
        source, target = parties["source_node"], parties["destination_node"]
        source_scope = "internal" if source else _scope(lead.get("source_ip"))
        target_scope = "internal" if target else _scope(lead.get("destination_ip"))
        direction = "host_local" if lead.get("flow_basis") == "host_local" else lead.get("direction") if lead.get("direction_basis") == "reported" else {
            ("external", "internal"): "inbound", ("internal", "external"): "outbound", ("internal", "internal"): "internal",
        }.get((source_scope, target_scope))
        stale = any(row.get("freshness") == "stale" for row in group) or statuses.get(lead["source"], {}).get("status") == "failed"
        times = sorted(row["started_at"] for row in group if row["started_at"])
        disposition = (lead.get("disposition") or "").casefold()
        normalized_disposition = ("allowed" if disposition in {"accept", "accepted", "allow", "allowed"} else "denied"
                                  if disposition in {"denied", "deny", "blocked", "block", "dropped", "drop", "reject", "rejected"} else None)
        auth = (lead.get("authentication_result") or "").casefold()
        normalized_auth = ("success" if auth in {"success", "succeeded", "successful"} else "failure"
                           if auth in {"failure", "failed", "unsuccessful"} else None)
        rows.append(RelationshipEvidence(
            source or target or f"detection:{lead['provider']}:{lead['record_id']}", None, None, "security_detection", lead["source"],
            lead["started_at"], "stale" if stale else "current", "confirmed", target if source else None, None,
            {
                "layer": "security", **{key: value for key, value in lead.items() if key != "source"},
                "first_seen": times[0] if times else None, "last_seen": times[-1] if times else None,
                **parties,
                "source_scope": source_scope, "destination_scope": target_scope, "direction": direction,
                "normalized_disposition": normalized_disposition, "normalized_authentication_result": normalized_auth,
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
