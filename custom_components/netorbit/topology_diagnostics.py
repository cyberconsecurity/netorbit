"""Local, read-only observations and possible failure domains."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from .identity import TopologyEndpoints
from .paths import connectivity, downstream

_UNREACHABLE = {"stale", "offline", "gone"}
_PRIORITY = {"high": 0, "warning": 1, "info": 2}


def _recent(value: Any, oldest: datetime) -> bool:
    try:
        when = datetime.fromisoformat(value)
        return when.tzinfo is not None and when >= oldest
    except (TypeError, ValueError):
        return False


def diagnose_topology(
    devices: dict[str, dict], evidence: list[dict], changes: list[dict], now: datetime, *,
    hours: int = 24, limit: int = 50,
) -> dict:
    """Explain recorded conditions without turning possible causes into observations."""
    findings = []
    endpoints = TopologyEndpoints(devices, evidence)
    evidence = [endpoints.project(row) for row in evidence]
    states = connectivity(devices, evidence)
    oldest = now - timedelta(hours=hours)
    recent = [change for change in changes if _recent(change.get("observed_at"), oldest)]
    offline = {
        key for key, device in devices.items()
        if device.get("status") in _UNREACHABLE and not device.get("sleepy") and device.get("kind") != "internet"
    }

    def add(
        code: str, severity: str, device: str, *, finding_type: str = "observation",
        observed_at: str | None = None, potential_dependents: list[str] | None = None, **details: Any,
    ):
        findings.append({
            "code": code, "severity": severity, "device": device, "type": finding_type,
            "observed_at": observed_at, "potential_dependents": (potential_dependents or [])[:50], "details": details,
        })

    active = defaultdict(set)
    metric_problems = defaultdict(list)
    virtual_guests = defaultdict(list)
    unavailable_hosts = {}
    for row in evidence:
        kind, device = row.get("relationship_type"), row.get("local_device")
        c = row.get("context") or {}
        if not device:
            continue
        current = row.get("freshness") == "current"
        when = row.get("observed_at")
        if current and kind in ("protocol_adjacency", "physical_cabling", "mac_reachability"):
            if row.get("local_interface") is not None and row.get("remote_device"):
                active[(device, str(row["local_interface"]))].add(row["remote_device"])
        if row.get("classification") == "conflicting":
            add("conflicting_observations", "warning", device, observed_at=when,
                relationship=kind, interface=row.get("local_interface"), source=row.get("source"), freshness=row.get("freshness"))
        if kind == "visibility_gap":
            add("monitor_visibility_gap", "warning", device,
                finding_type="unknown" if row.get("classification") == "unknown" else "observation",
                observed_at=when, direction=c.get("observed_direction"), description=c.get("detail"))
        if kind == "monitoring_problem":
            severity = c.get("severity") or 0
            add("monitoring_problem", "high" if severity >= 4 and current else "warning", device,
                observed_at=when, event_id=c.get("event_id"), event_severity=severity,
                freshness=row.get("freshness"), title=c.get("name"), source=row.get("source"), category=c.get("category", "operational"))
            if current and not c.get("suppressed"):
                metric_problems[device].append(c.get("event_id"))
        if kind == "monitoring_metric" and current and (c.get("utilization_pct") or 0) >= 90:
            add("high_reported_utilization", "warning", device, observed_at=when, interface=row.get("local_interface"),
                utilization_pct=c["utilization_pct"], source=row.get("source"))
        if kind == "monitoring_metric" and current and c.get("supported") and (c.get("value") or 0) > 0:
            metric = c.get("metric", "")
            if metric.endswith((".errors", ".discards")):
                add("positive_interface_error_measurement", "info", device, observed_at=when,
                    interface=row.get("local_interface"), metric=metric, value=c["value"], units=c.get("units"), source=row.get("source"))
        if kind == "virtual_host" and current and c.get("status_value") == "offline":
            unavailable_hosts[device] = when
        if kind == "guest_placement" and current and row.get("remote_device") and not c.get("template"):
            virtual_guests[row["remote_device"]].append(device)

    for host, when in unavailable_hosts.items():
        add("virtual_host_reported_offline", "high", host, observed_at=when,
            potential_dependents=sorted(set(virtual_guests[host])))

    port_changes = {
        (c["owner"], c["after"].get("name") or str(c["after"].get("if_index"))): c
        for c in recent if c.get("category") == "interface" and c.get("before") and c.get("after")
        and c["before"].get("oper_status") == 1 and c["after"].get("oper_status") in (2, 6, 7)
    }
    for key, device in devices.items():
        if key in offline:
            add(
                "device_not_recently_seen", "warning", key, observed_at=device.get("last_seen"),
                potential_dependents=downstream(devices, key, 50, evidence=evidence), presence=device.get("status"),
            )
        elif states[key] == "reachable_attachment_unresolved" and device.get("link"):
            add("reachable_attachment_unresolved", "info", key, observed_at=device.get("last_seen"))
        if device.get("kind") == "internet" and device.get("status") == "stale":
            add("upstream_reachability_failed", "warning", key, observed_at=device.get("last_seen"))
        for source, collection in (device.get("collections") or {}).items():
            if collection.get("status") in ("failed", "stale", "partial"):
                add("collector_incomplete", "warning", key, observed_at=collection.get("last_attempt_at"),
                    source=source, state=collection["status"], last_success_at=collection.get("last_success_at"),
                    reasons=collection.get("reasons", ()))
        for interface in device.get("interfaces") or ():
            if interface.get("freshness") != "current":
                continue
            name = interface.get("name") or str(interface.get("if_index"))
            change, associated = port_changes.get((key, name)), sorted(active.get((key, name), ()))
            if interface.get("admin_status") == 1 and interface.get("oper_status") in (2, 6, 7) and (change or associated):
                add("link_reported_down", "high", key, observed_at=interface.get("observed_at"),
                    interface=name, potential_dependents=associated, prior_state="up" if change else None)
            traffic = interface.get("traffic") or {}
            maximum = max(traffic.get("rx_utilization_pct") or 0, traffic.get("tx_utilization_pct") or 0)
            if maximum >= 90:
                add("high_reported_utilization", "warning", key, observed_at=interface.get("observed_at"),
                    interface=name, utilization_pct=maximum, source=interface.get("source"))

    outage_groups = defaultdict(list)
    for key in sorted(offline):
        parent = devices[key].get("link")
        if parent:
            outage_groups[parent].append(key)
    for parent, children in outage_groups.items():
        if parent in offline or len(children) > 1:
            add(
                "possible_upstream_dependency", "high" if parent in offline else "warning", parent,
                finding_type="inference", potential_dependents=children, basis="layout",
                parent_presence=devices.get(parent, {}).get("status"),
                correlated_problem_ids=metric_problems.get(parent, ())[:10],
            )
    change_labels = {"vlan": "vlan_observation_changed", "link": "topology_observation_changed"}
    for change in recent:
        category = change.get("category")
        before, after = change.get("before") or {}, change.get("after") or {}
        if category in change_labels:
            if (before or after).get("relationship_type") in ("monitoring_host", "monitoring_problem"):
                continue
            add(change_labels[category], "info", change["owner"], observed_at=change["observed_at"],
                action=change["action"], previous=before, current=after)
        elif category == "placement" and before.get("host") and after.get("host") and before["host"] != after["host"]:
            add("guest_host_changed", "info", after.get("local_device") or change["owner"], observed_at=change["observed_at"],
                previous_host=before["host"], current_host=after["host"])
        elif category == "wireless" and before.get("remote_device") and after.get("remote_device") and before["remote_device"] != after["remote_device"]:
            add("wireless_ap_changed", "info", change["owner"], observed_at=change["observed_at"],
                previous_ap=before["remote_device"], current_ap=after["remote_device"], transition_time="unknown")

    findings.sort(key=lambda finding: (_PRIORITY[finding["severity"]], finding["code"], finding["device"], finding["observed_at"] or ""))
    return {"findings": findings[:limit], "total": len(findings), "hours": hours}
