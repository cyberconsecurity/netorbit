"""Evidence-only path tracing and uncertainty."""

from __future__ import annotations

from dataclasses import asdict

from homeassistant.core import HomeAssistant

from custom_components.netorbit.const import HUB_MESH
from custom_components.netorbit.detect import Evidence, classify, gaming_endpoint
from custom_components.netorbit.identity import reconcile_identities
from custom_components.netorbit.paths import connectivity, downstream, trace_path
from custom_components.netorbit.physical import PhysicalEndpoints, controller_interface

from .test_auto_and_tools import _network
from .test_integration import _entry, _setup


def _row(kind, local, remote, a, b, **context):
    return {
        "relationship_type": kind, "source": "synthetic", "local_device": local, "remote_device": remote,
        "local_interface": a, "remote_interface": b, "freshness": "current",
        "classification": "inferred" if kind == "mac_reachability" else "confirmed", "context": context,
    }


def test_forwarding_path_respects_tap_port_direction_and_excludes_monitor_copies():
    router, switch, tap = "hub:router", "hub:switch", "tap:edge"
    devices = {
        router: {"kind": "hub", "name": "Router", "interfaces": [{"name": "wan", "if_index": 51}]},
        switch: {"kind": "hub", "name": "Core"},
    }
    rows = [
        _row("physical_cabling", tap, router, "A", "wan"),
        _row("physical_cabling", tap, switch, "B", "ge/1"),
        _row("tap_port", tap, None, "A", None),
        _row("tap_forwarding", tap, tap, "A", "B"),
        _row("monitor_copy", tap, "capture", "A", "capture0", layer="monitoring"),
    ]
    result = trace_path(devices, rows, "Router/51", "Core/ge/1", layer="physical")
    assert result["status"] == "candidate"
    assert [hop["relationship"] for hop in result["paths"][0]["hops"]] == ["physical_cabling", "tap_forwarding", "physical_cabling"]
    assert result["policy_reachability"] == "unverified"
    assert trace_path(devices, rows, "Core", "Router")["status"] == "unknown_path"
    assert trace_path(devices, rows, "Router", "capture")["status"] == "unknown_endpoint"


def test_verified_span_destination_cannot_supply_a_forwarding_path():
    gateway, downstream, sensor = "hub:branch", "hub:branch-switch", "hub:capture"
    devices = {key: {"name": name, "kind": "hub"}
               for key, name in [(gateway, "Branch"), (downstream, "Switch"), (sensor, "Capture")]}
    forwarding = _row("physical_cabling", gateway, downstream, "lan1", "port1")
    capture = _row("protocol_adjacency", gateway, sensor, "monitor0", "eth0")
    span = {**_row("span_observation", gateway, gateway, "lan1", "monitor0", layer="monitoring",
                   direction="both", remote_interface_resolution="resolved"), "source": "manual_span"}
    assert trace_path(devices, [forwarding, capture], gateway, sensor)["status"] == "candidate"
    assert trace_path(devices, [forwarding, capture, span], gateway, sensor)["status"] == "unknown_path"
    assert trace_path(devices, [forwarding, capture, span], gateway, downstream)["status"] == "candidate"
    assert trace_path(devices, [forwarding, capture, {**span, "freshness": "stale"}],
                      gateway, sensor)["status"] == "candidate"


def test_verified_span_destination_is_excluded_from_routes_and_routed_ingress():
    firewall = "hub:branch"
    devices = {firewall: {"name": "Branch", "kind": "hub", "role": "gateway", "interfaces": [
        {"name": "monitor0", "altnames": ["span-output"]}, {"name": "wan1"},
    ]}}
    span = {**_row("span_observation", firewall, firewall, "lan1", "monitor0", layer="monitoring",
                   direction="both", remote_interface_resolution="resolved"), "source": "manual_span"}
    route = _row("route", firewall, None, "span-output", None, subnet="198.51.100.0/24",
                 gateway="192.0.2.1", configured=False)
    next_hop = _row("wan_next_hop", firewall, "192.0.2.1", "span-output", None, gateway="192.0.2.1")
    attachment = _row("interface_configuration", firewall, None, "monitor0", None, addresses=["203.0.113.1/24"])
    rows = [route, next_hop, attachment]
    assert trace_path(devices, rows, firewall, "198.51.100.4")["status"] == "candidate"
    assert trace_path(devices, rows, "198.51.100.4", firewall)["status"] == "candidate"
    assert trace_path(devices, rows, firewall, "203.0.113.5")["status"] == "candidate"
    for source, destination in [(firewall, "198.51.100.4"), ("198.51.100.4", firewall), (firewall, "203.0.113.5")]:
        assert trace_path(devices, [*rows, span], source, destination)["status"] == "unknown_path"
    legitimate = {**route, "local_interface": "wan1"}
    valid = trace_path(devices, [*rows, span, legitimate], firewall, "198.51.100.4")
    assert valid["status"] == "candidate"
    assert valid["paths"][0]["hops"][0]["source_interface"] == "wan1"


