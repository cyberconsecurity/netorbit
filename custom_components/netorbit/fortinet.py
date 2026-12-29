"""FortiSwitches managed by a FortiGate (FortiLink), read from the FortiGate's REST API.

FortiLink-managed switches don't answer SNMP, and the FortiGate doesn't pass their MAC tables through SNMP either,
so NetOrbit asks the FortiGate. Two read-only monitor endpoints are enough:

* ``/api/v2/monitor/switch-controller/managed-switch/status``: the switches, their ports (link state, speed) and
  how they connect: a port with ``fortilink_port`` leads to the FortiGate, a port with ``isl_peer_device_name``
  leads to another switch.
* ``/api/v2/monitor/switch-controller/detected-device``: every MAC address with the switch and port it was seen on.

Pure: no Home Assistant imports, so it is easy to test. The HTTP calls live in the coordinator.
"""

from __future__ import annotations

from ipaddress import ip_address, ip_interface, ip_network
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from .logic import normalize_mac

STATUS_PATH = "/api/v2/monitor/switch-controller/managed-switch/status"
DEVICES_PATH = "/api/v2/monitor/switch-controller/detected-device"
MAX_VDOMS = 4
MAX_LOGICAL_ROWS = 512

# CMDB reads request an allowlist of fields. In particular, interface configuration can
# contain unrelated settings for dial-up WAN authentication.
LOGICAL_READS = {
    "fortigate_interface_config": ("/api/v2/cmdb/system/interface", {
        "format": "name|vdom|alias|type|status|mode|ip|secondary-IP|secondaryip|ipv6|interface|vlanid|member|fortilink|role|vrf|snmp-index|allowaccess",
    }),
    "fortigate_hardware_switches": ("/api/v2/cmdb/system/virtual-switch", {"format": "name|physical-switch|port"}),
    "fortigate_zones": ("/api/v2/cmdb/system/zone", {"format": "name|interface"}),
    "fortigate_policies": ("/api/v2/cmdb/firewall/policy", {
        "format": "policyid|name|srcintf|dstintf|action|status|srcaddr|dstaddr|service|schedule|groups|users|fsso-groups"
                  "|internet-service|internet-service-src|srcaddr-negate|dstaddr-negate|service-negate",
    }),
    "fortigate_virtual_ips": ("/api/v2/cmdb/firewall/vip", {
        "format": "name|status|type|extip|extintf|mappedip|portforward|protocol|extport|mappedport",
    }),
    "fortigate_virtual_ip_groups": ("/api/v2/cmdb/firewall/vipgrp", {"format": "name|member"}),
    "fortigate_static_routes": ("/api/v2/cmdb/router/static", {
        "format": "seq-num|status|dst|dstaddr|gateway|device|distance|priority|blackhole|vrf",
    }),
    "fortigate_ipv4_routes": ("/api/v2/monitor/router/ipv4", {"count": MAX_LOGICAL_ROWS + 1}),
    "fortigate_ipv6_routes": ("/api/v2/monitor/router/ipv6", {"count": MAX_LOGICAL_ROWS + 1}),
    "fortigate_ipsec_config": ("/api/v2/cmdb/vpn.ipsec/phase1-interface", {
        "format": "name|interface|type|ip-version|remote-gw|remote-gw6|remotegw-ddns",
    }),
    "fortigate_ipsec_status": ("/api/v2/monitor/vpn/ipsec", {}),
    "fortiswitch_port_config": ("/api/v2/cmdb/switch-controller/managed-switch", {"format": "switch-id|ports"}),
}

# The ways to manage the firewall itself. Ping and the switch and access point protocols are left out.
ADMIN_ACCESS = {"https", "http", "ssh", "telnet", "snmp"}

_PORT_RE = re.compile(r"^port(\d+)$", re.IGNORECASE)


