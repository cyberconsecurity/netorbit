"""Deterministic candidate paths from observations already collected by Atlas."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import asdict, dataclass, replace
from heapq import heappop, heappush
from ipaddress import ip_address, ip_network
from itertools import count
import re
from typing import Any

MAX_HOPS = 12
MAX_VISITS = 5000
MAX_PATHS = 4
_ROLES = {"router", "switch", "firewall", "access_point", "isp"}
_LAYERS = {
    "physical_cabling": "physical", "protocol_adjacency": "physical", "tap_forwarding": "physical",
    "mac_reachability": "logical", "ip_reachability": "logical", "aggregate_membership": "logical",
    "controller_uplink": "physical", "controller_client_port": "logical",
    "wireless_association": "wireless", "virtual_interface": "virtual",
}


@dataclass(frozen=True)
class PathHop:
    source_device: str
    destination_device: str
    source_interface: str | int | None
    destination_interface: str | int | None
    relationship: str
    layer: str
    evidence_source: str | None
    observed_at: str | None
    freshness: str
    classification: str
    vlan_ids: tuple[int, ...] = ()
    detail: dict | None = None

    @property
    def weight(self) -> int:
        return (
            1 + {"confirmed": 0, "inferred": 3, "unknown": 6, "conflicting": 9}.get(self.classification, 6)
            + (5 if self.freshness != "current" else 0)
            + (3 if self.relationship in ("protocol_adjacency", "controller_client_port") else 0)
        )

    def reverse(self) -> PathHop:
        return replace(
            self, source_device=self.destination_device, destination_device=self.source_device,
            source_interface=self.destination_interface, destination_interface=self.source_interface,
        )


def _address(value: str | None):
    try:
        return ip_address(value)
    except ValueError:
        return None


def _hop(row: dict, other: str, layer: str, ports: tuple = (), details: dict | None = None) -> PathHop:
    context = row.get("context") or {}
    vlans = sorted({
        v for v in [context.get("vlan_id"), *(context.get("vlan_indices") or ())]
        if type(v) is int and 1 <= v <= 4094
    })
    local, remote = ports or (row.get("local_interface"), row.get("remote_interface"))
    return PathHop(
        row["local_device"], other, local, remote, row["relationship_type"], layer, row.get("source"),
        row.get("observed_at"), row.get("freshness", "unknown"), row.get("classification", "unknown"),
        tuple(vlans), details,
    )


def _topology_hops(rows: list[dict]) -> list[PathHop]:
    hops = []
    occupied = defaultdict(set)
    for row in rows:
        if row.get("relationship_type") != "physical_cabling" or row.get("freshness") != "current" or row.get("classification") != "confirmed":
            continue
        a, b = row.get("local_device"), row.get("remote_device")
        ai, bi = row.get("local_interface"), row.get("remote_interface")
        if a and b and ai is not None:
            occupied[(a, str(ai).casefold())].add(b)
        if a and b and bi is not None:
            occupied[(b, str(bi).casefold())].add(a)
    for row in rows:
        kind, local, remote = row.get("relationship_type"), row.get("local_device"), row.get("remote_device")
        context = row.get("context") or {}
        if not local or context.get("layer") == "monitoring":
            continue
        if kind in ("protocol_adjacency", "controller_uplink", "controller_client_port", "mac_reachability", "ip_reachability"):
            local_peers = occupied.get((local, str(row.get("local_interface")).casefold()))
            remote_peers = occupied.get((remote, str(row.get("remote_interface")).casefold()))
            if (local_peers and remote not in local_peers) or (remote_peers and local not in remote_peers):
                # An advertisement or learned address can pass through a TAP. It does not bypass
                # the verified cable on that port or the chassis's configured direction.
                continue
        if kind in ("interface_configuration", "virtual_host_interface"):
            parents = [context["parent_interface"]] if context.get("parent_interface") else []
            members = [*(context.get("members") or ()), *(context.get("bridge_ports") or ()), *(context.get("bond_members") or ())]
            for name in [*parents, *members]:
                if name != row.get("local_interface"):
                    hop = _hop(row, local, "virtual" if kind == "virtual_host_interface" else "logical",
                               (row.get("local_interface"), name), {"configured": True})
                    hops.extend((hop, hop.reverse()))
        elif kind in _LAYERS and remote:
            detail = {k: context[k] for k in ("ssid", "vdom", "vrf", "bridge", "protocol", "if_index", "fdb_id") if context.get(k) is not None}
            hop = _hop(row, remote, "wireless" if context.get("layer") == "wireless" else _LAYERS[kind], details=detail or None)
            hops.append(hop)
            if kind != "tap_forwarding":
                hops.append(hop.reverse())
        for evidence in context.get("physical_reachability") or ():
            if kind not in ("virtual_host_interface", "virtual_interface") or not evidence.get("local_device"):
                continue
            hop = PathHop(
                local, evidence["local_device"], row.get("local_interface"), evidence.get("local_interface"),
                "mac_reachability", "logical", evidence.get("source"), evidence.get("observed_at"),
                evidence.get("freshness", "unknown"), evidence.get("classification", "inferred"),
            )
            hops.extend((hop, hop.reverse()))
    return hops


def _routed_hops(rows: list[dict], address, vdom: str | None) -> list[PathHop]:
    groups = defaultdict(list)
    for row in rows:
        if row.get("relationship_type") != "route":
            continue
        c = row.get("context") or {}
        if vdom is not None and vdom != c.get("vdom") or not c.get("subnet"):
            continue
        try:
            network = ip_network(c["subnet"], strict=False)
        except ValueError:
            continue
        if address in network:
            scope = (row["local_device"], c.get("vdom"), c.get("vrf"))
            groups[scope].append((network.prefixlen, row))
    hops = []
    for candidates in groups.values():
        active = [record for record in candidates if not record[1]["context"].get("configured")]
        available = active or candidates
        longest = max(prefix for prefix, _row in available)
        for prefix, row in available:
            c = row["context"]
            if prefix != longest or c.get("blackhole"):
                continue
            hop = _hop(row, f"ip:{address}", "logical", details={
                "subnet": c["subnet"], "gateway": c.get("gateway"), "vdom": c.get("vdom"), "vrf": c.get("vrf"),
                "configured": c.get("configured"), "remaining_hops": "unknown",
            })
            hops.append(replace(hop, classification="inferred"))
    return hops


def _resolve(reference: str, names: dict[str, set[str]], interfaces: dict[str, dict[str, str]], *, allow_address: bool = False):
    def device_keys(value: str) -> set[str]:
        if value in names:
            return names[value]
        comparable = re.sub(r"[\s_-]+", " ", value)
        return {key for name, keys in names.items() if re.sub(r"[\s_-]+", " ", name) == comparable for key in keys}

    folded = reference.strip().casefold()
    direct = sorted(device_keys(folded))
    if len(direct) == 1:
        return direct[0], None, []
    if len(direct) > 1:
        return None, None, direct
    if "/" in folded:
        base, iface = folded.split("/", 1)
        matches = sorted(key for key in device_keys(base) if iface in interfaces[key])
    else:
        iface = folded
        matches = sorted(key for key, reported in interfaces.items() if iface in reported)
    if len(matches) == 1:
        return matches[0], interfaces[matches[0]][iface], []
    if allow_address and (address := _address(folded)):
        return f"ip:{address}", None, []
    return None, None, matches


def downstream(devices: dict[str, dict], start: str, limit: int = 100) -> list[str]:
    """Dependents in the existing layout, a candidate impact scope."""
    children = defaultdict(list)
    for key, node in devices.items():
        if node.get("link"):
            children[node["link"]].append(key)
    pending = deque(sorted(children.get(start, ())))
    visited = {start}
    result = []
    while pending and len(result) < limit:
        key = pending.popleft()
        if key in visited:
            continue
        visited.add(key)
        result.append(key)
        pending.extend(sorted(children.get(key, ())))
    return result


def trace_path(
    devices: dict[str, dict], evidence: list[dict], source: str, destination: str,
    *, layer: str = "combined", vlan: int | None = None, vdom: str | None = None,
) -> dict[str, Any]:
    """Return bounded paths with evidence and explicit gaps, without transmitting probes."""
    aliases = {
        row["context"]["management_node_key"]: row["local_device"]
        for row in evidence if row["relationship_type"] == "tap_port" and (row.get("context") or {}).get("management_node_key")
    }
    # A device proven to be the same under another key takes part in paths once. Uncertain matches stay separate.
    for row in evidence:
        if row["relationship_type"] == "identity_match" and row.get("remote_device") and row.get("classification") in ("confirmed", "inferred"):
            aliases.setdefault(row["local_device"], aliases.get(row["remote_device"], row["remote_device"]))
    if aliases:
        evidence = [{
            **row, "local_device": aliases.get(row.get("local_device"), row.get("local_device")),
            "remote_device": aliases.get(row.get("remote_device"), row.get("remote_device")),
        } for row in evidence]
    hops = _topology_hops(evidence)
    names = defaultdict(set)
    interfaces = defaultdict(dict)
    transit = {key for key, node in devices.items() if node.get("kind") == "hub" or node.get("role") in _ROLES}
    for key, node in devices.items():
        canonical = aliases.get(key, key)
        for value in (key, node.get("name"), node.get("ip"), node.get("mac"), node.get("hostname"), node.get("fqdn")):
            if value:
                names[str(value).casefold()].add(canonical)
        for iface in node.get("interfaces") or ():
            reported = iface.get("name") or iface.get("if_index")
            if reported is not None:
                for value in (iface.get("name"), iface.get("if_index"), iface.get("id")):
                    if value is not None:
                        interfaces[canonical][str(value).casefold()] = str(reported).casefold()
    for row in evidence:
        key, kind = row.get("local_device"), row.get("relationship_type")
        if key and kind in ("virtual_host", "guest_placement", "tap_port", "interface_inventory"):
            context = row.get("context") or {}
            if node_name := context.get("name"):
                names[node_name.casefold()].add(key)
            if kind != "guest_placement":
                transit.add(key)
    for hop in hops:
        key, port = hop.source_device, hop.source_interface
        names[key.casefold()].add(key)
        if port is not None:
            interfaces[key].setdefault(str(port).casefold(), str(port).casefold())
    start, source_port, source_matches = _resolve(source, names, interfaces)
    end, end_port, destination_matches = _resolve(destination, names, interfaces, allow_address=True)
    if not start or not end:
        return {
            "status": "ambiguous" if source_matches or destination_matches else "unknown_endpoint",
            "source_matches": source_matches[:20], "destination_matches": destination_matches[:20], "paths": [],
        }
    if end.startswith("ip:") and layer != "physical":
        hops.extend(_routed_hops(evidence, ip_address(end[3:]), vdom))
    graph = defaultdict(list)
    for hop in sorted(hops, key=lambda h: (
        h.weight, h.source_device, h.destination_device, str(h.source_interface), str(h.destination_interface),
        h.evidence_source or "", h.observed_at or "",
    )):
        if layer != "combined" and hop.layer != layer:
            continue
        if vlan is not None and hop.vlan_ids and vlan not in hop.vlan_ids:
            continue
        if vdom is not None and (hop.detail or {}).get("vdom") not in (None, vdom):
            continue
        graph[hop.source_device].append(hop)

    sequence = count()
    pending = [(0, next(sequence), start, source_port, (), frozenset({(start, source_port)}))]
    candidates = []
    seen_paths = set()
    visits = 0
    while pending and len(candidates) < MAX_PATHS and visits < MAX_VISITS:
        score, _order, at, arrival, path, visited = heappop(pending)
        visits += 1
        if at == end and (end_port is None or arrival == end_port):
            use = tuple((hop.source_device, hop.source_interface, hop.destination_device, hop.destination_interface) for hop in path)
            if use not in seen_paths:
                seen_paths.add(use)
                gaps = ["forwarding_policy_unverified"]
                if any(hop.relationship == "protocol_adjacency" for hop in path):
                    gaps.append("protocol_adjacency_without_cable_verification")
                if any(hop.relationship == "controller_uplink" for hop in path):
                    gaps.append("controller_uplink_without_cable_verification")
                if any(hop.relationship in ("mac_reachability", "ip_reachability", "controller_client_port") for hop in path):
                    gaps.append("intermediate_hops_unverified")
                if any(hop.classification == "conflicting" for hop in path):
                    gaps.append("conflicting_evidence")
                if any(hop.freshness != "current" for hop in path):
                    gaps.append("stale_or_unknown_observation")
                if end.startswith("ip:"):
                    gaps.append("remaining_route_hops_unknown")
                if vlan is not None and any(not hop.vlan_ids for hop in path):
                    gaps.append("vlan_coverage_incomplete")
                candidates.append({"hops": [asdict(hop) for hop in path], "unknowns": gaps})
            continue
        if len(path) >= MAX_HOPS or (path and at not in transit):
            continue
        port_bound = at.startswith(("tap:", "proxmox:"))
        for hop in graph.get(at, ())[:MAX_VISITS]:
            outgoing, incoming = (str(value).casefold() if value is not None else None
                                  for value in (hop.source_interface, hop.destination_interface))
            if arrival is not None and (not path or port_bound or at == hop.destination_device) and outgoing != arrival:
                continue
            if path and port_bound and arrival is None:
                continue
            state = (hop.destination_device, incoming)
            if state in visited or len(pending) >= MAX_VISITS:
                continue
            if hop.destination_device != at and any(key == hop.destination_device for key, _port in visited):
                continue
            heappush(pending, (score + hop.weight, next(sequence), *state, (*path, hop), visited | {state}))
    return {
        "status": "candidate" if candidates else "unknown_path", "source": start, "destination": end,
        "paths": candidates, "bounded": bool(pending and (visits >= MAX_VISITS or len(candidates) >= MAX_PATHS)),
        "potential_dependents": downstream(devices, end, 50),
        "dependency_basis": "layout", "policy_reachability": "unverified",
    }