def test_controller_summary_uses_verified_inline_path_with_separate_port_namespaces():
    firewall, switch, tap = "hub:firewall", "hub:switch", "tap:inline"
    devices = {
        firewall: {"kind": "hub", "name": "Firewall", "interfaces": [{"name": "lan1"}]},
        switch: {"kind": "hub", "name": "Core", "interfaces": [
            {"name": "0/3", "controller_port": 3}, {"name": "1/3"},
        ]},
    }
    inventory = PhysicalEndpoints({switch: devices[switch]})
    assert inventory.interface(switch, "Port 3") == ("0/3", "resolved")
    assert inventory.interface(switch, "Port 4") == ("Port 4", "unresolved")
    assert not classify(Evidence(vendor="Nintendo", hostname="switch-3")).suggest
    rows = [
        _row("physical_cabling", tap, firewall, "A", "lan1"),
        _row("physical_cabling", tap, switch, "B", "Port 3"),
        _row("tap_forwarding", tap, tap, "A", "B"),
        _row("tap_forwarding", tap, tap, "B", "A"),
        _row("controller_uplink", switch, firewall, "Port 3", "controller uplink"),
        _row("physical_cabling", firewall, "ISP router", "wan1", None),
    ]
    result = trace_path(devices, rows, "Core", "Firewall", layer="physical")
    assert len(result["paths"]) == 1
    hops = result["paths"][0]["hops"]
    assert [hop["relationship"] for hop in hops] == ["physical_cabling", "tap_forwarding", "physical_cabling"]
    assert any(row["relationship"] == "controller_uplink" for row in hops[1]["observations"])
    assert trace_path(devices, rows, "Firewall", "ISP router", layer="physical")["status"] == "candidate"


def test_port_spelling_is_device_scoped_and_does_not_guess_between_candidates():
    inventory = PhysicalEndpoints({
        "switch": {"interfaces": [{"name": "0/9", "physical": True}, {"name": "1/9", "physical": True}]},
        "other": {"interfaces": [{"name": "Port 9", "physical": True}, {"name": "uplink", "mac": "00:00:5e:00:53:09"}]},
        "ambiguous": {"interfaces": [{"name": "Port 9", "physical": True}, {"name": "uplink", "alias": "0/9"}]},
    })
    assert inventory.interface("switch", "Port 9") == ("0/9", "resolved")
    assert inventory.interface("switch", 9) == (9, "unresolved")
    assert inventory.interface("other", "0/9") == ("Port 9", "resolved")
    assert inventory.interface("other", "00-00-5e-00-53-09") == ("uplink", "resolved")
    assert inventory.interface("ambiguous", "0/9") == ("0/9", "ambiguous")


def test_paths_distinguish_vlan_reachability_parallel_links_and_route_scope():
    switch, router, pc = "hub:switch", "hub:router", "pc"
    devices = {
        switch: {"kind": "hub", "name": "Core", "link": router},
        router: {"kind": "hub", "name": "Router"},
        pc: {"kind": "device", "name": "Test PC", "link": switch},
    }
    rows = [
        _row("mac_reachability", switch, pc, "access", None, vlan_id=17),
        _row("protocol_adjacency", switch, router, "eth1", "lan1"),
        _row("protocol_adjacency", switch, router, "eth2", "lan2"),
        _row("route", router, None, "wan1", None, subnet="0.0.0.0/0", gateway="192.0.2.254", vdom="root"),
        _row("route", router, None, "wan2", None, subnet="198.51.100.0/24", gateway="192.0.2.253", vdom="root"),
    ]
    paths = trace_path(devices, rows, "Test PC", "Router", vlan=17)
    assert len(paths["paths"]) == 2 and paths["potential_dependents"] == [switch, pc]
    assert all("protocol_adjacency_without_cable_verification" in path["unknowns"] for path in paths["paths"])
    assert trace_path(devices, rows, "Test PC", "Router", vlan=18)["status"] == "unknown_path"
    assert trace_path(devices, rows, "Test PC", "Router", layer="physical")["status"] == "unknown_path"
    routed = trace_path(devices, rows, "Core", "198.51.100.20", vdom="root")
    assert all(p["hops"][-1]["detail"]["gateway"] == "192.0.2.253" for p in routed["paths"])
    assert routed["paths"] and "remaining_route_hops_unknown" in routed["paths"][0]["unknowns"]


