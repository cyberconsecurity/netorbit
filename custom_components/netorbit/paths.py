"""Deterministic candidate paths from observations already collected by Atlas."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from heapq import heapify, heappop, heappush
from ipaddress import ip_address, ip_interface, ip_network
from itertools import count
import re
from typing import Any

from .identity import TopologyEndpoints
from .physical import identity, interface_alias
from .topology import collection_scope

MAX_HOPS = 12
MAX_VISITS = 5000
MAX_PATHS = 4
_ROLES = {"gateway", "router", "switch", "firewall", "access_point", "isp", "remote_gateway"}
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
    observations: tuple[dict, ...] = ()

    @property
    def weight(self) -> int:
        return (
            1 + {"confirmed": 0, "inferred": 3, "unknown": 6, "conflicting": 9}.get(self.classification, 6)
            + (5 if self.freshness != "current" else 0)
            + (3 if self.relationship in ("protocol_adjacency", "controller_client_port") else 0)
            + (5 if self.relationship in ("mac_reachability", "ip_reachability") else 0)
            + (2 if self.source_interface is None else 0) + (2 if self.destination_interface is None else 0)
        )

    def reverse(self) -> PathHop:
        return replace(
            self, source_device=self.destination_device, destination_device=self.source_device,
            source_interface=self.destination_interface, destination_interface=self.source_interface,
            detail={**self.detail, "reported_direction": "parent_to_child"} if self.detail and
            self.detail.get("reported_direction") == "child_to_parent" else self.detail,
        )


def _address(value: str | None):
    try:
        return ip_address(value)
    except ValueError:
        return None


def _observed(hop: PathHop) -> float:
    try:
        return datetime.fromisoformat(hop.observed_at).timestamp() if hop.observed_at else 0
    except ValueError:
        return 0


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


def _inline_connections(rows: list[dict]) -> dict:
    """Find directional verified cable → inline pair → cable chains."""
    cables = defaultdict(set)
    for row in rows:
        if row.get("freshness") != "current" or row.get("classification") != "confirmed":
            continue
        if row.get("relationship_type") == "physical_cabling":
            a, b = row.get("local_device"), row.get("remote_device")
            ai, bi = row.get("local_interface"), row.get("remote_interface")
            if a and b and ai is not None:
                cables[a, ai].add((b, bi))
            if a and b and bi is not None:
                cables[b, bi].add((a, ai))
    inline = defaultdict(set)
    for row in rows:
        if row.get("relationship_type") != "tap_forwarding" or row.get("freshness") != "current" or row.get("classification") != "confirmed":
            continue
        tap, first, second = row["local_device"], row["local_interface"], row["remote_interface"]
        left, right = cables[tap, first], cables[tap, second]
        if len(left) == len(right) == 1:
            origin, target = next(iter(left)), next(iter(right))
            if origin[0] != target[0] and not any(end[0].startswith("tap:") for end in (origin, target)):
                inline[origin].add((target, tap, first, second))
    return inline


def inline_adjacencies(rows: list[dict], inline: dict | None = None) -> dict:
    """Protocol observations explained by a unique inline forwarding chain."""
    if inline is None:
        inline = _inline_connections(rows)
    supporting = defaultdict(list)
    aggregates = {(row["local_device"], row["local_interface"]): set(row["context"].get("members") or ())
                  for row in rows if row.get("relationship_type") == "interface_configuration"
                  and row.get("freshness") == "current"}
    direct = {frozenset((row["local_device"], row["remote_device"])) for row in rows
              if row.get("relationship_type") == "physical_cabling" and row.get("classification") == "confirmed"
              and row.get("freshness") == "current"}
    def compatible(device, reported, cabled):
        return (reported is None or cabled is None or interface_alias(reported) == interface_alias(cabled)
                or cabled in aggregates.get((device, reported), ()))

    for row in rows:
        kind = row.get("relationship_type")
        if kind not in ("protocol_adjacency", "controller_uplink") or (row.get("context") or {}).get("layer") in {"wireless", "monitoring", "unknown"}:
            continue
        local, remote = row.get("local_device"), row.get("remote_device")
        local_port, remote_port = row.get("local_interface"), row.get("remote_interface")
        candidates = [(port, peer_port, (tap, a, b)) for (device, port), chains in inline.items()
                      if device == local for (peer, peer_port), tap, a, b in chains if peer == remote]
        matches = {pair for port, peer_port, pair in candidates
                   if compatible(local, local_port, port) and compatible(remote, remote_port, peer_port)}
        # Controller summaries can report the managed relationship without physical port identities.
        # Keep a separately verified direct cable eligible and require a unique inline chain.
        context = row.get("context") or {}
        if (not matches and (kind == "controller_uplink" or context.get("protocol") == "fortilink")
                and frozenset((local, remote)) not in direct):
            matches = {pair for port, peer_port, pair in candidates if
                       (compatible(local, local_port, port) or context.get("local_interface_resolution") != "resolved")
                       and (compatible(remote, remote_port, peer_port) or context.get("remote_interface_resolution") != "resolved")}
        if len(matches) == 1:
            tap, first, second = next(iter(matches))
            supporting[tap, first, second].append(row)
    return supporting


def _topology_hops(rows: list[dict], inline: dict, span_destinations: set[tuple[str, str]]) -> list[PathHop]:
    hops = []
    occupied = defaultdict(set)
    capture = {(row.get("remote_device"), str(row.get("remote_interface")).casefold()) for row in rows
               if row.get("relationship_type") == "monitor_cabling" and row.get("remote_interface") is not None}
    capture.update(span_destinations)
    for row in rows:
        if row.get("relationship_type") == "capture_path":
            if row.get("local_interface") is not None:
                capture.add((row.get("local_device"), str(row["local_interface"]).casefold()))
            if row.get("remote_interface") is not None:
                capture.add((row.get("remote_device"), str(row["remote_interface"]).casefold()))
    for row in rows:
        if row.get("relationship_type") != "physical_cabling" or row.get("freshness") != "current" or row.get("classification") != "confirmed":
            continue
        a, b = row.get("local_device"), row.get("remote_device")
        ai, bi = row.get("local_interface"), row.get("remote_interface")
        if a and b and ai is not None:
            occupied[(a, str(ai).casefold())].add(b)
        if a and b and bi is not None:
            occupied[(b, str(bi).casefold())].add(a)
    supporting = inline_adjacencies(rows, inline)
    covered = {id(row) for group in supporting.values() for row in group}
    inline_peers = {frozenset((origin[0], target[0])) for origin, chains in inline.items()
                    for target, _tap, _first, _second in chains}
    direct_peers = {(device, peer) for (device, _port), peers in occupied.items() for peer in peers}
    for row in rows:
        kind, local, remote = row.get("relationship_type"), row.get("local_device"), row.get("remote_device")
        context = row.get("context") or {}
        if not local or id(row) in covered or context.get("layer") in ("monitoring", "unknown"):
            continue
        wireless = context.get("layer") == "wireless" or kind == "wireless_association"
        if not wireless and kind in ("protocol_adjacency", "controller_uplink") and (
            frozenset((local, remote)) in inline_peers
        ) and (local, remote) not in direct_peers and (remote, local) not in direct_peers:
            continue
        if not wireless and ((local, str(row.get("local_interface")).casefold()) in capture
                             or (remote, str(row.get("remote_interface")).casefold()) in capture):
            continue
        if not wireless and kind in ("protocol_adjacency", "controller_uplink", "controller_client_port", "mac_reachability", "ip_reachability"):
            local_peers = occupied.get((local, str(row.get("local_interface")).casefold()))
            remote_peers = occupied.get((remote, str(row.get("remote_interface")).casefold()))
            if (local_peers and remote not in local_peers) or (remote_peers and local not in remote_peers):
                # An advertisement can cross an inline TAP. Keep its direction in the path.
                if any(peer.startswith("tap:") for peer in (local_peers or set()) | (remote_peers or set())):
                    continue
                row = {**row, "classification": "conflicting"}
        if context.get("competes_with_verified_cabling") or context.get("address_disputed"):
            continue
        if kind == "virtual_bridge_membership" and local == remote:
            hop = _hop(row, local, "virtual", details={"configured": True, "member_resolution": context.get("member_resolution")})
            hops.extend((hop, hop.reverse()))
        elif kind in ("interface_configuration", "virtual_host_interface", "hardware_switch_membership"):
            parents = [context["parent_interface"]] if context.get("parent_interface") else []
            members = [*(context.get("members") or ()), *(context.get("bridge_ports") or ()), *(context.get("bond_members") or ())]
            if kind == "hardware_switch_membership" and context.get("vdom") is not None:
                members = [row["remote_interface"]]
            detail = {"configured": True, **{key: context[key] for key in ("vdom", "vrf") if context.get(key) is not None}}
            for name in [*parents, *members]:
                if name != row.get("local_interface") and (local, str(name).casefold()) not in capture:
                    hop = _hop(row, local, "virtual" if kind == "virtual_host_interface" else "logical",
                               (row.get("local_interface"), name), detail)
                    hops.extend((hop, hop.reverse()))
        elif kind in _LAYERS and remote:
            detail = {k: context[k] for k in ("ssid", "vdom", "vrf", "bridge", "protocol", "if_index", "fdb_id",
                                                "bridge_resolution", "remote_interface_resolution", "local_interface_resolution")
                      if context.get(k) is not None}
            if kind in ("wireless_association", "controller_uplink"):
                detail["reported_direction"] = "child_to_parent"
            hop = _hop(row, remote, "wireless" if context.get("layer") == "wireless" else _LAYERS[kind], details=detail or None)
            if kind == "tap_forwarding":
                observations = [*supporting[local, row["local_interface"], row["remote_interface"]],
                                *supporting[local, row["remote_interface"], row["local_interface"]]]
                hop = replace(hop, observations=tuple({
                    "source": item.get("source"), "relationship": item["relationship_type"],
                    "observed_at": item.get("observed_at"), "freshness": item.get("freshness"),
                    "classification": item.get("classification"), "source_device": item["local_device"],
                    "destination_device": item["remote_device"], "source_interface": item["local_interface"],
                    "destination_interface": item["remote_interface"],
                } for item in observations[:12]))
            hops.append(hop)
            if kind != "tap_forwarding":
                hops.append(hop.reverse())
        for evidence in context.get("physical_reachability") or ():
            if kind != "virtual_host_interface" or not evidence.get("local_device") or (
                evidence["local_device"], str(evidence.get("local_interface")).casefold()
            ) in capture:
                continue
            hop = PathHop(
                local, evidence["local_device"], row.get("local_interface"), evidence.get("local_interface"),
                "mac_reachability", "logical", evidence.get("source"), evidence.get("observed_at"),
                evidence.get("freshness", "unknown"), evidence.get("classification", "inferred"),
            )
            hops.extend((hop, hop.reverse()))
    return hops


def _routed_hops(rows: list[dict], address, vdom: str | None, inline: dict, providers: set[str]) -> list[PathHop]:
    groups = defaultdict(list)
    wan_links = {}
    handoffs = defaultdict(set)
    for row in rows:
        kind, c = row.get("relationship_type"), row.get("context") or {}
        if kind == "physical_cabling" and row.get("freshness") == "current" and row.get("classification") == "confirmed":
            local, remote = row["local_device"], row.get("remote_device")
            if remote in providers:
                handoffs[local, row.get("local_interface")].add(remote)
            elif local in providers:
                handoffs[remote, row.get("remote_interface")].add(local)
        if kind == "wan_next_hop" and row.get("freshness") == "current":
            gateway = c.get("gateway") or row.get("remote_device")
            wan_links[row["local_device"], row.get("local_interface"), gateway, c.get("vdom"), c.get("vrf")] = row
        if kind not in ("route", "interface_configuration") or vdom is not None and vdom != c.get("vdom"):
            continue
        if c.get("admin_status") in ("disable", "disabled") or c.get("admin_status") == 2:
            continue
        for value in (c.get("subnet"), *(c.get("addresses") or ())):
            try:
                network = ip_network(value, strict=False)
            except ValueError:
                continue
            if address in network:
                scope = (row["local_device"], c.get("vdom"), c.get("vrf"))
                candidate = row if kind == "route" else {
                    **row, "relationship_type": "subnet_attachment",
                    "context": {**c, "subnet": str(network), "configured": True},
                }
                groups[scope].append((network.prefixlen, candidate))
    hops = []
    for candidates in groups.values():
        active = [record for record in candidates if not record[1]["context"].get("configured")
                  and record[1]["freshness"] == "current"]
        longer_configured = [record for record in candidates if record[1]["relationship_type"] == "subnet_attachment" and
                             record[1]["freshness"] == "current" and all(record[0] > route[0] for route in active)]
        available = active + longer_configured or candidates
        longest = max(prefix for prefix, _row in available)
        for prefix, row in available:
            c = row["context"]
            if prefix != longest or c.get("blackhole"):
                continue
            destination = f"ip:{address}"
            wan = wan_links.get((row["local_device"], row.get("local_interface"), c.get("gateway"), c.get("vdom"), c.get("vrf")))
            detail = {
                "subnet": c["subnet"], "gateway": c.get("gateway"), "vdom": c.get("vdom"), "vrf": c.get("vrf"),
                "configured": c.get("configured"), "remaining_hops": "unknown",
            }
            verified = inline.get((row["local_device"], row.get("local_interface")), ())
            if wan and len(verified) == 1:
                (provider, _port), _tap, _a, _b = next(iter(verified))
                hop = replace(_hop(row, destination, "logical", details={
                    **detail, "gateway_attachment": "candidate_on_verified_inline_wan",
                }), source_device=provider, source_interface=None, relationship="external_route")
            elif wan and row.get("local_interface") is not None and len(
                direct := handoffs[row["local_device"], row["local_interface"]]
            ) == 1:
                hop = replace(_hop(row, destination, "logical", details={
                    **detail, "gateway_attachment": "candidate_on_verified_wan",
                }), source_device=next(iter(direct)), source_interface=None, relationship="external_route")
            elif wan:
                reported = wan["remote_device"]
                provider = reported if reported != c.get("gateway") else f"isp:{reported}"
                hops.append(_hop(wan, provider, "logical", details=detail))
                hop = replace(_hop(row, destination, "logical", details=detail), source_device=provider,
                              source_interface=None, relationship="external_route")
            else:
                hop = _hop(row, destination, "logical", details=detail)
            hops.append(replace(hop, classification="inferred"))
    return hops


def _resolve(reference: str, names: dict[str, set[str]], interfaces: dict[str, dict[str, str]], *, allow_address: bool = False):
    def device_keys(value: str) -> set[str]:
        if value in names:
            return names[value]
        comparable = re.sub(r"[\s_-]+", " ", value)
        return {key for name, keys in names.items() if re.sub(r"[\s_-]+", " ", name) == comparable for key in keys}

    folded = identity(reference)
    direct = sorted(device_keys(folded))
    if len(direct) == 1:
        return direct[0], None, []
    if len(direct) > 1:
        return None, None, direct
    if "/" in folded:
        matches = []
        # A qualified device name can itself contain slashes, as can the interface name.
        for split in (index for index, char in enumerate(folded) if char == "/"):
            base, iface = folded[:split], folded[split + 1:]
            normalized = interface_alias(iface)
            matches.extend((key, normalized) for key in device_keys(base) if normalized in interfaces[key])
        if len(matches) == 1:
            key, iface = matches[0]
            return key, interfaces[key][iface], []
        return None, None, sorted({key for key, _iface in matches})
    else:
        iface = interface_alias(folded)
        matches = sorted(key for key, reported in interfaces.items() if iface in reported)
    if len(matches) == 1:
        return matches[0], interfaces[matches[0]][iface], []
    if allow_address and (address := _address(folded)):
        return f"ip:{address}", None, []
    return None, None, matches


def downstream(devices: dict[str, dict], start: str, limit: int = 100, *, evidence: list[dict] | None = None) -> list[str]:
    """Potential dependents from reported uplinks and legacy placement."""
    children = defaultdict(list)
    observed = defaultdict(set)
    for row in evidence or ():
        child, parent = row.get("local_device"), row.get("remote_device")
        if (child and parent and child != parent and row.get("freshness") == "current"
                and row.get("classification") in ("confirmed", "inferred")
                and row.get("relationship_type") in ("wireless_association", "controller_uplink")
                and not (row.get("context") or {}).get("competes_with_verified_cabling")):
            observed[child].add(parent)
    for key, node in devices.items():
        if key not in observed and node.get("link"):
            children[node["link"]].append(key)
    for child, parents in observed.items():
        for parent in parents:
            children[parent].append(child)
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


def measured_parents(roles: dict[str, str | None], evidence: list[dict], root: str) -> dict[str, tuple[str, bool]]:
    """{hub key: (parent hub key, verified)} from cables, neighbor reports and controller uplinks.

    Walks outward from the gateway and from each remote gateway, so an undirected cable gets its direction from
    where the network enters. Verified cables beat reports, and current reports beat stale ones. verified is True when
    a recorded cable makes the last connection.
    """
    leaves = {"isp", "endpoint"}
    edges: dict[str, list[tuple[str, tuple[int, int, int]]]] = defaultdict(list)

    def usable(row: dict) -> bool:
        context = row.get("context") or {}
        return (row.get("classification") in ("confirmed", "inferred") and row.get("freshness") in ("current", "stale")
                and context.get("layer") not in ("monitoring", "unknown") and not context.get("passive_capture_observation")
                and not context.get("competes_with_verified_cabling") and not context.get("address_disputed"))

    def connect(parent: str, child: str, cost: tuple[int, int, int]) -> None:
        if parent != child and parent in roles and child in roles and "isp" not in (roles[parent], roles[child]):
            edges[parent].append((child, cost))

    for row in evidence:
        kind, local, remote = row.get("relationship_type"), row.get("local_device"), row.get("remote_device")
        if kind not in ("physical_cabling", "protocol_adjacency", "controller_uplink") or not local or not remote or not usable(row):
            continue
        cost = (int(row["freshness"] == "stale"), int(kind != "physical_cabling"), 1)
        connect(remote, local, cost)
        if kind != "controller_uplink":  # A controller already says which end is the child.
            connect(local, remote, cost)
    for (local, _port), chains in _inline_connections(evidence).items():
        for (remote, _peer_port), _tap, _first, _second in chains:
            connect(local, remote, (0, 0, 1))
            connect(remote, local, (0, 0, 1))

    seeds = [root, *sorted(key for key, role in roles.items() if role == "remote_gateway" and key != root)]
    found: dict[str, tuple[str, bool]] = {}
    done: set[str] = set()
    queue = [((0, 0, 0), key, "", False) for key in seeds if key in roles]
    heapify(queue)
    while queue:
        cost, key, parent, verified = heappop(queue)
        if key in done:
            continue
        done.add(key)
        if parent:
            found[key] = (parent, verified)
        if roles.get(key) in leaves:
            continue
        for child, step in edges[key]:
            if child not in done:
                heappush(queue, (tuple(a + b for a, b in zip(cost, step, strict=True)), child, key, step[:2] == (0, 0)))
    return found


def cabled_hubs(roles: dict[str, str | None], evidence: list[dict]) -> dict[str, str]:
    """{device key: hub key} for each device whose recorded cable ends on exactly one hub."""
    found: dict[str, set[str]] = defaultdict(set)
    for row in evidence:
        if (row.get("relationship_type") != "physical_cabling" or row.get("classification") != "confirmed"
                or row.get("freshness") != "current"):
            continue
        for device, hub in ((row.get("local_device"), row.get("remote_device")), (row.get("remote_device"), row.get("local_device"))):
            if device and device not in roles and roles.get(hub, "endpoint") not in ("isp", "endpoint"):
                found[device].add(hub)
    return {device: next(iter(hubs)) for device, hubs in found.items() if len(hubs) == 1}


def monitored_devices(evidence: list[dict]) -> set[str]:
    """Devices the monitoring server reaches now, by its own ping or by a check that reports the host available."""
    found = set()
    for row in evidence:
        if row.get("freshness") != "current" or row.get("classification") not in ("confirmed", "inferred"):
            continue
        context = row.get("context") or {}
        if (row.get("relationship_type") == "monitoring_metric" and context.get("metric") == "icmpping"
                and context.get("value") == 1 and context.get("supported") is True
                or row.get("relationship_type") == "monitoring_host" and context.get("monitoring_enabled") is True
                and any(item.get("availability") == "available" for item in context.get("interfaces", ()))):
            found.add(row.get("local_device"))
    return found


def connectivity(devices: dict[str, dict], evidence: list[dict]) -> dict[str, str]:
    """Combine observed presence with current attachment evidence independently."""
    attached, link_down, monitored = set(), set(), monitored_devices(evidence)
    for row in evidence:
        if row.get("freshness") != "current" or row.get("classification") not in ("confirmed", "inferred"):
            continue
        context = row.get("context") or {}
        local, remote = row.get("local_device"), row.get("remote_device")
        if context.get("layer") == "monitoring" or context.get("competes_with_verified_cabling"):
            continue
        if remote and row.get("relationship_type") in (
            "physical_cabling", "protocol_adjacency", "controller_uplink", "wireless_association",
        ) and context.get("remote_device_resolution") not in ("ambiguous", "unresolved"):
            attached.update((local, remote))
        if row.get("relationship_type") == "unifi_device" and context.get("connected") is False:
            link_down.add(local)
    result = {}
    for key, device in devices.items():
        if device.get("status") == "online" or key in monitored:
            result[key] = "reachable" if key in attached or device.get("role") == "gateway" else "reachable_attachment_unresolved"
        elif key in link_down and key not in attached:
            result[key] = "reported_disconnected"
        elif device.get("status") in ("offline", "stale", "gone"):
            result[key] = "not_recently_observed"
        else:
            result[key] = "attachment_known" if key in attached else "unknown"
    return result


def trace_path(
    devices: dict[str, dict], evidence: list[dict], source: str, destination: str,
    *, layer: str = "combined", vlan: int | None = None, vdom: str | None = None,
) -> dict[str, Any]:
    """Return bounded paths with evidence and explicit gaps, without transmitting probes."""
    endpoints = TopologyEndpoints(devices, evidence)
    aliases = endpoints.redirects
    inventory = {key: item["interfaces"] for key, item in endpoints.entries.items()}
    evidence = [endpoints.project(collection_scope(row)) for row in evidence]
    span_destinations = {
        (row["remote_device"], str(row["remote_interface"]).casefold()) for row in evidence
        if row.get("relationship_type") == "span_observation" and row.get("source") == "manual_span"
        and row.get("classification") == "confirmed" and row.get("freshness") == "current"
        and row.get("remote_device") and row.get("remote_interface") is not None
        and (row.get("context") or {}).get("remote_interface_resolution") == "resolved"
    }
    # Exclude the canonical monitor socket before building physical and routed candidates.
    forwarding = [row for row in evidence if all(
        (row.get(f"{side}_device"), str(row.get(f"{side}_interface")).casefold()) not in span_destinations
        for side in ("local", "remote")
    )] if span_destinations else evidence
    inline = _inline_connections(forwarding)
    hops = _topology_hops(forwarding, inline, span_destinations)
    names = defaultdict(set)
    interfaces = defaultdict(dict)
    transit = {aliases.get(key, key) for key, node in devices.items()
               if node.get("role") in _ROLES or node.get("kind") == "hub" and node.get("role") not in ("endpoint", "remote_site")}
    address_ports = defaultdict(set)
    for alias, canonical in aliases.items():
        names[identity(alias)].add(canonical)
    for row in evidence:
        if row.get("relationship_type") == "identity_match" and row.get("freshness") == "current":
            if row.get("classification") in ("confirmed", "inferred") and row.get("remote_device"):
                if label := (row.get("context") or {}).get("label"):
                    names[identity(label)].add(row["remote_device"])
    for key, node in devices.items():
        canonical = aliases.get(key, key)
        for value in (key, node.get("name"), node.get("ip"), node.get("mac"), node.get("hostname"), node.get("fqdn")):
            if value:
                names[identity(str(value))].add(canonical)
        for iface in node.get("interfaces") or ():
            reported = iface.get("name") or iface.get("if_index")
            if reported is not None:
                index = iface.get("if_index")
                origin = iface.get("if_index_source") or iface.get("source")
                qualified = f"{origin}:if-index:{index}" if index is not None and origin else None
                for value in (iface.get("name"), index, qualified, iface.get("id"), *(iface.get("altnames") or ())):
                    if value is not None:
                        canonical_port, state = endpoints.interface(canonical, value)
                        if state == "resolved":
                            interfaces[canonical][interface_alias(value)] = str(canonical_port).casefold()
                        elif value == iface.get("if_index"):
                            known = [entry for entry in endpoints.inventory(canonical) if entry.get("if_index") == value]
                            if len(known) == 1 and not any(value in (entry.get("bridge_ports") or ()) for entry in endpoints.inventory(canonical)):
                                interfaces[canonical][str(value)] = str(reported).casefold()
    for row in evidence:
        key, kind = row.get("local_device"), row.get("relationship_type")
        if key and kind in ("virtual_host", "guest_placement", "tap_port", "tap_forwarding", "interface_inventory", "unifi_device",
                            "route", "interface_configuration", "virtual_bridge_membership"):
            context = row.get("context") or {}
            if node_name := context.get("name"):
                names[node_name.casefold()].add(key)
            if kind != "guest_placement":
                transit.add(key)
            if kind == "unifi_device":
                for value in (context.get("controller_name"), context.get("mac"), context.get("ip")):
                    if value and row["freshness"] == "current":
                        names[identity(value)].add(key)
    for key, items in inventory.items():
        canonical = aliases.get(key, key)
        for iface in items:
            for address in (iface.get("address"), *(iface.get("addresses") or ())):
                try:
                    host = str(ip_interface(address).ip)
                except ValueError:
                    continue
                names[host].add(canonical)
                if iface.get("name") is not None:
                    address_ports[canonical, host].add(str(iface["name"]).casefold())
            numbered = f"Port {iface['controller_port']}" if iface.get("controller_port") is not None else None
            for alias in (*tuple(iface.get("altnames") or ()), iface.get("name"), iface.get("alias"), iface.get("mac"), numbered):
                if alias is not None:
                    canonical_port, state = endpoints.interface(canonical, alias)
                    if state == "resolved":
                        interfaces[canonical][interface_alias(alias)] = str(canonical_port).casefold()
    for hop in hops:
        key, port = hop.source_device, hop.source_interface
        display_ref = identity(key)
        if display_ref not in names or key in devices:
            names[display_ref].add(key)
        if port is not None:
            interfaces[key].setdefault(interface_alias(port), str(port).casefold())
    for row in evidence:
        if row.get("relationship_type") == "vpn_tunnel" and row.get("remote_device"):
            key = row["remote_device"]
            names[identity(key)].add(key)
    def resolve(reference, allow_address=False):
        if reference in devices or reference in aliases:
            return aliases.get(reference, reference), None, []
        return _resolve(reference, names, interfaces, allow_address=allow_address)

    start, source_port, source_matches = resolve(source, allow_address=True)
    end, end_port, destination_matches = resolve(destination, allow_address=True)
    if not start or not end:
        return {
            "status": "ambiguous" if source_matches or destination_matches else "unknown_endpoint",
            "source_matches": source_matches[:20], "destination_matches": destination_matches[:20], "paths": [],
        }
    routers = {row["local_device"] for row in evidence if row.get("relationship_type") == "route"}
    routers.update(aliases.get(key, key) for key, node in devices.items() if node.get("role") in ("gateway", "router", "firewall"))
    if start not in routers and source_port is None and len(choices := address_ports[start, identity(source)]) == 1:
        source_port = next(iter(choices))
    if end not in routers and end_port is None and len(choices := address_ports[end, identity(destination)]) == 1:
        end_port = next(iter(choices))

    def endpoint_scope(key):
        if not key.startswith("ip:"):
            return "mapped"
        address = ip_address(key[3:])
        local = any(address in ip_network(subnet, strict=False) for subnet in local_subnets)
        return "unresolved_internal" if local or address.is_link_local or any(address in net for net in private_networks) else "external"

    local_subnets = set()
    for row in forwarding:
        if row.get("relationship_type") == "interface_configuration" and row.get("freshness") == "current":
            context = row.get("context") or {}
            if context.get("role") == "wan" or vdom is not None and context.get("vdom") not in (None, vdom):
                continue
            for value in [context.get("subnet"), *(context.get("addresses") or ())]:
                try:
                    local_subnets.add(ip_network(value, strict=False))
                except ValueError:
                    pass
    private_networks = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")))
    source_scope, destination_scope = endpoint_scope(start), endpoint_scope(end)
    providers = {aliases.get(key, key) for key, node in devices.items() if node.get("role") == "isp"}
    if layer != "physical" and end.startswith("ip:"):
        hops.extend(hop for hop in _routed_hops(forwarding, ip_address(end[3:]), vdom, inline, providers)
                    if destination_scope == "external" or hop.relationship == "subnet_attachment"
                    or (hop.detail or {}).get("subnet") not in ("0.0.0.0/0", "::/0"))
    if layer != "physical" and source_scope == "external":
        # The WAN route provides a candidate entry point. It describes egress, and cannot
        # establish the ingress interface or reverse traversal of the observed traffic.
        for hop in _routed_hops(forwarding, ip_address(start[3:]), vdom, inline, providers):
            if hop.relationship in ("wan_next_hop", "external_route"):
                reverse = hop.reverse()
                hops.append(replace(reverse, detail={**(reverse.detail or {}), "ingress_unverified": True}))
    transit.update(hop.destination_device for hop in hops if hop.destination_device.startswith("isp:"))
    transit.update(device for hop in hops if hop.relationship == "external_route"
                   for device in (hop.source_device, hop.destination_device) if not device.startswith("ip:"))
    policies = defaultdict(list)
    zones = defaultdict(set)
    interface_scopes = defaultdict(set)
    for row in evidence:
        context = row.get("context") or {}
        device = row["local_device"]
        scope = context.get("vdom"), context.get("vrf")
        if row["relationship_type"] == "policy_relationship":
            policies[device].append(row)
        elif row["relationship_type"] == "zone_membership":
            zones[device, context.get("vdom"), interface_alias(row["local_interface"])].add(context["zone"].casefold())
        elif row["relationship_type"] == "interface_configuration" and scope[0] and row.get("local_interface") is not None:
            interface_scopes[device, interface_alias(row["local_interface"])].add(scope)
    equivalents = defaultdict(list)
    ordered = sorted(hops, key=lambda h: (
        h.weight, h.source_device, h.destination_device, str(h.source_interface), str(h.destination_interface),
        -_observed(h), h.evidence_source or "",
    ))
    for hop in ordered:
        if layer != "combined" and hop.layer != layer:
            continue
        if vlan is not None and hop.vlan_ids and vlan not in hop.vlan_ids:
            continue
        if vdom is not None and (hop.detail or {}).get("vdom") not in (None, vdom):
            continue
        scope = (hop.detail or {}).get("vdom"), (hop.detail or {}).get("vrf")
        semantic = hop.layer if hop.layer in ("wireless", "virtual") else "routed" if hop.relationship in (
            "route", "subnet_attachment", "external_route", "wan_next_hop",
        ) else "forwarding"
        key = (hop.source_device, hop.destination_device, str(hop.source_interface).casefold(),
               str(hop.destination_interface).casefold(), scope, semantic, (hop.detail or {}).get("gateway"))
        equivalents[key].append(hop)
    paired = defaultdict(list)
    for key in equivalents:
        paired[key[:2] + key[4:]].append(key)
    for keys in paired.values():
        for key in keys:
            if "none" not in key[2:4] or key not in equivalents:
                continue
            precise = [other for other in keys if other in equivalents and other != key and
                       all(a == b or a == "none" for a, b in zip(key[2:4], other[2:4], strict=True)) and
                       other[2:4].count("none") < key[2:4].count("none")]
            if len(precise) == 1:
                equivalents[precise[0]].extend(equivalents.pop(key))
    graph = defaultdict(list)
    for matches in equivalents.values():
        first = matches[0]
        provenance = tuple({"source": hop.evidence_source, "relationship": hop.relationship, "observed_at": hop.observed_at,
                            "classification": hop.classification, "freshness": hop.freshness, "vlan_ids": hop.vlan_ids,
                            "source_interface": hop.source_interface, "destination_interface": hop.destination_interface}
                           for hop in matches[:12])
        graph[first.source_device].append(replace(
            first, observations=(*provenance, *first.observations)[:24], vlan_ids=tuple(sorted({vlan for hop in matches for vlan in hop.vlan_ids})),
            classification="conflicting" if any(h.classification == "conflicting" and h.freshness == "current" for h in matches)
            else first.classification,
        ))
    for edges in graph.values():
        edges.sort(key=lambda hop: hop.weight)

    sequence = count()
    pending = [(0, float("-inf"), next(sequence), start, source_port, (), frozenset({(start, source_port)}))]
    candidates = []
    seen_paths = set()
    visits = 0
    frontier: dict[str, dict] = {}
    while pending and len(candidates) < MAX_PATHS and visits < MAX_VISITS:
        score, oldest, _order, at, arrival, path, visited = heappop(pending)
        visits += 1
        if at == end and (end_port is None or arrival == end_port):
            use = tuple((hop.source_device, hop.source_interface, hop.destination_device, hop.destination_interface,
                         (hop.detail or {}).get("vdom"), (hop.detail or {}).get("vrf"), (hop.detail or {}).get("gateway")) for hop in path)
            if use not in seen_paths:
                seen_paths.add(use)
                gaps = ["forwarding_policy_unverified"]
                if any(hop.relationship == "protocol_adjacency" for hop in path):
                    gaps.append("protocol_adjacency_without_cable_verification")
                if any(hop.relationship == "controller_uplink" and hop.layer != "wireless" for hop in path):
                    gaps.append("controller_uplink_without_cable_verification")
                if any(hop.relationship in ("mac_reachability", "ip_reachability", "controller_client_port") for hop in path):
                    gaps.append("intermediate_hops_unverified")
                if any(hop.classification == "conflicting" for hop in path):
                    gaps.append("conflicting_evidence")
                if any(hop.freshness != "current" for hop in path):
                    gaps.append("stale_or_unknown_observation")
                if end.startswith("ip:"):
                    gaps.append("remaining_route_hops_unknown")
                if any((hop.detail or {}).get("gateway_attachment") for hop in path):
                    gaps.append("wan_gateway_identity_unverified")
                if "unresolved_internal" in (source_scope, destination_scope):
                    gaps.append("internal_endpoint_unresolved")
                if any((hop.detail or {}).get("ingress_unverified") for hop in path):
                    gaps.append("external_ingress_unverified")
                if any("unresolved" in (hop.detail or {}).values() for hop in path):
                    gaps.append("interface_membership_unresolved")
                if any(hop.source_interface is None or hop.destination_interface is None for hop in path):
                    gaps.append("interface_evidence_incomplete")
                if vlan is not None and any(not hop.vlan_ids for hop in path):
                    gaps.append("vlan_coverage_incomplete")
                policy_candidates = []
                for previous, following in zip(path, path[1:]):
                    device = following.source_device
                    if previous.source_device == device or following.destination_device == device:
                        continue
                    ingress, egress = previous.destination_interface, following.source_interface
                    if ingress is None or egress is None:
                        continue
                    for row in policies[device]:
                        c = row["context"]
                        policy_vdom = c.get("vdom")
                        if vdom is not None and policy_vdom != vdom or (following.detail or {}).get("vdom") not in (None, policy_vdom):
                            continue
                        origin = {str(ingress).casefold(), *zones[device, policy_vdom, interface_alias(ingress)]}
                        target = {str(egress).casefold(), *zones[device, policy_vdom, interface_alias(egress)]}
                        if (origin | {"any"}) & {name.casefold() for name in c.get("source_interfaces", ())} and (
                            target | {"any"}) & {name.casefold() for name in c.get("destination_interfaces", ())}:
                            policy_candidates.append({"device": device, "ingress": ingress, "egress": egress, "vdom": policy_vdom,
                                                      "policy_id": c.get("policy_id"), "name": c.get("name"),
                                                      "configured_action": c.get("policy_action"), "configured_status": c.get("policy_status"),
                                                      "freshness": row["freshness"], "source": row["source"], "observed_at": row.get("observed_at")})
                candidates.append({"hops": [asdict(hop) for hop in path], "unknowns": gaps, "policy_candidates": policy_candidates[:20],
                                   "evidence_cost": score, "layers": list(dict.fromkeys(hop.layer for hop in path))})
            continue
        if path and at not in frontier and len(frontier) < 20:
            frontier[at] = {"device": at, "arrival_interface": arrival, "preceding_device": path[-1].source_device}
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
            if arrival is not None and outgoing is not None and at in routers and hop.relationship != "tap_forwarding":
                incoming_scopes = interface_scopes.get((at, interface_alias(arrival)))
                outgoing_scopes = interface_scopes.get((at, interface_alias(outgoing)))
                previous_scope = (path[-1].detail or {}) if path else {}
                next_scope = hop.detail or {}
                if any(previous_scope.get(field) is not None and next_scope.get(field) is not None
                       and previous_scope[field] != next_scope[field] for field in ("vdom", "vrf")):
                    continue
                scoped = (next_scope.get("vdom") or previous_scope.get("vdom"), next_scope.get("vrf"))
                if incoming_scopes and outgoing_scopes and not any(
                    all(value is None or owner is None or owner == value for owner, value in zip(scope, scoped, strict=True))
                    for scope in incoming_scopes & outgoing_scopes
                ):
                    continue
            state = (hop.destination_device, incoming)
            if state in visited or len(pending) >= MAX_VISITS:
                continue
            if hop.destination_device != at and any(key == hop.destination_device for key, _port in visited):
                continue
            oldest_evidence = max(oldest, -_observed(hop))
            heappush(pending, (score + hop.weight, oldest_evidence, next(sequence), *state, (*path, hop), visited | {state}))
    states = connectivity(devices, evidence)
    return {
        "status": "candidate" if candidates else "unknown_path", "source": start, "destination": end,
        "paths": candidates, "source_scope": source_scope, "destination_scope": destination_scope,
        "bounded": bool(pending and (visits >= MAX_VISITS or len(candidates) >= MAX_PATHS)),
        "potential_dependents": downstream(devices, end, 50, evidence=evidence),
        "source_connectivity": states.get(start, "unknown"), "destination_connectivity": states.get(end, "unknown"),
        "dependency_basis": "layout", "policy_reachability": "unverified",
        "unresolved": [] if candidates else ["no_evidence_chain_for_selected_endpoints"],
        "gap": None if candidates else {
            "from_device": start, "to_device": end,
            "from_interface": source_port, "to_interface": end_port,
            "scope": "external_boundary" if "external" in (source_scope, destination_scope) else "internal_topology",
            "reachable": list(frontier.values()),
        },
    }
