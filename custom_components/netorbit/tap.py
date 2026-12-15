"""Manually verified Garland TAP topology and monitor-copy visibility."""

from __future__ import annotations

from collections.abc import Set
from dataclasses import dataclass
from datetime import datetime
import re
from typing import Any

from .topology import RelationshipEvidence, classify_conflicts, verified_cabling

MAX_TAPS = 16
MAX_PORTS = 64
MAX_ROWS = 128


@dataclass(frozen=True)
class Tap:
    id: str
    model: str
    reference: str
    verified_at: str
    network_ports: tuple[str, ...]
    monitor_ports: tuple[str, ...]
    forwarding: tuple[tuple[str, str], ...]
    copies: tuple[tuple[str, str, str], ...]
    cables: tuple[dict[str, Any], ...]
    gaps: tuple[dict[str, str], ...]
    management_device: str | None
    aggregate_ports: tuple[str, ...]


def _text(value: Any, limit: int = 160) -> str:
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value.strip()) > limit:
        raise ValueError("invalid_tap")
    return value.strip()


def _items(value: Any, limit: int = MAX_ROWS) -> list:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("invalid_tap")
    return value


def _ports(value: Any) -> tuple[str, ...]:
    names = tuple(_text(port, 64) for port in _items(value, MAX_PORTS))
    if len(set(names)) != len(names):
        raise ValueError("invalid_tap")
    return names


def _direction(row: Any, ports: tuple[str, ...]) -> tuple[str, str]:
    if not isinstance(row, dict):
        raise ValueError("invalid_tap")
    origin, destination = row.get("from"), row.get("to")
    if origin == destination or origin not in ports or destination not in ports:
        raise ValueError("invalid_tap")
    return origin, destination


def parse_taps(value: Any) -> list[Tap]:
    """Validate typed port roles and keep manual observations scoped to the named model."""
    taps = {}
    for raw in _items(value, MAX_TAPS):
        if not isinstance(raw, dict):
            raise ValueError("invalid_tap")
        key = _text(raw.get("id"), 48)
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", key) or key in taps:
            raise ValueError("invalid_tap")
        model, reference = _text(raw.get("model")), _text(raw.get("reference"), 320)
        when = datetime.fromisoformat(_text(raw.get("verified_at")))
        if when.tzinfo is None:
            raise ValueError("invalid_tap")
        network = _ports(raw.get("network_ports", []))
        monitor = _ports(raw.get("monitor_ports", []))
        if set(network) & set(monitor) or not (network or monitor):
            raise ValueError("invalid_tap")
        forwarding = tuple(dict.fromkeys(_direction(row, network) for row in _items(raw.get("forwarding", []))))
        copies = []
        for row in _items(raw.get("copies", [])):
            origin, destination = _direction(row, network)
            output = row.get("output")
            if output not in monitor:
                raise ValueError("invalid_tap")
            copies.append((origin, destination, output))
        aggregation = _ports(raw.get("aggregate_ports", []))
        if any(port not in monitor for port in aggregation):
            raise ValueError("invalid_tap")
        cables = []
        for row in _items(raw.get("cables", [])):
            records = verified_cabling([row])
            if not records:
                raise ValueError("invalid_tap")
            cable = records[0]
            port = cable["local_interface"]
            if port not in (*network, *monitor) or cable["remote_interface"] is None:
                raise ValueError("invalid_tap")
            cable["remote_device"] = _text(cable["remote_device"])
            if isinstance(cable["remote_interface"], str):
                cable["remote_interface"] = _text(cable["remote_interface"], 64)
            if port in monitor:
                tool = row.get("tool")
                if tool not in ("netmon", "corelight", "other"):
                    raise ValueError("invalid_tap")
                cable["tool"] = tool
            cables.append(cable)
        gaps = []
        for row in _items(raw.get("visibility_gaps", [])):
            origin, destination = _direction(row, network)
            gaps.append({"from": origin, "to": destination, "description": _text(row.get("description"), 320)})
        device = _text(raw["management_device"]) if raw.get("management_device") else None
        taps[key] = Tap(
            key, model, reference, when.isoformat(), network, monitor, forwarding, tuple(dict.fromkeys(copies)),
            tuple(cables), tuple(gaps), device, aggregation,
        )
    return list(taps.values())


def tap_evidence(
    tap: Tap, known_nodes: Set[str], reported_interfaces: dict[str, list[dict[str, Any]]],
) -> list[RelationshipEvidence]:
    key = f"tap:{tap.id}"
    rows = []

    def record(
        kind: str, layer: str, port: str, *, remote: str | None = None, remote_interface: str | int | None = None,
        classification: str = "confirmed", observed_at: str = tap.verified_at, **data: Any,
    ) -> None:
        rows.append(RelationshipEvidence(
            key, port, None, kind, "manual_tap", observed_at, "current", classification, remote, remote_interface,
            {"layer": layer, "tap_id": key, "model": tap.model, "reference": tap.reference, **data},
        ))

    for layer, ports in (("physical", tap.network_ports), ("monitoring", tap.monitor_ports)):
        for port in ports:
            telemetry = reported_interfaces.get(port, [])
            record(
                "tap_port", layer, port, port_role="network" if layer == "physical" else "monitor_output",
                aggregation_configured=port in tap.aggregate_ports, reported_interfaces=telemetry,
            )
    for cable in tap.cables:
        port, remote = cable["local_interface"], cable["remote_device"]
        is_monitor = port in tap.monitor_ports
        record(
            "monitor_cabling" if is_monitor else "physical_cabling", "monitoring" if is_monitor else "physical", port,
            remote=remote, remote_interface=cable["remote_interface"], observed_at=cable["observed_at"],
            node_key=remote if remote in known_nodes else None, tool=cable.get("tool"),
        )
    for origin, destination in tap.forwarding:
        record("tap_forwarding", "physical", origin, remote=key, remote_interface=destination, direction="egress")
    for origin, destination, output in tap.copies:
        record(
            "monitor_copy", "monitoring", origin, remote=key, remote_interface=output,
            observed_direction={"from": origin, "to": destination}, aggregation_configured=output in tap.aggregate_ports,
        )
    rows = classify_conflicts(rows)
    connected = {
        row.local_interface for row in rows
        if row.relationship_type == "monitor_cabling" and row.classification == "confirmed"
    }
    copied = {(origin, destination) for origin, destination, output in tap.copies if output in connected}
    explicit_gaps = {(row["from"], row["to"]) for row in tap.gaps}
    for origin, destination in tap.forwarding:
        if (origin, destination) not in copied and (origin, destination) not in explicit_gaps:
            record(
                "visibility_gap", "monitoring", origin, classification="unknown",
                observed_direction={"from": origin, "to": destination},
                detail="No verified monitor output and capture connection for this direction.",
            )
    for row in tap.gaps:
        record(
            "visibility_gap", "monitoring", row["from"],
            observed_direction={"from": row["from"], "to": row["to"]}, detail=row["description"],
        )
    return rows