async def test_trace_path_service_uses_collected_evidence(hass: HomeAssistant, fake_net):
    _network(fake_net)
    entry = _entry("auto")
    await _setup(hass, entry)
    result = await hass.services.async_call(
        "netorbit", "trace_path", {"source": "NAS", "destination": "Core Switch"},
        blocking=True, return_response=True,
    )
    assert result["status"] == "candidate"
    assert result["paths"][0]["hops"][0]["relationship"] == "mac_reachability"
    assert result["paths"][0]["hops"][0]["classification"] == "inferred"


def test_multihomed_endpoint_uses_selected_interface_and_keeps_provenance():
    devices = {
        "test-host": {"kind": "device", "name": "Test host", "interfaces": [
            {"name": "eth0", "addresses": ["192.0.2.10/24"]},
            {"name": "eth1", "addresses": ["198.51.100.10/24"]},
        ]},
        "hub:lab": {"kind": "hub", "name": "Lab switch", "interfaces": [
            {"name": "lane0", "if_index": 41}, {"name": "lane1", "if_index": 42},
        ]},
    }
    cable = _row("physical_cabling", "test-host", "hub:lab", "eth1", "lane1")
    rows = [
        _row("physical_cabling", "test-host", "hub:lab", "eth0", "lane0"), cable,
        {**cable, "relationship_type": "protocol_adjacency", "remote_interface": "if-index:42", "source": "other-fixture"},
    ]
    assert trace_path(devices, rows, "Test host/eth0", "Lab switch/lane1")["status"] == "unknown_path"
    result = trace_path(devices, rows, "198.51.100.10", "Lab switch/lane1")
    [path] = result["paths"]
    [hop] = path["hops"]
    assert hop["source_interface"] == "eth1" and hop["relationship"] == "physical_cabling"
    assert {row["source"] for row in hop["observations"]} == {"synthetic", "other-fixture"}


def test_wireless_direction_and_virtual_membership_are_preserved():
    rows = [
        _row("controller_uplink", "ap-child", "ap-parent", "mesh0", "mesh1", layer="wireless"),
        _row("wireless_association", "client", "ap-child", "radio0", "access-radio", layer="wireless", vlan_id=17),
    ]
    devices = {"ap-child": {"name": "Child", "role": "access_point"},
               "ap-parent": {"name": "Parent", "role": "access_point"}}
    forward = trace_path(devices, rows, "Child/mesh0", "Parent/mesh1", layer="wireless")
    reverse = trace_path(devices, rows, "Parent/mesh1", "Child/mesh0", layer="wireless")
    assert forward["paths"][0]["hops"][0]["detail"]["reported_direction"] == "child_to_parent"
    assert reverse["paths"][0]["hops"][0]["detail"]["reported_direction"] == "parent_to_child"
    assert trace_path(devices, rows, "Child", "Parent", layer="physical")["status"] == "unknown_path"


def test_known_interface_subnet_anchors_route_without_claiming_delivery():
    nodes = {"hub:gw": {"kind": "hub", "name": "Gateway"}}
    rows = [_row("interface_configuration", "hub:gw", None, "vlan17", None,
                 vlan_id=17, vdom="lab", subnet="192.0.2.1/24")]
    found = trace_path(nodes, rows, "Gateway/vlan17", "192.0.2.99", vlan=17, vdom="lab")
    assert found["paths"][0]["hops"][0]["relationship"] == "subnet_attachment"
    assert found["policy_reachability"] == "unverified"
    assert trace_path(nodes, rows, "Gateway", "192.0.2.99", vlan=18, vdom="lab")["status"] == "unknown_path"