@dataclass
class FortiSwitch:
    serial: str
    name: str
    model: str | None = None
    ip: str | None = None
    os_version: str | None = None
    connected: bool = True
    vdom: str | None = None
    switch_id: str | None = None
    parent: str | None = None  # serial of the switch above it; None when it hangs off the FortiGate itself
    uplink: int | None = None  # the port leading towards the FortiGate
    down: dict[int, str] = field(default_factory=dict)  # port -> serial of a switch below it on that port
    ports: dict[int, dict[str, Any]] = field(default_factory=dict)  # port -> {"name", "speed", "up"}
    interfaces: dict[str, dict[str, Any]] = field(default_factory=dict)
    table: dict[str, int] = field(default_factory=dict)  # mac -> edge port
    adjacencies: list[dict[str, Any]] = field(default_factory=list)
    learned: list[dict[str, Any]] = field(default_factory=list)


def port_number(name: Any) -> int | None:
    """"port23" -> 23. Other interfaces (trunks, internal) have no number."""
    m = _PORT_RE.match(str(name or "").strip())
    return int(m.group(1)) if m else None


def _results(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        payload = payload.get("results")
    return [r for r in payload or [] if isinstance(r, dict)] if isinstance(payload, list) else []


def valid_monitor_response(payload: Any, result_type: type) -> bool:
    """FortiOS can return an API failure inside an HTTP response."""
    if isinstance(payload, dict):
        if payload.get("status", "success") != "success" or payload.get("http_status", 200) != 200:
            return False
        payload = payload.get("results")
    return isinstance(payload, result_type)


def parse_vdoms(value: Any) -> list[str]:
    """Normalize explicitly named scopes without enabling wildcard or global access."""
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list) or any(not isinstance(name, str) for name in value):
        raise ValueError("invalid VDOM list")
    names = list(dict.fromkeys(name.strip() for name in value if name.strip()))
    if len(names) > MAX_VDOMS or any(
        len(name) > 31 or name.casefold() in {"global", "*"} or any(not char.isprintable() for char in name)
        for name in names
    ):
        raise ValueError("invalid VDOM list")
    return names


def logical_read_path(source: str, vdom: str | None) -> str:
    path, params = LOGICAL_READS[source]
    return f"{path}?{urlencode({**params, **({'vdom': vdom} if vdom else {})})}"


def _names(value: Any, key: str = "name") -> list[str]:
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(
        name for item in value if (name := _text(item.get(key) or item.get("name") if isinstance(item, dict) else item))))


def tunnel_state(config: dict[str, Any], live: list[dict[str, Any]], configured: set[str]) -> str:
    """How much of a configured tunnel is up, from the FortiGate's live tunnels.

    A dial-up tunnel is a template. Each connected peer is a live tunnel of its own, named after it with a number, and the
    template may be listed too, always down.
    """
    name, dialup = config["name"], config.get("gateway_type") == "dynamic"
    peers = [row for row in live if row["name"] != name and row["name"] not in configured and (
        row.get("parent") == name or dialup and re.fullmatch(re.escape(name) + r"_\d+", row["name"]))]
    rows = peers or [row for row in live if row["name"] == name]
    if dialup and not any(row["selectors_up"] for row in rows):
        return "not connected"
    if not rows:
        return "unknown"
    up, total = sum(row["selectors_up"] for row in rows), sum(row["selectors"] for row in rows)
    return "down" if not up else "up" if up == total else "partly up"


def _network(value: Any, *, interface: bool = False) -> tuple[str | None, str | None]:
    if not isinstance(value, str) or not value.strip():
        return None, None
    normalized = "/".join(value.split())
    try:
        if interface:
            if "/" not in normalized:
                return None, None
            ip = ip_interface(normalized)
            return (None, None) if ip.ip.is_unspecified else (str(ip), str(ip.network))
        return None, str(ip_network(normalized, strict=False))
    except ValueError:
        return None, None


