"""Sanitized source combinations for the RC15 production discrepancies."""

from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path

from custom_components.netorbit.coordinator import NetOrbitCoordinator, Node
from custom_components.netorbit.detect import Evidence, classify, gaming_endpoint, smart_home_switch
from custom_components.netorbit.fortinet import parse_fortiswitches
from custom_components.netorbit.identity import canonical_aliases, reconcile_identities
from custom_components.netorbit.paths import connectivity, trace_path
from custom_components.netorbit.physical import PhysicalEndpoints
from custom_components.netorbit.topology import RelationshipEvidence
from custom_components.netorbit.zabbix import _host

from .test_fortinet import TOKEN, _fortigate, _lab
from .test_integration import _entry, _node_states, _setup
from .test_unifi_direct import _unifi


FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "atlas_rc15.json").read_text())
STAMP = "2026-12-18T12:00:00+00:00"


def test_consumer_name_and_registry_evidence():
    records = FIXTURE["classification"]
    assert gaming_endpoint(Evidence(**records["console"]))
    assert smart_home_switch(Evidence(**records["light"]))
    assert classify(Evidence(**records["network"])).auto


def test_status_flags_and_reported_switch_names_keep_parent_chain():
    switches = parse_fortiswitches(FIXTURE["managed_switch_status"], [])
    assert switches["FICTIONAL-CORE"].uplink == 27
    assert switches["FICTIONAL-EDGE"].parent == "FICTIONAL-CORE"
    assert switches["FICTIONAL-EDGE"].uplink == 10
    assert {row["protocol"] for row in switches["FICTIONAL-EDGE"].adjacencies} == {"isl"}


def test_source_qualified_port_and_ambiguous_shared_alias():
    rows = [
        {"name": "0/3", "if_index": 303, "if_type": 6, "mac": "00:00:5e:00:53:45", "source": "snmp_interfaces"},
        {"name": "port8", "if_index": 303, "physical": True, "source": "fortigate_interface_config"},
    ]
    ports = PhysicalEndpoints({"switch": {"interfaces": rows}})
    assert ports.interface("switch", "snmp_interfaces:if-index:303") == ("0/3", "resolved")
    assert ports.interface("switch", "if-index:303")[1] == "ambiguous"
    assert ports.interface("switch", "Port 3") == ("0/3", "resolved")
    assert ports.interface("switch", "0000.5E00.5345") == ("0/3", "resolved")


def test_saved_ip_only_monitor_interface_and_explicit_dns_choice():
    data = deepcopy(FIXTURE["zabbix_host"])
    assert _host(data)["interfaces"][0]["use_ip"]
    data["interfaces"][0].update(useip="0", dns="edge-monitor.example")
    assert not _host(data)["interfaces"][0]["use_ip"]


def test_existing_hub_alias_requires_corroborated_hardware_and_keeps_conflicts():
    nodes = {
        "hub:manual": {"mac": "0000.5e00.536a", "managed": True, "operator_managed": True},
        "hub:detected": {"mac": "00-00-5e-00-53-6a", "managed": True},
        "hub:other": {"mac": "00-00-5e-00-53-6b", "managed": True, "names": ("Fixture switch",)},
    }
    resolved = canonical_aliases(asdict(row) for row in reconcile_identities(nodes, [], {}))
    assert resolved == {"hub:detected": "hub:manual"}
    nodes["hub:detected"]["serial"] = "FIXTURE-2"
    nodes["hub:manual"]["serial"] = "FIXTURE-1"
    assert not canonical_aliases(asdict(row) for row in reconcile_identities(nodes, [], {}))