def test_managed_interface_mac_reconciles_case_variant_and_keeps_real_ambiguity():
    ap, managed, raw, other = "hub:ap", "hub:media", "00:00:5e:00:53:24", "00:00:5e:00:53:25"
    devices = {
        ap: {"kind": "hub", "name": "Example AP"},
        managed: {"kind": "hub", "name": "Example Media", "interfaces": [
            {"name": "0/12", "mac": "00:00:5e:00:53:24", "alias": "North jack",
             "altnames": ["Port 12", "Local Port 12"]},
        ]},
        raw: {"kind": "device", "name": "example media"},
    }
    inventory = {
        managed: {"managed": True, "names": ["Example Media"], "macs": ["0000.5E00.5324"], "verified_names": ["lab-media"]},
        raw: {"label": "example media", "mac": "00-00-5e-00-53-24", "names": ["example media"]},
    }
    link = _row("protocol_adjacency", ap, raw, "uplink", "local Port 12")
    cable = _row("physical_cabling", ap, managed, "uplink", "North jack")
    addresses = PhysicalEndpoints(devices)
    for ref in ("Port 12", "local Port 12", "North jack", "00-00-5E-00-53-24"):
        assert addresses.interface(managed, ref) == ("0/12", "resolved")
    reconciled = [asdict(row) for row in reconcile_identities(inventory, [link, cable], {})]
    result = trace_path(devices, [link, cable, *reconciled], "Example AP", "EXAMPLE MEDIA")
    assert result["destination"] == managed and len(result["paths"]) == 1
    hop = result["paths"][0]["hops"][0]
    assert (hop["relationship"], hop["destination_interface"]) == ("physical_cabling", "0/12")
    assert {row["relationship"] for row in hop["observations"]} == {"physical_cabling", "protocol_adjacency"}
    assert trace_path(devices, [cable, *reconciled], "Example AP", "lab-media/Port 12")["status"] == "candidate"
    devices[other] = {"kind": "device", "name": "Example Media"}
    ambiguity = trace_path(devices, [link, cable, *reconciled], "Example AP", "Example Media")
    assert ambiguity["status"] == "ambiguous" and set(ambiguity["destination_matches"]) == {managed, other}
    assert trace_path(devices, [link, cable, *reconciled], "Example AP", managed)["status"] == "candidate"


def test_passive_capture_lldp_cannot_enter_forwarding_graph():
    devices = {"sensor": {"kind": "device"}, "switch": {"kind": "hub"}}
    observed = _row("protocol_adjacency", "sensor", "switch", "rx0", "port2")
    capture = _row("monitor_cabling", "tap:pair", "sensor", "MON", "rx0")
    assert trace_path(devices, [observed, capture], "sensor", "switch")["status"] == "unknown_path"


def test_consumer_console_needs_independent_infrastructure_evidence():
    assert not classify(Evidence(hostname="Nintendo Switch", registry_name="Nintendo Switch", registry_domain="unifi")).auto
    assert classify(Evidence(hostname="Nintendo Switch", snmp_bridge=True)).auto
    assert not classify(Evidence(hostname="Switch", vendor="TP-Link")).auto
    assert gaming_endpoint(Evidence(hostname="switch-4", registry_model="HAC-001(-01)"))
    assert gaming_endpoint(Evidence(hostname="unlabelled", vendor="Nintendo Co., Ltd."))
    assert not gaming_endpoint(Evidence(hostname="Nintendo Switch", vendor="Fortinet"))
    assert classify(Evidence(hostname="Nintendo Switch", vendor="Fortinet")).auto


def test_smart_switch_products_and_amplifi_use_product_evidence():
    assert not classify(Evidence(hostname="switch-4", registry_model="KS200", registry_domain="tplink")).hub_type
    assert not classify(Evidence(hostname="poe-switch", registry_model="Smart Wi-Fi Light Switch")).hub_type
    assert classify(Evidence(hostname="switch-4", snmp_bridge=True, registry_model="KS200")).auto
    assert classify(Evidence(hostname="edge-appliance", registry_model="AFi-R")).hub_type == HUB_MESH


def test_hardware_switch_membership_keeps_its_forwarding_namespace():
    router = "hub:router"
    devices = {router: {"kind": "hub", "role": "firewall", "interfaces": [{"name": "port1"}, {"name": "lan"}]}}
    membership = _row("hardware_switch_membership", router, router, "port1", "lan", vdom="tenant", vrf=2)
    assert trace_path(devices, [membership], f"{router}/port1", f"{router}/lan", vdom="tenant")["status"] == "candidate"
    assert trace_path(devices, [membership], f"{router}/port1", f"{router}/lan", vdom="root")["status"] == "unknown_path"
    unscoped = _row("hardware_switch_membership", router, router, "port1", "lan")
    assert trace_path(devices, [unscoped], f"{router}/port1", f"{router}/lan")["status"] == "unknown_path"