def _address(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        ip = ip_address(value)
    except ValueError:
        return None
    return None if ip.is_unspecified else str(ip)


def _nonnegative(value: Any) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _switch_port_config(row: dict[str, Any], vdom: str | None) -> list[dict[str, Any]] | None:
    serial, ports = _text(row.get("switch-id")), row.get("ports", [])
    if not serial or not isinstance(ports, list) or len(ports) > MAX_LOGICAL_ROWS:
        return None
    out = []
    for port in ports:
        if not isinstance(port, dict) or not (name := _text(port.get("port-name"))):
            return None
        out.append({
            "name": name, "serial": serial, "collection_vdom": vdom, "interface_type": _text(port.get("type")),
            "admin_status": _text(port.get("status")), "configured_speed": _speed_setting(port.get("speed")),
            "native_vlan": _text(port.get("vlan")),
            "allowed_vlans": _names(port.get("allowed-vlans"), "vlan-name"),
            "untagged_vlans": _names(port.get("untagged-vlans"), "vlan-name"),
            "allowed_vlans_all": port.get("allowed-vlans-all") == "enable",
            "members": _names(port.get("members")), "isl_trunk": _text(port.get("isl-local-trunk-name")),
        })
    return out or [{"serial": serial, "name": None, "collection_vdom": vdom}]


def _interface_addresses(row: dict) -> list[str]:
    secondary = row.get("secondaryip")
    ipv6 = row.get("ipv6")
    additional = []
    if row.get("secondary-IP") == "enable" and isinstance(secondary, list):
        additional.extend(item.get("ip") for item in secondary[:MAX_LOGICAL_ROWS] if isinstance(item, dict))
    if isinstance(ipv6, dict):
        additional.append(ipv6.get("ip6-address"))
        extra = ipv6.get("ip6-extra-addr")
        if isinstance(extra, list):
            additional.extend(item.get("prefix") for item in extra[:MAX_LOGICAL_ROWS] if isinstance(item, dict))
    return list(dict.fromkeys(address for value in additional if (address := _network(value, interface=True)[0])))


def parse_fortigate_logical(source: str, payload: Any, vdom: str | None) -> list[dict[str, Any]] | None:
    """Keep bounded, allowlisted facts for one FortiGate source and VDOM."""
    if not valid_monitor_response(payload, list):
        return None
    rows = payload["results"] if isinstance(payload, dict) else payload
    reported_vdom = _text(payload.get("vdom")) if isinstance(payload, dict) else None
    if vdom and reported_vdom and reported_vdom != vdom:
        return None
    if len(rows) > MAX_LOGICAL_ROWS or (isinstance(payload, dict) and payload.get("limit_reached")):
        return None
    scope = vdom or reported_vdom
    out = []
    membership_count = 0
    for row in rows:
        if not isinstance(row, dict):
            return None
        row_vdom = _text(row.get("vdom")) or scope
        if vdom and row_vdom != vdom:
            continue
        name = _text(row.get("name"))
        if source == "fortiswitch_port_config":
            ports = _switch_port_config(row, row_vdom)
            if ports is None or len(out) + len(ports) > MAX_LOGICAL_ROWS:
                return None
            out.extend(ports)
            continue
        if source == "fortigate_interface_config":
            if not name:
                return None
            address, subnet = _network(row.get("ip"), interface=True)
            vlan = _nonnegative(row.get("vlanid"))
            item = {
                "name": name, "interface_type": _text(row.get("type")), "description": _text(row.get("alias")),
                "admin_status": _text(row.get("status")), "address_mode": _text(row.get("mode")),
                "address": address, "subnet": subnet, "parent_interface": _text(row.get("interface")),
                "vlan_id": vlan if vlan is not None and 1 <= vlan <= 4094 else None,
                "members": _names(row.get("member")), "fortilink": row.get("fortilink") == "enable",
                "role": _text(row.get("role")), "vrf": _nonnegative(row.get("vrf")),
                "addresses": _interface_addresses(row), "if_index": _nonnegative(row.get("snmp-index")) or None,
                "admin_access": sorted(set((_text(row.get("allowaccess")) or "").casefold().split()) & ADMIN_ACCESS),
            }
        elif source == "fortigate_hardware_switches":
            members = row.get("port")
            if not name or not isinstance(members, list) or len(members) > MAX_LOGICAL_ROWS:
                return None
            membership_count += len(members)
            names = _names(members)
            if len(names) != len(members) or membership_count > MAX_LOGICAL_ROWS:
                return None
            item = {"name": name, "members": names, "physical_switch": _text(row.get("physical-switch"))}
        elif source == "fortigate_policies":
            ident = _nonnegative(row.get("policyid"))
            raw_from, raw_to = row.get("srcintf"), row.get("dstintf")
            if ident is None or any(not isinstance(side, list) or len(side) > 32 for side in (raw_from, raw_to)):
                return None
            origins, destinations = _names(raw_from), _names(raw_to)
            if not origins or not destinations:
                return None
            item = {"policy_id": ident, "name": name, "source_interfaces": origins, "destination_interfaces": destinations,
                    "policy_action": _text(row.get("action")), "policy_status": _text(row.get("status")),
                    "policy_order": len(out), **_policy_scope(row),
                    "destination_objects": _names(row["dstaddr"]) if isinstance(row.get("dstaddr"), list) else None}
        elif source == "fortigate_virtual_ips":
            mapped = row.get("mappedip")
            if not name or not isinstance(mapped, list):
                return None
            forwarded = row.get("portforward") == "enable"
            item = {
                "name": name, "enabled": row.get("status") != "disable", "interface": _text(row.get("extintf")),
                "addresses": _names(mapped, "range")[:8], "protocol": _text(row.get("protocol")) if forwarded else None,
                "external_port": _text(row.get("extport")) if forwarded else None,
                "port": _text(row.get("mappedport")) if forwarded else None,
            }
        elif source == "fortigate_virtual_ip_groups":
            if not name:
                return None
            item = {"name": name, "members": _names(row.get("member"))}
        elif source == "fortigate_zones":
            if not name:
                return None
            item = {"name": name, "members": _names(row.get("interface"))}
        elif source == "fortigate_ipsec_status":
            selectors = row.get("proxyid")
            if not name or not isinstance(selectors, list):
                return None
            states = [_text(s.get("status")) for s in selectors if isinstance(s, dict)]
            item = {"name": name, "parent": _text(row.get("parent")), "selectors": len(states), "selectors_up": states.count("up")}
        elif source == "fortigate_ipsec_config":
            if not name:
                return None
            gateway_type = _text(row.get("type"))
            item = {
                "name": name, "bound_interface": _text(row.get("interface")),
                "gateway_type": gateway_type, "ip_version": _text(row.get("ip-version")),
                "peer_gateway": (_address(row.get("remote-gw6")) or _address(row.get("remote-gw")))
                if gateway_type in (None, "static") else None,
                "peer_hostname": _text(row.get("remotegw-ddns")) if gateway_type == "ddns" else None,
            }
        else:
            configured = source == "fortigate_static_routes"
            _, network = _network(row.get("dst") if configured else row.get("ip_mask"))
            destination_object = _text(row.get("dstaddr")) if configured else None
            if destination_object or network is not None:
                item = {
                    "subnet": None if destination_object else network, "destination_object": destination_object,
                    "gateway": _address(row.get("gateway")), "interface": _text(row.get("device" if configured else "interface")),
                    "distance": _nonnegative(row.get("distance")), "metric": _nonnegative(row.get("metric")),
                    "priority": _nonnegative(row.get("priority")), "vrf": _nonnegative(row.get("vrf")),
                    "route_id": _nonnegative(row.get("seq-num")), "route_type": _text(row.get("type")),
                    "admin_status": _text(row.get("status")) if configured else None,
                    "blackhole": row.get("blackhole") == "enable",
                }
            else:
                return None
        out.append({"vdom": row_vdom, **item})
    return out


def policy_forwards(
    objects: list[str] | None, forwards: list[dict[str, Any]] | None, groups: list[dict[str, Any]] | None,
) -> list[dict[str, Any]] | None:
    """The port forwards a rule's destination names, directly or through a group. None when they weren't all read."""
    if objects is None or forwards is None or groups is None:
        return None
    members = {row["name"]: row["members"] for row in groups}
    names = {name for item in objects for name in members.get(item, (item,))}
    return [{key: row[key] for key in ("interface", "addresses", "protocol", "external_port", "port")}
            for row in forwards if row["enabled"] and row["name"] in names][:16]


def _policy_scope(row: dict[str, Any]) -> dict[str, Any]:
    """What a rule is limited to: nothing, or some of source, destination, service, schedule and users.

    Only the kinds and the service names are kept, not the address objects. None when the FortiGate didn't say.
    """
    if any(not isinstance(row.get(key), list) for key in ("srcaddr", "dstaddr", "service")):
        return {"policy_limits": None, "policy_services": []}
    names = {key: [name.casefold() for name in _names(row[key])] for key in ("srcaddr", "dstaddr", "service")}
    limits = []
    for limit, key, internet in (("source", "srcaddr", "internet-service-src"), ("destination", "dstaddr", "internet-service")):
        if names[key] != ["all"] or row.get(f"{key}-negate") == "enable" or row.get(internet) == "enable":
            limits.append(limit)
    if names["service"] != ["all"] or row.get("service-negate") == "enable":
        limits.append("service")
    if (_text(row.get("schedule")) or "always").casefold() != "always":
        limits.append("schedule")
    if any(row.get(key) for key in ("groups", "users", "fsso-groups")):
        limits.append("users")
    return {"policy_limits": limits, "policy_services": _names(row["service"])[:8] if "service" in limits else []}


def _text(value: Any) -> str | None:
    return str(value).strip() or None if isinstance(value, (str, int)) and not isinstance(value, bool) else None


def switch_name(serial: str, switch_id: str | None, model: str | None) -> str:
    """The name someone gave the switch on the FortiGate, or "FortiSwitch 124EF-2440" when it is still its serial."""
    if switch_id and switch_id != serial:
        return switch_id
    short = (model or "")[1:] if (model or "").upper().startswith("S") else (model or "")
    return f"FortiSwitch {short}-{serial[-4:]}" if short else f"FortiSwitch {serial[-4:]}"


def parse_fortiswitches(status: Any, devices: Any) -> dict[str, FortiSwitch]:
    """{serial: FortiSwitch} from the two API responses, with parents worked out along the FortiLink and ISL links."""
    switches: dict[str, FortiSwitch] = {}
    serial_keys: dict[str, str] = {}
    switch_ids: dict[str, set[str]] = defaultdict(set)
    links: dict[str, dict[int, str]] = {}  # serial -> {port: peer serial} over ISL
    fortilink: dict[str, int] = {}  # serial -> its FortiLink port
    for sw in _results(status):
        serial = str(sw.get("serial") or sw.get("switch-id") or "").strip()
        if not serial:
            continue
        serial = serial_keys.setdefault(serial.casefold(), serial)
        if switch_id := _text(sw.get("switch-id")):
            switch_ids[switch_id.casefold()].add(serial)
        version = str(sw.get("os_version") or "")
        model = version.split("-", 1)[0] or None if version else None
        fs = switches.get(serial) or FortiSwitch(
            serial=serial,
            name=switch_name(serial, sw.get("switch-id"), model),
            model=model,
            ip=_address(sw.get("connecting_from")),
            os_version=version or None,
            connected=str(sw.get("status") or "").lower() == "connected",
            vdom=_text(sw.get("vdom")),
            switch_id=_text(sw.get("switch-id")),
        )
        for port in _results(sw.get("ports")):
            local = _text(port.get("interface"))
            n = port_number(local)
            gateway_port = _text(port.get("fortilink_port"))
            fgt = ((gateway_port or "").casefold() in {"true", "1", "yes", "enable", "enabled"}
                   or port.get("fortilink_port") is True or _text(port.get("fgt_peer_device_name"))
                   or _text(port.get("fgt_peer_port_name")))
            for prefix, reported in (
                ("isl", port.get("isl_peer_device_name") or port.get("isl_peer_port_name")),
                ("fgt", fgt),
            ):
                if reported:
                    fs.adjacencies.append({
                        "port_name": local, "port": n, "protocol": "isl" if prefix == "isl" else "fortilink",
                        "peer": _text(port.get(f"{prefix}_peer_device_name")),
                        "remote_interface": _text(port.get(f"{prefix}_peer_port_name")),
                    })
            if not local:
                continue
            kind = _interface_kind(local, port.get("type"))
            state = _text(port.get("status"))
            up = {"up": True, "down": False}.get(state.casefold() if state else "")
            speed = port.get("speed")
            speed = speed if fs.connected and up and type(speed) is int and speed > 0 else None
            counters = _switch_counters(port)
            fs.interfaces[local.casefold()] = {
                "name": local, "interface_kind": kind, "port": n if kind == "physical" else None,
                "operational_up": up if fs.connected else None, "negotiated_speed_mbps": speed,
                "admin_status": _text(port.get("admin_status")),
                "configured_speed": _speed_setting(port.get("configured_speed")),
                "counter_discontinuity": _nonnegative(port.get("counter_discontinuity")),
                "counters": counters,
            }
            if n is None or kind != "physical":
                continue
            fs.ports[n] = {"name": local, "speed": speed, "up": bool(up and fs.connected)}
            if counters:
                fs.ports[n]["counters"] = counters
            if fgt:
                fortilink.setdefault(serial, n)
            peer = str(port.get("isl_peer_device_name") or "").strip()
            if peer:
                links.setdefault(serial, {})[n] = peer
        switches[serial] = fs

    def switch_peer(value: str) -> str:
        if value.casefold() in serial_keys:
            return serial_keys[value.casefold()]
        candidates = switch_ids.get(value.casefold(), set())
        return next(iter(candidates)) if len(candidates) == 1 else value

    for serial, ports in links.items():
        links[serial] = {port: switch_peer(peer) for port, peer in ports.items()}
    for switch in switches.values():
        for row in switch.adjacencies:
            if row["protocol"] == "isl" and row["peer"]:
                row["reported_peer"] = row["peer"]
                row["peer"] = switch_peer(row["peer"])

    # Parents: switches with a FortiLink port hang off the FortiGate; the rest off the ISL neighbour one step closer.
    level: dict[str, int] = {}
    queue = [s for s in switches if s in fortilink]
    for s in queue:
        level[s] = 0
        switches[s].uplink = fortilink[s]
    while queue:
        nxt = []
        for s in queue:
            for port, peer in (links.get(s) or {}).items():
                if peer not in switches or peer in level:
                    continue
                level[peer] = level[s] + 1
                switches[peer].parent = s
                switches[s].down[port] = peer
                back = [p for p, other in (links.get(peer) or {}).items() if other == s]
                switches[peer].uplink = back[0] if back else None
                nxt.append(peer)
        queue = nxt

    # The legacy layout uses edge ports. Keep the observations on transit links as evidence too.
    learned = defaultdict(list)
    for serial, rows in fortiswitch_mac_rows(devices).items():
        learned[switch_peer(serial)].extend(rows)
    for serial, fs in switches.items():
        fs.learned = learned.get(serial, [])
        for row in fs.learned:
            port = row["port"]
            if port and port != fs.uplink and port not in fs.down and port != fortilink.get(serial):
                fs.table[row["mac"]] = port
    return switches


def fortiswitch_mac_rows(payload: Any) -> dict[str, list[dict[str, Any]]]:
    """All detected-device rows grouped by the reporting FortiSwitch serial."""
    out: dict[str, list[dict[str, Any]]] = {}
    for row in _results(payload):
        serial = _text(row.get("switch_id"))
        mac = normalize_mac(row.get("mac"))
        if serial and mac:
            port = row.get("port_id") if type(row.get("port_id")) is int else port_number(row.get("port_name"))
            out.setdefault(serial, []).append({
                "mac": mac, "port": port, "port_name": _text(row.get("port_name")),
                "vlan_id": row.get("vlan_id") if type(row.get("vlan_id")) is int else _text(row.get("vlan_id")),
                "reported_age": row.get("last_seen") if type(row.get("last_seen")) is int else _text(row.get("last_seen")),
            })
    return out


INTERFACES_PATH = "/api/v2/monitor/system/interface"
LLDP_PATH = "/api/v2/monitor/network/lldp/neighbors"

_SHORT = (("internal", "int"), ("port", "p"), ("wan", "wan"), ("dmz", "dmz"))


def port_label(name: str) -> str:
    """A short label for a FortiGate port that fits a port button: "internal3" -> "int3", "wan1" stays."""
    low = name.lower()
    for long, short in _SHORT:
        if low.startswith(long) and low[len(long):].isdigit():
            return short + low[len(long):]
    return name[:5]


def fortigate_interface_name(name: str) -> str:
    """Compare FortiGate port names and display labels with optional spacing."""
    return re.sub(r"^(internal|wan|port|lan|dmz|mgmt)\s+(?=[0-9]+$)", r"\1", name.strip().casefold())


def fortigate_port_index(ports: dict[int, dict[str, Any]], name: str | None) -> int | None:
    if not name:
        return None
    exact = [port for port, info in ports.items() if info["name"] == name]
    matches = exact or [port for port, info in ports.items()
                        if fortigate_interface_name(info["name"]) == fortigate_interface_name(name)]
    return matches[0] if len(matches) == 1 else None


def parse_fortigate_ports(interfaces: Any, lldp: Any) -> tuple[dict[int, dict[str, Any]], list[dict[str, Any]]]:
    """The FortiGate's own physical ports and the LLDP neighbours heard on them.

    The legacy port list includes physical interfaces only. Retain the local name of LLDP
    observations even when the interface has no port button.
    """
    rows = interfaces.get("results") if isinstance(interfaces, dict) else None
    ports: dict[int, dict[str, Any]] = {}
    if isinstance(rows, dict):
        for name, row in rows.items():
            if not isinstance(row, dict):
                continue
            mac = normalize_mac(row.get("mac"))
            kind = str(row.get("type") or "").casefold()
            if kind and kind not in {"physical", "ethernet"}:
                continue
            if not kind and (not mac or not re.fullmatch(r"(?:port|internal|wan|lan|dmz|mgmt|x|sfp|ha)\d*|[a-d]", str(name), re.I)):
                continue
            n = len(ports) + 1
            up = bool(row.get("link"))
            speed = row.get("speed")
            alias = str(row.get("alias") or "").strip().strip("()") or None
            ports[n] = {"name": str(name), "label": port_label(str(name)), "alias": alias, "mac": mac,
                        "speed": int(speed) if up and type(speed) in (int, float) and 0 < speed <= 2**31 else None, "up": up}

    neighbors: list[dict[str, Any]] = []
    for row in _results(lldp):
        local = _text(row.get("port_name"))
        ip = next((a.get("address") for a in _results(row.get("addresses")) if a.get("type") == "ipv4"), None)
        chassis = _text(row.get("chassis_id"))
        port = fortigate_port_index(ports, local)
        neighbors.append({
            "port": port, "port_name": ports[port]["name"] if port is not None else local, "reported_interface": local, "system_name": _text(row.get("system_name")),
            "mac": normalize_mac(row.get("mac")), "chassis": normalize_mac(chassis), "chassis_id": chassis,
            "ip": ip, "remote_interface": _text(row.get("port_id")),
        })
    return ports, neighbors


def fortiswitch_interface_id(serial: str, name: str) -> str:
    return f"fortiswitch:{serial.casefold()}:{name.casefold()}"


def _interface_kind(name: str, reported_type: Any) -> str:
    kind = str(reported_type or "").casefold()
    if re.fullmatch(r"(?:internal|cpu)(?:[-_.]?\d+)?", name, re.I) or kind in {
        "internal", "logical", "trunk", "aggregate", "vlan", "virtual", "bridge", "loopback",
    }:
        return "logical"
    if port_number(name) is not None or kind in {"physical", "ethernet"}:
        return "physical"
    return "unknown"


def _speed_setting(value: Any) -> str | int | None:
    if type(value) is int and value > 0:
        return value
    return _text(value)


_SWITCH_COUNTERS = tuple(
    f"{direction}_{metric}"
    for direction in ("rx", "tx")
    for metric in ("bytes", "packets", "errors", "discards", "dropped", "oversize", "jabbers")
)
_COUNTER_MODULUS = 1 << 64


def _switch_counters(row: dict[str, Any]) -> dict[str, int]:
    counters = {}
    for key in _SWITCH_COUNTERS:
        raw = row.get(key)
        if isinstance(raw, str) and re.fullmatch(r"[0-9]{1,20}", raw):
            raw = int(raw)
        if type(raw) is int and 0 <= raw < _COUNTER_MODULUS:
            counters[key] = raw
    return counters


@dataclass
class SwitchCounterSample:
    observed_at: str
    counters: dict[str, int]
    counter_times: dict[str, str]
    active: bool
    discontinuity: int | None
    interval: float | None = None
    rates: dict[str, float] = field(default_factory=dict)
    transitions: dict[str, str] = field(default_factory=dict)

    @classmethod
    def update(cls, prior: SwitchCounterSample | None, info: dict, observed_at: str,
               connected: bool) -> SwitchCounterSample:
        counters = info["counters"] if connected else {}
        active = connected and (info["operational_up"] is True or (
            info["operational_up"] is None and info["interface_kind"] == "logical"
        ))
        marker = info["counter_discontinuity"]
        sample = cls(observed_at, dict(counters), dict.fromkeys(counters, observed_at), active, marker)
        if prior is None:
            return sample
        if not active:
            sample.counters = {**prior.counters, **sample.counters}
            sample.counter_times = {**prior.counter_times, **sample.counter_times}
        if not (active and prior.active):
            return sample
        seconds = (datetime.fromisoformat(observed_at) - datetime.fromisoformat(prior.observed_at)).total_seconds()
        if seconds <= 0:
            return sample
        sample.interval = seconds
        for key in counters.keys() & prior.counters.keys():
            if prior.counter_times[key] != prior.observed_at:
                continue
            before, after = prior.counters[key], counters[key]
            if marker != prior.discontinuity:
                sample.transitions[key] = "discontinuity"
                continue
            delta = after - before
            if delta < 0:
                # A known continuous epoch and readings near the 64-bit boundary
                # distinguish a wrap from a reset. Unmarked decreases start a new baseline.
                if marker is None or before < _COUNTER_MODULUS - (1 << 32) or after >= 1 << 32:
                    sample.transitions[key] = "reset"
                    continue
                delta += _COUNTER_MODULUS
                sample.transitions[key] = "rollover"
            sample.rates[key] = delta * (8 if key.endswith("_bytes") else 1) / seconds
        return sample


def fortigate_interface_metrics(payload: Any) -> dict[str, dict[str, Any]]:
    rows = payload.get("results") if isinstance(payload, dict) else None
    return {
        name: counters for name, row in rows.items()
        if isinstance(row, dict) and (counters := _switch_counters(row))
    } if isinstance(rows, dict) else {}


# FortiOS 7 has the ARP table under network/; some older releases had it under system/. Tried in this order.
ARP_PATH = "/api/v2/monitor/network/arp"
ARP_PATHS = (ARP_PATH, "/api/v2/monitor/system/arp")


def parse_fortigate_arp(payload: Any) -> dict[str, tuple[str, str | None]]:
    """{IP: (MAC, interface)} from the FortiGate's ARP table: every device it talks to, and the interface it heard it
    on. Fills in MACs for subnets Home Assistant only reaches through the FortiGate, and says which FortiGate port a
    device on a routed port is behind."""
    return {ip: (mac, interface) for ip, mac, interface in fortigate_arp_rows(payload)}


def fortigate_arp_rows(payload: Any) -> list[tuple[str, str, str | None]]:
    """Keep every IP/MAC/interface observation, including repeated IPs."""
    out = []
    for row in _results(payload):
        ip = str(row.get("ip") or "").strip()
        mac = normalize_mac(row.get("mac"))
        if not ip or not mac or mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
            continue
        out.append((ip, mac, _text(row.get("interface") or row.get("intf"))))
    return out
