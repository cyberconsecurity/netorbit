"""One identity per device across layers, with the evidence for each merge. Pure Python.

A merge needs a unique hardware address or a unique current IP address. A shared name only makes a
candidate. Everything left over is reported as unresolved instead of being guessed.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from .physical import identity
from .snmp import parse_mac
from .topology import RelationshipEvidence

SOURCE = "atlas_identity"
MAX_IDENTITIES = 512


def guest_aliases(rows: Iterable[dict], endpoints: dict[str, list[str]]) -> dict[str, str]:
    """{map device: Proxmox guest} where one current guest NIC and one endpoint share a MAC."""
    claims: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["relationship_type"] == "virtual_interface" and row["freshness"] == "current":
            if mac := parse_mac(row["context"].get("mac")):
                claims[mac].add(row["local_device"])
    found: dict[str, set[str]] = defaultdict(set)
    for mac, guests in claims.items():
        keys = endpoints.get(mac, ())
        if len(keys) == len(guests) == 1:
            found[keys[0]].update(guests)
    return {key: next(iter(guests)) for key, guests in found.items() if len(guests) == 1}


def parse_interface_map(text: str | None) -> dict[str, str]:
    """Operator mapping written as "monitored name = port name", separated by commas or semicolons."""
    out = {}
    for part in (text or "").replace(";", ",").split(",")[:64]:
        left, separator, right = part.partition("=")
        if separator and left.strip() and right.strip():
            out[left.strip().casefold()] = right.strip()
    return out


def canonical_aliases(rows: Iterable[dict]) -> dict[str, str]:
    """Resolve consistent evidence chains. A conflict or cycle leaves its origins distinct."""
    claims = defaultdict(set)
    blocked = set()
    for row in rows:
        local, remote = row.get("local_device"), row.get("remote_device")
        kind, context = row.get("relationship_type"), row.get("context") or {}
        if kind == "tap_port" and (management := context.get("management_node_key")):
            claims[management].add(local)
        if kind != "identity_match" or row.get("freshness") != "current":
            continue
        if row.get("classification") == "conflicting":
            blocked.add(local)
        elif remote and row.get("classification") in ("confirmed", "inferred"):
            claims[local].add(remote)
    aliases = {key: next(iter(targets)) for key, targets in claims.items() if len(targets) == 1 and key not in blocked}
    resolved = {}
    for key in aliases:
        seen = {key}
        target = aliases[key]
        while target in aliases and target not in seen:
            seen.add(target)
            target = aliases[target]
        if target not in seen and target not in blocked:
            resolved[key] = target
    return resolved


def reconcile_identities(
    nodes: dict[str, dict[str, Any]], evidence: list[dict], redirects: dict[str, str],
) -> list[RelationshipEvidence]:
    """Rows that tie another key for a device to its canonical key, or say why that is not possible.

    nodes: {key: {"mac", "ip", "names", "label"}}
    redirects: map devices already proven to be a Proxmox host or guest by a unique MAC
    """
    by_ip, by_mac, by_name = (defaultdict(set) for _ in range(3))
    for key, node in nodes.items():
        if node.get("ip"):
            by_ip[identity(node["ip"])].add(key)
        if mac := parse_mac(node.get("mac")):
            by_mac[mac].add(key)
        for name in node.get("names") or ():
            if name:
                normalized = identity(str(name))
                by_name[normalized].add(key)
                if "." in normalized and not normalized[0].isdigit():
                    by_name[normalized.split(".", 1)[0]].add(key)
    rows: dict[str, RelationshipEvidence] = {}

    def record(alias: str, target: str | None, classification: str, observed: dict | None = None, **context: Any) -> None:
        if alias == target or alias in rows or len(rows) >= MAX_IDENTITIES:
            return
        rows[alias] = RelationshipEvidence(
            alias, None, None, "identity_match", SOURCE, (observed or {}).get("observed_at"),
            (observed or {}).get("freshness", "current"), classification, target, None, {"layer": "identity", **context},
        )

    for key, target in redirects.items():
        record(key, target, "confirmed", basis="unique MAC address", label=nodes.get(key, {}).get("label"))

    controller: dict[str, dict] = {}
    for row in evidence:
        if row["relationship_type"] != "unifi_device":
            continue
        mac = row["context"]["mac"]
        # The same device can appear in two controllers. Keep the freshest report.
        if mac not in controller or controller[mac]["freshness"] != "current" and row["freshness"] == "current":
            controller[mac] = row
    owners: dict[str, str] = {}
    for mac, row in controller.items():
        context, key = row["context"], row["local_device"]
        label, address = context.get("controller_name") or context.get("model"), context.get("ip")
        if not key.startswith("unifi:"):
            owners[mac] = key
            continue
        matches = by_ip.get(identity(address), set()) if address and row["freshness"] == "current" else set()
        named = by_name.get((context.get("controller_name") or "").casefold(), set())
        if len(matches) == 1:
            peer = next(iter(matches))
            other = parse_mac(nodes[peer].get("mac"))
            if other in controller and other != mac:
                record(key, None, "conflicting", row, label=label, ip=address, candidates=[peer],
                       reason="address_belongs_to_another_controller_device")
                owners[mac] = key
            else:
                record(key, peer, "inferred", row, basis="unique current IP address", label=label, ip=address)
                owners[mac] = peer
        else:
            candidates = sorted(matches | named)[:8]
            record(key, None, "unknown", row, label=label, ip=address, mac=mac, candidates=candidates,
                   reason="several_devices_use_this_address" if matches else "same_name_only" if named else "not_on_the_map")
            owners[mac] = key
    bssid_claims = defaultdict(set)
    for mac, owner in owners.items():
        row = controller[mac]
        if mac not in by_mac and row["freshness"] == "current":
            record(mac, owner, "confirmed", row, basis="controller hardware address", label=row["context"].get("controller_name"))
        for network in row["context"].get("networks") or ():
            bssid = network.get("bssid")
            if bssid and bssid != mac and bssid not in by_mac and row["freshness"] == "current":
                bssid_claims[bssid].add(owner)
    for bssid, peers in bssid_claims.items():
        if len(peers) == 1:
            record(bssid, next(iter(peers)), "confirmed", basis="access point BSSID")
        else:
            record(bssid, None, "conflicting", candidates=sorted(peers)[:8], reason="several_devices_report_this_radio")

    advertised = defaultdict(list)
    for row in evidence:
        if row["relationship_type"] != "protocol_adjacency":
            continue
        peer, context = row["remote_device"], row["context"]
        if not peer or peer in nodes or peer in rows or peer.startswith(("proxmox:", "tap:", "unifi:")):
            continue
        advertised[peer].append(row)
    for peer, reports in advertised.items():
        sources = [row for row in reports if row["freshness"] == "current"]
        candidates, located = set(), set()
        for row in sources:
            context = row["context"]
            for name in (context.get("system_name"), peer):
                if name:
                    candidates.update(by_name.get(identity(name), ()))
            if address := context.get("management_ip"):
                located.update(by_ip.get(identity(address), ()))
            for mac in (parse_mac(peer), parse_mac(context.get("chassis_id"))):
                if mac:
                    located.update(by_mac.get(mac, ()))
        best = max(sources or reports, key=lambda row: row.get("observed_at") or "")
        context = best["context"]
        fields = {"label": context.get("system_name"), "ip": context.get("management_ip"),
                  "mac": parse_mac(peer), "candidates": sorted(candidates | located)[:8]}
        if len(located) == 1:
            record(peer, next(iter(located)), "inferred", best, basis="LLDP chassis or management address", **fields)
        elif located:
            record(peer, None, "conflicting", best, reason="neighbor_identity_conflict", **fields)
        else:
            record(peer, None, "unknown", best, reason="same_name_only" if candidates else "neighbor_not_on_the_map", **fields)
    return list(rows.values())
