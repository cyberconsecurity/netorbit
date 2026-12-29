"""Manually verified Garland TAP topology and monitor-copy visibility."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Set
from dataclasses import dataclass
from datetime import UTC, datetime
import re
from typing import Any

from .physical import PhysicalEndpoints

from .topology import RelationshipEvidence, classify_conflicts, verified_cabling

MAX_TAPS = 16
MAX_PORTS = 64
MAX_ROWS = 128

_CAPTURE_OPER_STATE = {
    "net.if.status": {1: "up", 2: "down", 7: "lower_layer_down"},
    # Linux by Zabbix agent encodes sysfs operstate separately from SNMP ifOperStatus.
    "net.if.get.operstate": {1: "not_present", 2: "down", 3: "lower_layer_down", 6: "up"},
}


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
    modules: dict[str, str]
    deliveries: tuple[dict[str, str], ...] = ()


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


def _module_ports(raw: dict) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, str]]:
    network = list(_ports(raw.get("network_ports", [])))
    monitor = list(_ports(raw.get("monitor_ports", [])))
    by_port = {}
    module_ids = set()
    for module in _items(raw.get("modules", []), MAX_PORTS):
        if not isinstance(module, dict):
            raise ValueError("invalid_tap")
        name = _text(module.get("id"), 32)
        if "/" in name or name.casefold() in module_ids:
            raise ValueError("invalid_tap")
        module_ids.add(name.casefold())
        for field, ports in (("network_ports", network), ("monitor_ports", monitor)):
            for label in _ports(module.get(field, [])):
                port = _text(f"{name}/{label}", 64)
                by_port[port] = name
                ports.append(port)
    if any(len(ports) > MAX_PORTS for ports in (network, monitor)) or len({
        port.casefold() for port in network + monitor
    }) != len(network) + len(monitor):
        raise ValueError("invalid_tap")
    return tuple(network), tuple(monitor), by_port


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
        network, monitor, modules = _module_ports(raw)
        if not (network or monitor):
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
            # An operator may know which device a network port reaches and not which socket. A capture
            # connection always names its interface.
            if port not in (*network, *monitor) or cable["remote_interface"] is None and port in monitor:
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
        deliveries = []
        for row in _items(raw.get("delivery_observations", [])):
            origin, destination = _direction(row, network)
            output = row.get("output")
            stamp = datetime.fromisoformat(_text(row.get("observed_at")))
            if (origin, destination, output) not in copies or stamp.tzinfo is None:
                raise ValueError("invalid_tap")
            deliveries.append({"from": origin, "to": destination, "output": output, "observed_at": stamp.isoformat(),
                               "reference": _text(row.get("reference"), 320)})
        device = _text(raw["management_device"]) if raw.get("management_device") else None
        taps[key] = Tap(
            key, model, reference, when.isoformat(), network, monitor, forwarding, tuple(dict.fromkeys(copies)),
            tuple(cables), tuple(gaps), device, aggregation, modules, tuple(deliveries),
        )
    return list(taps.values())


def tap_evidence(
    tap: Tap, known_nodes: Set[str], reported_interfaces: dict[str, list[dict[str, Any]]],
    *, endpoints: PhysicalEndpoints | None = None, management_key: str | None = None,
    management_status: str | None = None, now: datetime | None = None,
) -> list[RelationshipEvidence]:
    key = f"tap:{tap.id}"
    rows = []

    def record(
        kind: str, layer: str, port: str, *, remote: str | None = None, remote_interface: str | int | None = None,
        classification: str = "confirmed", observed_at: str = tap.verified_at, freshness: str = "current", **data: Any,
    ) -> None:
        rows.append(RelationshipEvidence(
            key, port, None, kind, "manual_tap", observed_at, freshness, classification, remote, remote_interface,
            {"layer": layer, "tap_id": key, "model": tap.model, "reference": tap.reference, **data},
        ))

    configured_outputs = {output for _origin, _destination, output in tap.copies}
    cabled_ports = {cable["local_interface"] for cable in tap.cables}
    for layer, ports in (("physical", tap.network_ports), ("monitoring", tap.monitor_ports)):
        for port in ports:
            telemetry = reported_interfaces.get(port, [])
            usage = None
            if layer == "monitoring":
                if port in configured_outputs:
                    usage = "replication_configured"
                elif port in cabled_ports:
                    usage = "cabled_without_replication"
                elif any(info.get("freshness") != "stale" and (info.get("oper_status") == 1 or info.get("up") is True)
                         for info in telemetry):
                    usage = "link_reported_without_configuration"
                else:
                    usage = "unused"
            record(
                "tap_port", layer, port, port_role="network" if layer == "physical" else "monitor_output",
                aggregation_configured=port in tap.aggregate_ports, reported_interfaces=telemetry, output_usage=usage, cabled=port in cabled_ports,
                module=tap.modules.get(port), management_node_key=management_key,
                management_resolution=management_status, management_reference=tap.management_device,
            )
    for cable in tap.cables:
        port, remote = cable["local_interface"], cable["remote_device"]
        remote_port = cable["remote_interface"]
        binding = {}
        if endpoints:
            peer, state = endpoints.device(remote)
            canonical_port, port_state = endpoints.interface(peer, remote_port) if state == "resolved" else (
                remote_port, "unresolved",
            )
            binding = {"remote_reference": remote, "remote_interface_reference": remote_port,
                       "remote_device_resolution": state, "remote_interface_resolution": port_state,
                       "remote_declared": state == "unresolved" and port in tap.network_ports}
            remote, remote_port = peer, canonical_port
            if port in tap.monitor_ports:
                binding["capture_link"] = endpoints.link_status(peer, canonical_port) if port_state == "resolved" else "unknown"
                binding["capture_delivery"] = "unverified"
                detail = endpoints.interface_details(peer, canonical_port) if port_state == "resolved" else None
                if detail:
                    binding["capture_interface"] = {field: detail[field] for field in (
                        "name", "if_index", "source", "observed_at", "freshness", "speed_mbps", "traffic",
                    ) if detail.get(field) is not None}
        is_monitor = port in tap.monitor_ports
        record(
            "monitor_cabling" if is_monitor else "physical_cabling", "monitoring" if is_monitor else "physical", port,
            remote=remote, remote_interface=remote_port, observed_at=cable["observed_at"],
            stage="verified_cabling" if is_monitor else None,
            node_key=remote if remote in known_nodes else None, tool=cable.get("tool"), **binding,
        )
    for origin, destination in tap.forwarding:
        record("tap_forwarding", "physical", origin, remote=key, remote_interface=destination, direction="egress")
    for origin, destination, output in tap.copies:
        record(
            "monitor_copy", "monitoring", origin, remote=key, remote_interface=output,
            stage="configured_replication", observed_direction={"from": origin, "to": destination},
            aggregation_configured=output in tap.aggregate_ports,
        )
    rows = classify_conflicts(rows)
    connected = {
        row.local_interface for row in rows
        if row.relationship_type == "monitor_cabling" and row.classification == "confirmed" and row.context.get("capture_link") != "down"
    }
    copied = {(origin, destination) for origin, destination, output in tap.copies if output in connected}
    explicit_gaps = {(row["from"], row["to"]) for row in tap.gaps}
    for origin, destination in tap.forwarding:
        if (origin, destination) not in copied and (origin, destination) not in explicit_gaps:
            record(
                "visibility_gap", "monitoring", origin, classification="unknown",
                observed_direction={"from": origin, "to": destination},
                detail="This direction has no usable verified capture connection. Check the configured output and capture link.",
            )
    for row in tap.gaps:
        record(
            "visibility_gap", "monitoring", row["from"],
            observed_direction={"from": row["from"], "to": row["to"]}, detail=row["description"],
        )
    now = now or datetime.now(UTC)
    observed = set()
    for delivery in tap.deliveries:
        origin, destination, output = delivery["from"], delivery["to"], delivery["output"]
        stamp = delivery["observed_at"]
        age = (now - datetime.fromisoformat(stamp)).total_seconds()
        freshness = "unknown" if age < -30 else "current" if age <= 900 else "stale"
        if freshness == "current":
            observed.add((origin, destination, output))
        record("capture_delivery", "monitoring", output, remote=key, remote_interface=origin,
               observed_at=stamp, freshness=freshness, stage="directional_delivery", verification_status="observed_at_capture",
               observed_direction={"from": origin, "to": destination}, verification_reference=delivery["reference"])
    for origin, destination, output in tap.copies:
        if output in connected and (origin, destination, output) not in observed:
            record("visibility_gap", "monitoring", output, remote=key, remote_interface=origin,
                   classification="unknown", verification_status="pending_packet_delivery",
                   observed_direction={"from": origin, "to": destination},
                   detail="Verify this copied direction at the capture interface with an authorized packet observation.")
    return rows


def capture_paths(evidence: list[dict], now: datetime, maximum: int = 256) -> tuple[list[RelationshipEvidence], bool]:
    """Follow known virtual configuration from cabled capture NICs, with a shared work budget."""
    attachments = defaultdict(list)
    telemetry = defaultdict(list)
    named = defaultdict(list)
    for row in evidence:
        kind, c = row["relationship_type"], row["context"]
        source = row["local_device"], row["local_interface"]
        peer = row["remote_device"], row["remote_interface"]
        if kind == "virtual_bridge_membership" and c.get("member_type") in ("bridge", "bond"):
            attachments[source].append((peer, row, c.get("member_resolution")))
        elif kind == "virtual_interface" and row["remote_interface"]:
            attachments[peer].append((source, row, c.get("bridge_resolution")))
        elif kind == "monitoring_metric" and (
            (c.get("reported_interface") and row["local_interface"] is not None and c.get("interface_resolution") in (None, "resolved")) or
            c.get("key", "").startswith(("corelight.loss_", "corelight.zeek_drop", "corelight.suricata_drop",
                                         "corelight.suricata_packets", "corelight.zeek_pkts", "corelight.export.last_received",
                                         "corelight.processes.state", "corelight.system.state", "corelight.boot.state"))
            or c.get("key", "").startswith("corelight.publication.") and c["key"].endswith(".state")
            or c.get("key", "").startswith("corelight.source.") and c["key"].endswith(".inspection")
        ):
            telemetry[source].append(row)
        elif (kind == "monitoring_metric" and c.get("reported_interface") and row["local_interface"] is None
                and c.get("interface_resolution") == "unresolved"):
            # The device has no interface inventory to match, but the item names the port the cable is recorded on.
            named[row["local_device"], c["reported_interface"].casefold()].append(row)
    paths = []
    for cable in evidence:
        if (cable["relationship_type"] != "monitor_cabling" or cable["classification"] != "confirmed"
                or cable["freshness"] != "current"):
            continue
        base = cable["context"]
        # A sensor can be identified without an interface inventory. Its own counters still apply.
        if "resolved" not in (base.get("remote_interface_resolution"), base.get("remote_device_resolution")):
            continue
        start = cable["remote_device"], cable["remote_interface"]
        link = base.get("capture_interface") or {}
        if link and base.get("capture_link") in ("up", "down", "stale"):
            if len(paths) >= maximum:
                return paths, True
            paths.append(RelationshipEvidence(
                start[0], start[1], None, "capture_telemetry", link.get("source"), link.get("observed_at"),
                link.get("freshness", "unknown"), "confirmed", context={
                    "layer": "monitoring", "tap_id": cable["local_device"], "output": cable["local_interface"],
                    "stage": "operational_link", "observation": base["capture_link"], "verification_status": "nic_link",
                },
            ))
        seen, traversed = {start}, set()
        host_telemetry_seen = set()
        queue = deque([(start, 0)])
        while queue:
            endpoint, depth = queue.popleft()
            if depth >= 8 and attachments.get(endpoint):
                return paths, True
            for target, row, resolution in attachments[endpoint]:
                edge = endpoint, target
                if edge in traversed:
                    continue
                if len(paths) >= maximum:
                    return paths, True
                traversed.add(edge)
                paths.append(RelationshipEvidence(
                    endpoint[0], endpoint[1], None, "capture_path", row["source"], row["observed_at"],
                    row["freshness"], "confirmed" if resolution == "resolved" else "unknown", target[0], target[1],
                    {"layer": "monitoring", "tap_id": cable["local_device"], "output": cable["local_interface"],
                     "tool": base.get("tool"), "verification_status": "configured_path",
                     "capture_delivery": "unverified", "vlan_id": row["context"].get("vlan_id")},
                ))
                if target not in seen and resolution == "resolved" and row["freshness"] == "current":
                    seen.add(target)
                    queue.append((target, depth + 1))
            samples = telemetry[endpoint]
            if endpoint == start and isinstance(start[1], str):
                samples = [*samples, *named[start[0], start[1].casefold()]]
            if endpoint[0] not in host_telemetry_seen:
                host_telemetry_seen.add(endpoint[0])
                if endpoint[1] is not None:
                    samples = [*samples, *telemetry[(endpoint[0], None)]]
            for metric in samples:
                if len(paths) >= maximum:
                    return paths, True
                c = metric["context"]
                receipt = c["key"].startswith("corelight.export.last_received")
                processing = c["key"].startswith(("corelight.suricata_packets", "corelight.zeek_pkts"))
                health = c["key"] in ("corelight.processes.state", "corelight.system.state", "corelight.boot.state")
                publication = c["key"].startswith("corelight.publication.")
                inspection = c["key"].startswith("corelight.source.") and c["key"].endswith(".inspection")
                current = (metric["freshness"] == "current" and metric["classification"] == "confirmed"
                           and c.get("supported") is not False and (c.get("value") is not None or c.get("status_value")))
                label = c.get("metric") or c["key"].split("[", 1)[0]
                stage, observation = "interface_counters", None
                if label in _CAPTURE_OPER_STATE:
                    stage = "operational_link"
                    if current:
                        observation = _CAPTURE_OPER_STATE[label].get(c.get("value"), "unknown")
                elif label in ("net.if.in", "net.if.get.in"):
                    stage = "guest_ingress" if ":guest:" in endpoint[0] else "interface_ingress"
                    value, units = c.get("value"), (c.get("units") or "").casefold().lstrip("!")
                    # Rate samples are direct. A counter total needs a positive delta
                    # between recent samples, with resets left unresolved.
                    history = c.get("history") or ()
                    if current and value is not None and value >= 0 and units in {"bps", "b/s", "pps", "packets/s", "octets/s", "bytes/s"}:
                        observation = "observed" if value > 0 else "no_ingress_in_sample"
                    elif current and c.get("measurement_kind") == "cumulative_counter" and len(history) >= 2:
                        (before, old), (after, new) = history[-2:]
                        window = c.get("freshness_limit_s") or 300
                        sample_at = datetime.fromisoformat(metric["observed_at"]).timestamp()
                        if after == sample_at and new == value and 0 < after - before <= window and new > old:
                            observation = "observed"
                elif receipt:
                    stage = "receiver_ingestion"
                elif processing:
                    stage = "application_processing"
                elif health:
                    stage, observation = "sensor_health", c.get("status_value")
                elif publication:
                    stage, observation = "archive_publication", c.get("status_value")
                elif inspection:
                    stage, observation = "inspection_completeness", c.get("status_value")
                if receipt and current:
                    value = c.get("value")
                    current = (value is not None and value > 0
                               and -30 <= now.timestamp() - value <= (c.get("receipt_freshness_limit_s") or 900)
                               and c.get("receiver_probe_state") in (None, "fresh"))
                paths.append(RelationshipEvidence(
                    endpoint[0], endpoint[1], None, "application_ingestion" if receipt else "capture_telemetry",
                    metric["source"], metric["observed_at"],
                    "current" if current else "stale" if metric["observed_at"] else "unknown", metric["classification"],
                    metric.get("remote_device"), None,
                    {"layer": "monitoring", "tap_id": cable["local_device"], "output": cable["local_interface"],
                                 "name": c.get("name"), "key": c["key"], "units": c.get("units"), "value": c.get("value"),
                                 "sample_state": c.get("sample_state"), "sampling_interval_s": c.get("sampling_interval_s"),
                                 "measurement_at": c.get("measurement_at"),
                                 "receiver_probe_state": c.get("receiver_probe_state"),
                                 **({"source_item_id": c["item_id"]} if c.get("item_id") else {}),
                                 **({"receipt_scope": "sensor"} if receipt else {}),
                                 "stage": stage, "observation": observation,
                                 "verification_status": ("receiver_confirmation" if current else "receiver_unverified") if receipt
                                 else "application_counters" if processing else "reported_state" if health or publication or inspection
                                 else "counters_only"},
                ))
    return paths, False