def test_interface_names_resolve_with_corroborated_index_and_address():
    mac = "00:00:5e:00:53:44"
    snmp = {"name": "0/7", "alias": "Uplink", "if_index": 42, "mac": mac, "source": "snmp_interfaces"}
    controller = {"name": "Port 7", "if_index": 42, "mac": mac}
    index = PhysicalEndpoints({"switch": {"interfaces": [snmp, controller]}})
    for reference in ("Port 7", "Uplink", "if-index:42", "0000.5e00.5344"):
        assert index.interface("switch", reference) == ("0/7", "resolved")
    index.entries["switch"]["interfaces"].append({"name": "port8", "alias": "Uplink", "if_index": 43, "mac": mac})
    assert index.interface("switch", "Uplink") == ("Uplink", "ambiguous")
    assert index.interface("switch", mac) == (mac, "ambiguous")
    assert index.interface("switch", "if-index:42") == ("0/7", "resolved")


def test_mesh_dependencies_and_reachable_unknown_attachments():
    devices = {
        "gateway": {"kind": "hub", "role": "gateway", "status": "online"},
        "wired-ap": {"kind": "hub", "role": "access_point", "status": "online", "link": "gateway"},
        "mesh-ap": {"kind": "hub", "role": "access_point", "status": "online", "link": "gateway"},
        "client": {"kind": "device", "status": "online", "link": "gateway"},
        "ping-only": {"kind": "device", "status": "online", "link": "gateway"},
        "aged": {"kind": "device", "status": "stale", "link": "gateway"},
        "disconnected": {"kind": "hub", "status": "recent", "link": "gateway"},
    }
    evidence = [
        _row("controller_uplink", "wired-ap", "gateway", "lan", "port1", layer="physical"),
        _row("controller_uplink", "mesh-ap", "wired-ap", None, None, layer="wireless"),
        _row("wireless_association", "client", "mesh-ap", None, None, layer="wireless"),
        _row("mac_reachability", "gateway", "ping-only", "port1", None),
        _row("unifi_device", "disconnected", None, None, None, connected=False),
    ]
    result = trace_path(devices, evidence, "client", "gateway")
    assert [hop["layer"] for hop in result["paths"][0]["hops"]] == ["wireless", "wireless", "physical"]
    assert downstream(devices, "wired-ap", evidence=evidence) == ["mesh-ap", "client"]
    states = connectivity(devices, evidence)
    assert states["ping-only"] == "reachable_attachment_unresolved"
    assert states["aged"] == "not_recently_observed"
    assert states["disconnected"] == "reported_disconnected"


def test_verified_direct_handoff_replaces_unmapped_wan_next_hop_in_path():
    devices = {"fw": {"role": "firewall", "kind": "hub"}, "handoff": {"role": "isp", "kind": "hub"}}
    gateway = "192.0.2.254"
    evidence = [
        _row("physical_cabling", "fw", "handoff", "wan", "handoff-port"),
        _row("wan_next_hop", "fw", gateway, "wan", None, gateway=gateway),
        _row("route", "fw", gateway, "wan", None, subnet="0.0.0.0/0", gateway=gateway, configured=False),
    ]
    result = trace_path(devices, evidence, "fw", "203.0.113.100")
    assert [hop["relationship"] for hop in result["paths"][0]["hops"]] == ["physical_cabling", "external_route"]
    assert result["paths"][0]["hops"][-1]["source_device"] == "handoff"
    assert evidence[1]["remote_device"] == gateway


def test_case_variant_ap_claims_and_distinct_port_names_have_one_canonical_owner():
    mac, key = "00:00:5e:00:53:44", "hub:ap"
    alias = f"unifi:{mac}"
    rows = [
        _row("unifi_device", alias, None, None, None, mac="0000.5E00.5344", ip="192.0.2.31"),
        _row("unifi_device", alias, None, None, None, mac="00-00-5e-00-53-44", ip="192.0.2.31"),
        _row("physical_cabling", alias, "switch", "0/12", "p1"),
        _row("protocol_adjacency", key, "switch", "Port 12", "p1"),
    ]
    nodes = {key: {"mac": mac, "ip": "192.0.2.31", "managed": True, "role": "access_point",
                   "interfaces": [{"name": "0/12", "controller_port": 12}]}, "switch": {"role": "switch"}}
    identities = [asdict(row) for row in reconcile_identities(nodes, rows, {})]
    [path] = trace_path(nodes, [*rows, *identities], key, "switch")["paths"]
    [hop] = path["hops"]
    assert hop["source_interface"] == "0/12" and len(hop["observations"]) == 2
    assert any(row["local_device"] == alias and row["remote_device"] == key for row in identities)