async def test_declared_addressless_isp_handoff_and_operator_monitor_evidence(hass, fake_net):
    _lab(fake_net)
    gateway = {"id": "gateway", "name": "Fixture gateway", "type": "router", "host": "192.0.2.1",
               "fields": {"Site": "Example local", "Site verified at": STAMP, "VPN peer": "hub:branch",
                          "VPN verified at": STAMP, "VPN interface": "example-tunnel",
                          "VPN observed state": "up", "VPN observed at": STAMP}}
    remote = {"id": "branch", "name": "Fixture branch", "type": "router", "host": "198.51.100.1",
              "fields": {"Topology role": "remote gateway", "Site": "Example remote", "Site verified at": STAMP,
                         "SPAN source": "site-lan", "SPAN destination": "monitor1", "SPAN direction": "rx",
                         "SPAN verified at": STAMP, "Zabbix host ID": "2300"}}
    isp = {"id": "provider", "name": "Fixture ISP", "type": "other", "fields": {"Topology role": "isp"}}
    tap = {
        "id": "fixture-inline", "model": "Fixture two-port TAP", "reference": "Operator check", "verified_at": STAMP,
        "network_ports": ["A1", "B1"],
        "forwarding": [{"from": "A1", "to": "B1"}, {"from": "B1", "to": "A1"}],
        "cables": [
            {"local_interface": "A1", "remote_device": "hub:provider", "observed_at": STAMP},
            {"local_interface": "B1", "remote_device": "hub:gateway", "remote_interface": "WAN1", "observed_at": STAMP},
        ],
    }
    entry = _entry("auto", hubs=[gateway, remote, isp], garland_taps=[tap],
                   fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    with _fortigate():
        await _setup(hass, entry)
    nodes = {state.attributes["node_key"]: {**state.attributes, "name": state.attributes["label"]}
             for state in _node_states(hass).values()}
    rows = [row for node in nodes.values() for row in node.get("relationship_evidence") or ()]
    result = trace_path(nodes, rows, "Fixture ISP", "hub:gateway/wan1", layer="physical")
    assert [hop["relationship"] for hop in result["paths"][0]["hops"]] == [
        "physical_cabling", "tap_forwarding", "physical_cabling",
    ]
    assert nodes["hub:provider"]["ip"] is None
    [vpn] = [row for row in rows if row["relationship_type"] == "vpn_tunnel" and row["source"] == "manual_site"]
    assert (vpn["remote_device"], vpn["context"]["operational_source"], vpn["context"]["operational_state"]) == (
        "hub:branch", "administrator", "up",
    )
    [span] = [row for row in rows if row["relationship_type"] == "span_observation"]
    assert (span["local_device"], span["source"], span["local_interface"], span["remote_interface"]) == (
        "hub:branch", "manual_span", "site-lan", "monitor1",
    )
    assert trace_path(nodes, rows, "hub:gateway", "hub:branch")["status"] == "unknown_path"


def test_site_inheritance_does_not_cross_operator_boundaries():
    from types import SimpleNamespace

    def edge(local, remote, layer):
        return asdict(RelationshipEvidence(local, None, None, "controller_uplink", "unifi_ports:fixture", STAMP,
                                           "current", "inferred", remote, None, {"layer": layer}))

    def node(key, role, fields=None, rows=None):
        return Node(key=key, kind="hub", name=key, ip=None, mac=None, icon="mdi:lan", link=None, status="online",
                    topology_role=role, fields=fields or {}, relationship_evidence=rows or [])

    nodes = {
        "hub:gateway": node("hub:gateway", "gateway", {"Site": "Example local", "Site verified at": STAMP}),
        "hub:remote": node("hub:remote", "remote_gateway", {"Site": "Example remote", "Site verified at": STAMP}),
        "hub:wired": node("hub:wired", "access_point", rows=[edge("hub:wired", "hub:remote", "physical")]),
        "hub:mesh": node("hub:mesh", "access_point", rows=[edge("hub:mesh", "hub:wired", "wireless")]),
    }
    coordinator = SimpleNamespace(_physical_entries=lambda nodes, root: ({key: {} for key in nodes}, {}))
    NetOrbitCoordinator._attach_sites(coordinator, nodes)
    evidence = nodes["hub:gateway"].relationship_evidence
    assert {(row["local_device"], row["remote_device"]) for row in evidence if row["classification"] == "inferred"} == {
        ("hub:wired", "site:example remote"), ("hub:mesh", "site:example remote"),
    }
    nodes["hub:wired"].relationship_evidence.append(edge("hub:wired", "hub:gateway", "physical"))
    nodes["hub:gateway"].relationship_evidence = []
    NetOrbitCoordinator._attach_sites(coordinator, nodes)
    assert all(row["classification"] == "confirmed" for row in nodes["hub:gateway"].relationship_evidence)


def test_reachable_monitor_does_not_create_a_physical_attachment():
    key = "hub:controller"
    devices = {key: {"kind": "hub", "status": "unknown", "role": "switch"}}
    item = asdict(RelationshipEvidence(
        key, None, None, "monitoring_metric", "zabbix_items", STAMP, "current", "confirmed",
        "zabbix:host:2300", None, {"metric": "icmpping", "supported": True, "value": 1, "layer": "monitoring"},
    ))
    assert connectivity(devices, [item]) == {key: "reachable_attachment_unresolved"}


async def test_wire_mesh_and_association_keep_separate_port_namespaces(hass, fake_net):
    from datetime import UTC, datetime

    client, core, ap, mesh = ("00:00:5e:00:53:61", "00:00:5e:00:53:62", "00:00:5e:00:53:63", "00:00:5e:00:53:64")
    now = int(datetime.now(UTC).timestamp())
    _lab(fake_net)
    _unifi(hass, [{"mac": client, "ap_mac": mesh, "last_seen": now, "essid": "Example mesh"}], [
        {"mac": core, "last_seen": now, "type": "usw", "port_table": [
            {"port_idx": 3, "ifname": "0/3", "name": "Example AP port", "up": True, "speed": 1000},
        ]},
        {"mac": ap, "last_seen": now, "type": "uap",
         "uplink": {"uplink_mac": core, "uplink_remote_port": 3, "port_idx": 1, "type": "wire"}},
        {"mac": mesh, "last_seen": now, "type": "uap",
         "uplink": {"uplink_mac": ap, "uplink_remote_port": 1, "port_idx": 1, "type": "wireless"}},
    ])
    entry = _entry("auto")
    await _setup(hass, entry)
    rows = [row for node in entry.runtime_data.data.nodes.values() for row in node.relationship_evidence or ()]
    uplinks = {row["context"]["layer"]: row for row in rows if row["relationship_type"] == "controller_uplink"}
    assert uplinks["physical"]["remote_interface"] == "0/3"
    assert uplinks["wireless"]["local_interface"] is None and uplinks["wireless"]["remote_interface"] is None
    assert uplinks["wireless"]["context"]["reported_remote_port"] == 1
    assert any(row["relationship_type"] == "wireless_association" for row in rows)
