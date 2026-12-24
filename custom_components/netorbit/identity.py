"""One identity per device across layers, with the evidence for each merge. Pure Python.

A merge needs a unique hardware address or a unique current IP address. A shared name only makes a
candidate. Everything left over is reported as unresolved instead of being guessed.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from .physical import PhysicalEndpoints, identity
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


def host_aliases(rows: Iterable[dict], endpoints: dict[str, list[str]]) -> dict[str, tuple[str, str]]:
    """{map device: (Proxmox host, address)} where one host reports an address that one endpoint uses now.

    endpoints: {address: [map device keys]}
    """
    claims: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["freshness"] != "current" or row["relationship_type"] not in ("virtual_host", "virtual_host_interface"):
            continue
        context = row["context"]
        for value in (context.get("ip"), *(context.get("addresses") or ())):
            if value:
                claims[str(value).split("/", 1)[0]].add(row["local_device"])
    found: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for address, hosts in claims.items():
        keys = endpoints.get(address, ())
        if len(keys) == len(hosts) == 1:
            found[keys[0]].add((next(iter(hosts)), address))
    return {key: min(matches) for key, matches in found.items() if len({host for host, _ in matches}) == 1}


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
    preferred = dict(redirects)

    def hardware(value: Any) -> str | None:
        mac = parse_mac(value)
        return mac if mac and not int(mac[:2], 16) & 1 and mac != "00:00:00:00:00:00" else None

    for key, node in nodes.items():
        for address in (node.get("ip"), *(node.get("ips") or ())):
            if address:
                by_ip[identity(address)].add(key)
        for value in (node.get("mac"), *(node.get("macs") or ())):
            if mac := hardware(value):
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

    verified_names = defaultdict(set)
    for key, node in nodes.items():
        for name in node.get("verified_names") or ():
            if name:
                verified_names[identity(name)].add(key)

    for key, target in redirects.items():
        record(key, target, "confirmed", basis="unique MAC address", label=nodes.get(key, {}).get("label"))

    # A legacy auto-promoted hub can coexist with the operator's inventory record.
    # Prefer the one explicit owner only when the current hardware evidence agrees.
    for key, node in nodes.items():
        mac = hardware(node.get("mac"))
        owners = {peer for peer in by_mac.get(mac, set()) - {key} if nodes[peer].get("managed")}
        if key in preferred or not mac or not node.get("managed") or node.get("operator_managed") or len(owners) != 1:
            continue
        target = next(iter(owners))
        explicit = nodes[target]
        serials = {s.casefold() for s in (node.get("serial"), explicit.get("serial")) if s}
        if explicit.get("operator_managed") and len(serials) <= 1 and key not in preferred.values():
            preferred[key] = target
            record(key, target, "confirmed", basis="operator inventory with matching hardware address", mac=mac, label=node.get("label"))

    # A discovered endpoint can be a managed device observed through another interface.
    # Each MAC must point to the same inventory owner across all of the endpoint's evidence.
    for key, node in nodes.items():
        if key in preferred or node.get("managed") or not (mac := hardware(node.get("mac"))):
            continue
        owners = {peer for peer in by_mac[mac] - {key} if nodes[peer].get("managed")}
        if len(owners) == 1:
            target = next(iter(owners))
            if target not in preferred:
                preferred[key] = target
                record(key, target, "confirmed", basis="managed interface MAC address", mac=mac,
                       label=node.get("label"))
        elif owners:
            record(key, None, "conflicting", mac=mac, label=node.get("label"), candidates=sorted(owners)[:8],
                   reason="several_devices_report_this_interface_mac")

    def canonical(keys):
        return {preferred.get(key, key) for key in keys}

    managed_addresses = defaultdict(set)
    for key, node in nodes.items():
        for value in node.get("managed_ips") or ():
            if value:
                managed_addresses[identity(value)].add(key)
    for address, owners in managed_addresses.items():
        peers = canonical(by_ip[address])
        if len(owners) == 1:
            target = next(iter(owners))
            remaining = peers - {target}
            # A current interface assignment can explain a discovered endpoint with that
            # address. Competing infrastructure owners and incompatible MACs stay visible.
            if len(remaining) == 1:
                key = next(iter(remaining))
                mac = hardware(nodes[key].get("mac"))
                reported_macs = {hardware(value) for value in nodes[target].get("macs") or ()} - {None}
                if key not in rows and not nodes[key].get("managed") and (not mac or not reported_macs or mac in reported_macs):
                    preferred[key] = target
                    record(key, target, "inferred", basis="current managed interface address", ip=address)
                    remaining.clear()
            if not remaining:
                record(address, target, "confirmed", basis="reported managed address ownership", ip=address)
                continue
        record(address, None, "conflicting", ip=address, candidates=sorted(owners | peers)[:8],
               reason="several_devices_use_this_address")

    controller: dict[str, list[dict]] = defaultdict(list)
    controller_addresses = defaultdict(set)
    for row in evidence:
        if row["relationship_type"] != "unifi_device":
            continue
        mac = hardware(row["context"].get("mac"))
        if not mac:
            continue
        controller[mac].append(row)
        if row["freshness"] == "current" and (address := row["context"].get("ip")):
            controller_addresses[identity(address)].add(mac)
    owners: dict[str, str] = {}
    for mac, reports in controller.items():
        row = max(reports, key=lambda report: (report["freshness"] == "current", report.get("observed_at") or ""))
        context, key = row["context"], row["local_device"]
        label, address = context.get("controller_name") or context.get("model"), context.get("ip")
        if not key.startswith("unifi:"):
            owners[mac] = key
            continue
        current = row["freshness"] == "current"
        matches = canonical({
            candidate for report in reports if report["freshness"] == "current" and report["context"].get("ip")
            and len(controller_addresses[identity(report["context"]["ip"])]) == 1
            for candidate in by_ip.get(identity(report["context"]["ip"]), ())
        })
        mac_matches = canonical(by_mac.get(mac, ())) if current else set()
        name = identity(context.get("controller_name") or "")
        named = by_name.get(name, set())
        verified = canonical(verified_names.get(identity(key), set()) | verified_names.get(name, set()))
        if current and verified:
            supported = verified | mac_matches | matches
            if len(supported) == 1:
                owners[mac] = next(iter(supported))
                record(key, owners[mac], "confirmed", row, basis="operator-verified alias", label=label, ip=address, mac=mac)
            else:
                owners[mac] = key
                record(key, None, "conflicting", row, label=label, ip=address, mac=mac,
                       candidates=sorted(supported)[:8], reason="verified_alias_conflict")
            continue
        if len(mac_matches) == 1 and (not matches or matches <= mac_matches):
            peer = next(iter(mac_matches))
            record(key, peer, "confirmed", row, basis="controller hardware address", label=label, ip=address, mac=mac)
            owners[mac] = peer
        elif mac_matches:
            record(key, None, "conflicting", row, label=label, ip=address, mac=mac,
                   candidates=sorted(matches | mac_matches)[:8], reason="controller_address_conflict")
            owners[mac] = key
        elif len(matches) == 1:
            peer = next(iter(matches))
            other = hardware(nodes[peer].get("mac"))
            if other and other != mac and (other in controller or peer not in named):
                record(key, None, "conflicting", row, label=label, ip=address, mac=mac, candidates=[peer],
                       reason="controller_address_conflict")
                owners[mac] = key
            else:
                record(key, peer, "inferred", row, basis="unique current IP address", label=label, ip=address)
                owners[mac] = peer
        else:
            candidates = sorted(matches | named)[:8]
            if candidates:
                record(key, None, "unknown", row, label=label, ip=address, mac=mac, candidates=candidates,
                       reason="several_devices_use_this_address" if matches else "same_name_only")
            owners[mac] = key
    bssid_claims = defaultdict(set)
    for mac, owner in owners.items():
        for row in controller[mac]:
            if row["freshness"] != "current":
                continue
            if mac not in by_mac:
                record(mac, owner, "confirmed", row, basis="controller hardware address", label=row["context"].get("controller_name"))
            for network in row["context"].get("networks") or ():
                bssid = hardware(network.get("bssid"))
                if bssid and bssid != mac and bssid not in by_mac:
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
        candidates, located, verified = set(), set(), set()
        for row in sources:
            context = row["context"]
            for name in (context.get("system_name"), peer):
                if name:
                    candidates.update(canonical(by_name.get(identity(name), ())))
                    verified.update(verified_names.get(identity(name), ()))
            if address := context.get("management_ip"):
                located.update(canonical(by_ip.get(identity(address), ())))
            for mac in (hardware(peer), hardware(context.get("chassis_id"))):
                if mac:
                    located.update(canonical(by_mac.get(mac, ())))
                    if mac in owners:
                        located.add(owners[mac])
        best = max(sources or reports, key=lambda row: row.get("observed_at") or "")
        context = best["context"]
        fields = {"label": context.get("system_name"), "ip": context.get("management_ip"),
                  "mac": hardware(peer), "candidates": sorted(candidates | located | verified)[:8],
                  "identifier_scope": "local" if located or verified else "unresolved"}
        supported = located | verified
        if len(supported) == 1:
            record(peer, next(iter(supported)), "inferred" if located else "confirmed", best,
                   basis="LLDP chassis or management address" if located else "operator-verified hostname alias", **fields)
        elif supported:
            record(peer, None, "conflicting", best, reason="neighbor_identity_conflict", **fields)
        else:
            record(peer, None, "unknown", best, reason="same_name_only" if candidates else "neighbor_not_on_the_map", **fields)
    for mac, keys in by_mac.items():
        peers = canonical(keys)
        if len(peers) == 1 and mac not in nodes:
            target = next(iter(peers))
            if parse_mac(target) == mac:
                record(mac, target, "confirmed", basis="canonical MAC spelling")
    for name, targets in verified_names.items():
        peers = canonical(by_name.get(name, ())) | targets
        if len(peers) == 1:
            record(name, next(iter(peers)), "confirmed", basis="operator-verified hostname alias", label=name)
        else:
            record(name, None, "conflicting", label=name, candidates=sorted(peers)[:8], reason="verified_alias_conflict")
    return list(rows.values())


class TopologyEndpoints(PhysicalEndpoints):
    """Canonical endpoints for published evidence, collectors and candidate paths."""

    def __init__(self, devices: dict[str, dict], evidence: list[dict]) -> None:
        entries = {key: {**node, "interfaces": list(node.get("interfaces") or ())}
                   for key, node in devices.items()}
        for row in evidence:
            key, kind = row.get("local_device"), row.get("relationship_type")
            context = row.get("context") or {}
            port = row.get("local_interface")
            if key and port is not None and kind in ("virtual_interface", "virtual_host_interface",
                    "interface_configuration", "interface_inventory", "unifi_port", "tap_port"):
                entry = entries.setdefault(key, {"interfaces": []})
                entry["interfaces"].append({
                    **context, "name": port, "alias": context.get("alias") or context.get("description"),
                    **({"mac": context.get("port_mac")} if kind == "unifi_port" else {}),
                    "controller_port": context.get("port") if kind == "unifi_port" else None,
                    "altnames": [*(context.get("altnames") or ()), context.get("guest_name")],
                    "freshness": row.get("freshness"),
                })
        aliases = canonical_aliases(evidence)
        mac_keys = defaultdict(set)
        for key in entries:
            if mac := parse_mac(key):
                mac_keys[mac].add(aliases.get(key, key))
        for row in evidence:
            for field in ("local_device", "remote_device"):
                ref = row.get(field)
                mac = parse_mac(ref)
                owners = mac_keys.get(mac, ())
                if mac and ref != mac and ref not in entries and ref not in aliases and len(owners) <= 1:
                    aliases[ref] = next(iter(owners)) if owners else mac
        super().__init__(entries, aliases)
        self._resolved_ports: dict[tuple, tuple] = {}

    def endpoint(self, key: str | None, port: str | int | None) -> tuple:
        device = self.redirects.get(key, key)
        if device is None or port is None:
            return device, port
        pair = device, port
        if pair not in self._resolved_ports:
            self._resolved_ports[pair] = self.interface(device, port)
        return device, self._resolved_ports[pair][0]

    def project(self, row: dict, *, annotate: bool = False) -> dict:
        """Keep reported identifiers in evidence and publish the resolved pair additively."""
        fields = {}
        context = row.get("context") or {}
        for side in ("local", "remote"):
            device, port = row.get(f"{side}_device"), row.get(f"{side}_interface")
            # History can retain prior names. Bind a historical ifIndex only through its
            # captured interface ID, or leave the reported identifier intact.
            unresolved_history = False
            if side == "local" and context.get("interface_id"):
                ref = context["interface_id"]
                owner = self.redirects.get(device, device)
                if any(ref in (info.get("id"), info.get("interface_id")) for info in self.inventory(owner)):
                    port = ref
                else:
                    unresolved_history = row.get("freshness") == "stale"
            key, name = (self.redirects.get(device, device), port) if unresolved_history else self.endpoint(device, port)
            for field, value in (("device", key), ("interface", name)):
                name_key = f"{side}_{field}"
                if value != row.get(name_key):
                    fields[name_key] = value
        if not fields:
            return row
        if annotate:
            return {**row, "context": {**context, "canonical_endpoints": fields}}
        return {**row, **fields}