def test_wireless_tap_wan_and_inbound_direction():
    nodes = {"client": {"ip": "198.51.100.9"}, "ap": {"role": "access_point"}, "sw": {"role": "switch"},
             "fw": {"role": "firewall"}}
    rows = [
        _row("wireless_association", "client", "ap", None, "radio"),
        _row("controller_uplink", "ap", "sw", "eth0", "port7"),
        _row("physical_cabling", "sw", "tap:inline", "port1", "A"),
        _row("tap_forwarding", "tap:inline", "tap:inline", "A", "B"),
        _row("tap_forwarding", "tap:inline", "tap:inline", "B", "A"),
        _row("physical_cabling", "tap:inline", "fw", "B", "lan"),
        _row("route", "fw", None, "wan", None, subnet="0.0.0.0/0", gateway="192.0.2.254", vdom="lab"),
        _row("wan_next_hop", "fw", "192.0.2.254", "wan", None, vdom="lab"),
        _row("policy_relationship", "fw", None, None, None, policy_id=7, vdom="lab", policy_action="accept",
             source_interfaces=["lan"], destination_interfaces=["wan"]),
        _row("monitor_copy", "tap:inline", "sensor", "A", "rx", layer="monitoring"),
    ]
    result = trace_path(nodes, rows, "client", "203.0.113.60")
    [path] = result["paths"]
    assert [hop["relationship"] for hop in path["hops"]] == [
        "wireless_association", "controller_uplink", "physical_cabling", "tap_forwarding", "physical_cabling", "wan_next_hop", "external_route",
    ]
    assert [p["policy_id"] for p in path["policy_candidates"]] == [7]
    assert result["destination_scope"] == "external" and result["policy_reachability"] == "unverified"
    inbound = trace_path(nodes, rows, "203.0.113.60", "client")
    assert inbound["paths"][0]["hops"][0]["source_device"] == "ip:203.0.113.60"
    assert "external_ingress_unverified" in inbound["paths"][0]["unknowns"]
    missing = trace_path(nodes, rows, "client", "10.0.0.250")  # example-ok: an unmapped private (RFC 1918) address is internal
    assert missing["status"] == "unknown_path" and missing["destination_scope"] == "unresolved_internal"


def test_guest_bridge_uplink_and_managed_firewall_endpoints():
    host, guest = "proxmox:lab:node:host", "proxmox:lab:guest:qemu:17"
    nodes = {"fw": {"role": "firewall"}, "sw": {"kind": "hub"}, "printer": {"ip": "203.0.113.9"}}
    rows = [
        _row("virtual_interface", guest, host, "net0", "vmbr0", bridge_resolution="resolved", addresses=["198.51.100.9/24"]),
        _row("virtual_bridge_membership", host, host, "eno1", "vmbr0", member_resolution="resolved"),
        _row("physical_cabling", host, "fw", "eno1", "lan"),
        _row("physical_cabling", "fw", "printer", "out", "eth0"),
        _row("interface_configuration", "fw", None, "out", None, address="203.0.113.1/24", vdom="lab"),
        _row("interface_configuration", "fw", None, "mgmt", None, address="192.0.2.6/24", vdom="lab"),
        _row("protocol_adjacency", "fw", "sw", "fortilink", "port24", protocol="fortilink", vdom="lab"),
        _row("identity_match", "192.0.2.7", "sw", None, None),
    ]
    result = trace_path(nodes, rows, "198.51.100.9", "203.0.113.9")
    assert [hop["relationship"] for hop in result["paths"][0]["hops"]] == [
        "virtual_interface", "virtual_bridge_membership", "physical_cabling", "physical_cabling",
    ]
    ssh = trace_path(nodes, rows, "192.0.2.6", "192.0.2.7")
    assert ssh["source"] == "fw" and ssh["destination"] == "sw"
    assert ssh["paths"][0]["hops"][0]["detail"]["protocol"] == "fortilink"


def test_switch_inventory_matches_reported_aliases_without_crossing_port_namespaces():
    # 52 observations simplified to 29 canonical interfaces: 24 jacks and 5 logical interfaces.
    inventory = [{"name": f"0/{n}", "if_index": 100 + n, "if_type": 6,
                  "description": f"Local Port {n}"} for n in range(1, 24)]
    inventory += [{"name": "SFP+", "if_index": 124, "if_type": 6, "description": "Optical uplink"}]
    inventory += [{"name": f"vlan{n}", "if_index": 200 + n, "if_type": 135} for n in range(5)]
    reports = [{"port": n, "name": f"Port {n}", "if_index": 100 + n,
                "alias": f"Local Port {n}"} for n in range(1, 24)]
    assert len(inventory) + len(reports) == 52
    for report in reports:
        match = controller_interface(inventory, report)
        assert match is inventory[report["port"] - 1]
        match["controller_port"] = report["port"]
        match["altnames"] = [report["name"], report["alias"]]
    assert len(inventory) == 29 and sum(row["if_type"] == 6 for row in inventory) == 24
    switch = PhysicalEndpoints({"switch": {"interfaces": inventory}})
    assert switch.interface("switch", "Local Port 12") == ("0/12", "resolved")
    assert switch.interface("switch", "Optical uplink") == ("SFP+", "resolved")
    assert switch.interface("switch", "Port 24") == ("Port 24", "unresolved")
    assert controller_interface(inventory, {"port": 24, "name": "Port 24", "if_index": None}) is None
    assert controller_interface(inventory, {"port": 24, "name": "Optical uplink", "if_index": 123}) is None


def test_controller_remote_site_remains_distinct_and_admin_mapping_requires_consistency():
    mac, key = "00:00:5e:00:53:32", "unifi:00:00:5e:00:53:32"
    rows = [_row("unifi_device", key, None, None, None, mac=mac, controller_name="Remote switch",
                 ip="192.0.2.32", device_role="switch")]
    local = {"names": ["Local switch"], "ip": "192.0.2.25"}
    assert not any(row.local_device == key for row in reconcile_identities({"local": local}, rows, {}))
    overlapping = {**local, "ip": "192.0.2.32", "mac": "00:00:5e:00:53:25"}
    conflict = next(row for row in reconcile_identities({"local": overlapping}, rows, {}) if row.local_device == key)
    assert conflict.classification == "conflicting" and conflict.remote_device is None
    manual = {**local, "verified_names": [key]}
    match = next(row for row in reconcile_identities({"local": manual}, rows, {}) if row.local_device == key)
    assert match.remote_device == "local" and match.classification == "confirmed"
    match = next(row for row in reconcile_identities({"local": manual, "other": {"mac": mac}}, rows, {})
                 if row.local_device == key)
    assert match.classification == "conflicting" and match.remote_device is None


def test_wireless_outbound_uses_both_verified_inline_pairs_and_retains_controller_evidence():
    devices = {key: {"name": key, "role": role} for key, role in [
        ("fw", "firewall"), ("switch", "switch"), ("mesh", "access_point"),
        ("ap", "access_point"), ("phone", "endpoint"),
    ]}
    rows = [
        _row("wireless_association", "phone", "mesh", None, "radio", layer="wireless", ssid="Lab"),
        _row("controller_uplink", "mesh", "ap", None, None, layer="wireless"),
        _row("controller_uplink", "ap", "switch", "eth0", "port2"),
        _row("controller_uplink", "switch", "fw", None, None),
        _row("physical_cabling", "tap:lan", "switch", "A", "uplink"),
        _row("physical_cabling", "tap:lan", "fw", "B", "lan"),
        _row("physical_cabling", "tap:wan", "fw", "A", "wan"),
        _row("physical_cabling", "tap:wan", "Outside router", "B", "inside", remote_declared=True),
        _row("route", "fw", None, "wan", None, subnet="0.0.0.0/0", gateway="192.0.2.254", vdom="lab"),
        _row("wan_next_hop", "fw", "192.0.2.254", "wan", None, subnet="0.0.0.0/0", vdom="lab"),
    ]
    for tap in ("tap:lan", "tap:wan"):
        rows += [_row("tap_forwarding", tap, tap, "A", "B"), _row("tap_forwarding", tap, tap, "B", "A")]
    result = trace_path(devices, rows, "phone", "203.0.113.44")
    assert result["status"] == "candidate"
    hops = result["paths"][0]["hops"]
    assert [hop["source_device"] for hop in hops if hop["relationship"] == "tap_forwarding"] == ["tap:lan", "tap:wan"]
    assert hops[-1]["source_device"] == "Outside router" and hops[-1]["relationship"] == "external_route"
    assert any(obs["relationship"] == "controller_uplink" for hop in hops if hop["source_device"] == "tap:lan"
               for obs in hop["observations"])
    reverse = trace_path(devices, rows, "203.0.113.44", "phone")
    assert [hop["source_device"] for hop in reverse["paths"][0]["hops"] if hop["relationship"] == "tap_forwarding"] == ["tap:wan", "tap:lan"]
    assert "external_ingress_unverified" in reverse["paths"][0]["unknowns"]
    next(row for row in rows if row["remote_device"] == "Outside router")["remote_interface"] = None
    result = trace_path(devices, rows, "phone", "203.0.113.44")
    assert any(hop["source_device"] == "tap:wan" for hop in result["paths"][0]["hops"])
    assert "interface_evidence_incomplete" in result["paths"][0]["unknowns"]


def test_unreachable_internal_endpoint_reports_internal_gap_and_preserves_direction():
    result = trace_path({"fw": {"role": "firewall", "ip": "10.7.0.1"}}, [], "10.7.0.8", "10.7.0.1")  # example-ok: private (RFC 1918) addresses with no interface data are internal
    assert result["source"] == "ip:10.7.0.8" and result["destination"] == "fw"  # example-ok: same private address as above
    assert result["gap"]["scope"] == "internal_topology"


def test_virtual_scanner_reaches_remote_segment_through_forwarding_bridge_only():
    guest, host = "proxmox:example:guest:qemu:101", "proxmox:example:node:h1"
    devices = {
        "sw": {"role": "switch"}, "fw": {"role": "firewall"}, "target": {"ip": "198.51.100.8", "role": "endpoint"},
        "scanner": {"mac": "00:00:5e:00:53:ab", "ip": "192.0.2.5", "role": "endpoint"},
    }
    rows = [
        _row("identity_match", "scanner", guest, None, None),
        _row("virtual_interface", guest, host, "net0", "vmbr0", addresses=["192.0.2.5/24"], mac="00:00:5E:00:53:AB"),
        _row("virtual_interface", guest, host, "net1", "vmbr9"),
        _row("virtual_bridge_membership", host, host, "eno1", "vmbr0", member_resolution="resolved"),
        _row("virtual_bridge_membership", host, host, "eno9", "vmbr9", member_resolution="resolved"),
        _row("monitor_cabling", "tap:lab", host, "M1", "eno9"),
        _row("capture_path", host, host, "eno9", "vmbr9", layer="monitoring"),
        _row("capture_path", host, guest, "vmbr9", "net1", layer="monitoring"),
        _row("physical_cabling", host, "sw", "eno1", "port3"),
        _row("protocol_adjacency", host, "fw", "eno9", "iot"),
        _row("protocol_adjacency", "sw", "fw", "port1", "inside"),
        _row("interface_configuration", "fw", None, "inside", None, vdom="root", addresses=["192.0.2.1/24"]),
        _row("interface_configuration", "fw", None, "iot", None, vdom="root", addresses=["198.51.100.1/24"]),
        _row("mac_reachability", "fw", "target", "iot", None),
    ]
    paths = trace_path(devices, rows, "192.0.2.5", "198.51.100.8")["paths"]
    assert len(paths) == 1
    hops = paths[0]["hops"]
    assert [hop["source_interface"] for hop in hops] == ["net0", "vmbr0", "eno1", "port1", "iot"]
    assert all(hop["relationship"] not in ("capture_path", "monitor_cabling") for hop in hops)


def test_switch_advertised_local_port_matches_its_fixed_slot():
    inventory = PhysicalEndpoints({"switch": {"interfaces": [
        {"name": "0/9", "if_index": 9, "if_type": 6, "description": "Fixture uplink"}, {"name": "1/9", "if_index": 59, "if_type": 6},
    ]}})
    assert inventory.interface("switch", "local Port 9") == ("0/9", "resolved")
    assert inventory.interface("switch", "local Port 8") == ("local Port 8", "unresolved")
