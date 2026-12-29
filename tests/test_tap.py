"""Verified Garland topology separates forwarding from traffic copies."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path

import pytest

from homeassistant.core import HomeAssistant

from custom_components.netorbit.diagnostics import async_get_config_entry_diagnostics
from custom_components.netorbit.paths import trace_path
from custom_components.netorbit.physical import PhysicalEndpoints
from custom_components.netorbit.snmp import InterfaceInfo, InterfaceInventory
from custom_components.netorbit.tap import capture_paths, parse_taps, tap_evidence
from custom_components.netorbit.zabbix import ZabbixSnapshot, collect_zabbix, zabbix_connection, zabbix_evidence

from .test_auto_and_tools import _network
from .test_fortinet import TOKEN, _fortigate, _lab, _run
from .test_integration import _entry, _node_states, _setup

STAMP = "2026-01-01T12:00:00+00:00"
TAP = {
    "id": "tap-test", "model": "Synthetic model", "reference": "Synthetic verification", "verified_at": STAMP,
    "network_ports": ["A", "B"], "monitor_ports": ["M1", "M2"], "aggregate_ports": ["M1"],
    "management_device": "hub:core_switch",
    "forwarding": [{"from": "A", "to": "B"}, {"from": "B", "to": "A"}],
    "copies": [{"from": "A", "to": "B", "output": "M1"}],
    "cables": [
        {"local_interface": "A", "remote_device": "hub:gateway", "remote_interface": "wan0", "observed_at": STAMP},
        {"local_interface": "M1", "remote_device": "example-corelight", "remote_interface": "capture0",
         "observed_at": STAMP, "tool": "corelight"},
    ],
}


def test_rejects_forwarding_through_a_monitor_port() -> None:
    invalid = {**TAP, "forwarding": [{"from": "A", "to": "M1"}]}
    with pytest.raises(ValueError):
        parse_taps([invalid])


def test_conflicting_capture_records_preserve_the_visibility_gap() -> None:
    raw = deepcopy(TAP)
    raw["cables"].append({
        "local_interface": "M1", "remote_device": "example-netmon", "remote_interface": "capture0",
        "tool": "netmon", "observed_at": STAMP,
    })
    rows = tap_evidence(parse_taps([raw])[0], set(), {})
    captures = [row for row in rows if row.relationship_type == "monitor_cabling"]
    assert len(captures) == 2 and all(row.classification == "conflicting" for row in captures)
    assert {row.local_interface for row in rows if row.relationship_type == "visibility_gap"} == {"A", "B"}


async def test_tap_config_reaches_sensor_with_separate_forwarding_and_monitor_paths(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    fake_net.interfaces["192.0.2.2"] = InterfaceInventory({200: InterfaceInfo(name="A", oper_status=1)})
    entry = _entry("auto", garland_taps=[TAP])
    await _setup(hass, entry)
    router = _node_states(hass)["Router"].attributes
    rows = router["relationship_evidence"]
    forward = [r for r in rows if r["relationship_type"] == "tap_forwarding"]
    assert [(r["local_interface"], r["remote_interface"]) for r in forward] == [("A", "B"), ("B", "A")]
    assert all(r["context"]["layer"] == "physical" and r["observed_at"] == STAMP for r in forward)
    copy = next(r for r in rows if r["relationship_type"] == "monitor_copy")
    assert copy["remote_interface"] == "M1" and copy["context"]["layer"] == "monitoring"
    gap = next(r for r in rows if r["relationship_type"] == "visibility_gap")
    assert gap["classification"] == "unknown" and gap["context"]["observed_direction"] == {"from": "B", "to": "A"}
    port = next(r for r in rows if r["relationship_type"] == "tap_port" and r["local_interface"] == "A")
    assert port["context"]["reported_interfaces"][0]["if_index"] == 200
    assert "example-corelight" not in str(await async_get_config_entry_diagnostics(hass, entry))


async def test_manual_isp_cable_and_remote_site_survive_refresh_and_backup(hass: HomeAssistant, fake_net):
    from custom_components.netorbit.actions import atlas_inputs, export_config, import_config
    from custom_components.netorbit.history import AtlasHistory

    _network(fake_net)
    provider = {"id": "example_handoff", "name": "Example handoff", "type": "other", "source": "manual",
                "fields": {"Topology role": "isp"}}
    remote = {"id": "branch", "name": "Example branch gateway", "type": "router", "source": "manual",
              "fields": {"Topology role": "remote gateway", "Site": "Example branch", "Site verified at": STAMP}}
    cable = {"local_interface": "handoff", "remote_device": "Router", "remote_interface": "wan", "observed_at": STAMP}
    provider["verified_cabling"] = [cable]
    entry = _entry("auto", hubs=[provider, remote], garland_taps=[TAP])
    await _setup(hass, entry)
    coord = entry.runtime_data
    backup = export_config(coord)
    assert backup["garland_taps"] == [TAP]
    gateway = next(hub for hub in backup["hubs"] if hub["id"] == "gateway")
    gateway["fields"] = {"Site": "Example local", "Site verified at": STAMP,
                         "VPN peer": "Example branch gateway", "VPN interface": "branch-vpn", "VPN verified at": STAMP}
    await import_config(hass, entry, coord, backup, replace=True)
    coord._atlas = AtlasHistory.load(coord._atlas.payload())
    coord.async_rebuild()
    devices, evidence = atlas_inputs(coord)
    assert devices["hub:example_handoff"]["role"] == "isp"
    assert devices["hub:branch"]["link"] is None
    verified = next(row for row in evidence if row["source"] == "manual_cabling")
    assert (verified["local_device"], verified["remote_device"]) == ("hub:example_handoff", "hub:gateway")
    assert verified["classification"] == "confirmed" and verified["observed_at"] == STAMP
    vpn = next(row for row in evidence if row["relationship_type"] == "vpn_tunnel")
    assert vpn["remote_device"] == "hub:branch" and vpn["classification"] == "confirmed"
    assert vpn["context"]["operational_state"] == "unknown"
    assert trace_path(devices, evidence, "hub:gateway", "hub:branch")["status"] == "unknown_path"
    assert sum(row["relationship_type"] == "site_membership" for row in evidence) == 2
    assert export_config(coord)["garland_taps"] == [TAP]


async def test_modular_chassis_identity_and_path_resolution(hass: HomeAssistant, fake_net) -> None:
    raw = rc2_configuration()
    raw["cables"][1]["remote_device"] = "West switch"
    _lab(fake_net)
    fake_net.alive.update({"192.0.2.3", "192.0.2.240"})
    fake_net.snmp["192.0.2.240"] = fake_net.snmp["192.0.2.2"]
    fake_net.interfaces["192.0.2.240"] = InterfaceInventory({24: InterfaceInfo(name="port24", oper_status=1)})
    entry = _entry("auto", garland_taps=[raw], fortigate_host="192.0.2.1", fortigate_token=TOKEN, hubs=[
        {"id": "tap-management", "name": "TAP management", "host": "192.0.2.3", "type": "other"},
        {"id": "rc2-west", "name": "West switch", "host": "192.0.2.240", "type": "switch"},
    ])
    with _fortigate():
        await _run(hass, entry)
    nodes = {
        s.attributes["node_key"]: {**s.attributes, "name": s.attributes["label"]}
        for s in _node_states(hass).values()
    }
    router = nodes["hub:gateway"]
    assert router["topology_role"] == "firewall"
    rows = [row for node in nodes.values() for row in (node.get("relationship_evidence") or ())]
    tap = "tap:rc2-chassis"
    evidence = [row for row in rows if row["local_device"] == tap]
    bindings = {row["context"]["management_node_key"] for row in evidence if row["relationship_type"] == "tap_port"}
    assert bindings == {"hub:tap-management"}
    cable = next(row for row in evidence if row["local_interface"] == "pair-a/B" and row["relationship_type"] == "physical_cabling")
    assert cable["remote_device"] in nodes and cable["remote_interface"] == "port24"
    assert cable["context"]["remote_interface_reference"] == "if-index:24"
    unknown = next(row for row in evidence if row["remote_device"] == "unresolved-uplink.example")
    assert unknown["context"]["remote_device_resolution"] == "unresolved" and unknown["remote_interface"] == "eth3"
    copies = [row for row in evidence if row["relationship_type"] == "monitor_copy"]
    assert {(row["local_interface"], row["remote_interface"]) for row in copies} == {
        ("pair-a/A", "pair-a/M1"), ("pair-a/A", "pair-b/M1"), ("pair-b/B", "pair-b/M1"),
    }
    assert all(row["context"]["layer"] == "monitoring" for row in copies)
    assert any(row["local_interface"] == "pair-b/spare" for row in evidence if row["relationship_type"] == "tap_port")
    peer = cable["remote_device"]
    for source, target in [("hub:gateway/wan1", f"{peer}/port24"), (f"{peer}/port24", "hub:gateway/wan1")]:
        result = trace_path(nodes, rows, source, target, layer="physical")
        assert [hop["relationship"] for hop in result["paths"][0]["hops"]] == [
            "physical_cabling", "tap_forwarding", "physical_cabling",
        ]
    rows.append({
        **cable, "relationship_type": "protocol_adjacency", "source": "synthetic_lldp",
        "local_device": "hub:gateway", "local_interface": "wan1", "remote_device": peer,
    })
    result = trace_path(nodes, rows, "hub:gateway/wan1", f"{peer}/port24", layer="physical")
    assert len(result["paths"]) == 1 and len(result["paths"][0]["hops"]) == 3
    assert trace_path(nodes, rows, "hub:gateway/wan1", "unresolved-uplink.example")["status"] == "unknown_path"
    assert trace_path(nodes, rows, "hub:gateway/wan1", "NetMon capture")["status"] == "unknown_endpoint"
    assert trace_path(nodes, rows, "TAP management/pair-a/A", f"{peer}/port24")["source"] == tap
    ambiguous = PhysicalEndpoints({
        "a": {"aliases": ("same.example",)}, "b": {"aliases": ("same.example",)},
    })
    assert ambiguous.device("Same.Example.") == ("Same.Example.", "ambiguous")


def rc2_configuration() -> dict:
    return json.loads((Path(__file__).parent / "fixtures" / "atlas_rc2.json").read_text())


async def test_tap_reconciles_management_and_virtual_endpoints_independently(hass: HomeAssistant, fake_net) -> None:
    from copy import deepcopy
    from unittest.mock import patch

    from custom_components.netorbit.coordinator import NetOrbitCoordinator
    from custom_components.netorbit.snmp import ProbeResult

    _lab(fake_net)
    fake_net.alive.add("192.0.2.3")
    fake_net.arp["192.0.2.3"] = "00:00:5e:00:53:c3"
    fake_net.snmp["192.0.2.3"] = ("public", ProbeResult(descr="Synthetic TAP", name="rc2-chassis", bridge=False))
    proxmox = json.loads((Path(__file__).parent / "fixtures" / "atlas_rc4_proxmox.json").read_text())
    tap = deepcopy(rc2_configuration())
    tap["management_device"] = "RC2-CHASSIS"
    tap["cables"][2].update(remote_device="synthetic-lab/pve-lab", remote_interface="eno1")
    tap["cables"][4].update(remote_device="pve-lab", remote_interface="eno2")
    creds = {"url": "https://192.0.2.200:8006", "token_id": "atlas@pve!test", "token_secret": TOKEN}
    entry = _entry("manual", garland_taps=[tap], proxmox_clusters={"synthetic-lab": creds})

    async def read(_session, connection, path):
        return proxmox.get(path)

    with patch("custom_components.netorbit.coordinator.proxmox_get", side_effect=read):
        await _setup(hass, entry)
    coordinator: NetOrbitCoordinator = entry.runtime_data
    rows = _node_states(hass)["Router"].attributes["relationship_evidence"]
    ports = [row for row in rows if row["relationship_type"] == "tap_port"]
    assert {row["context"]["management_node_key"] for row in ports} == {"00:00:5e:00:53:c3"}
    assert {row["context"]["management_resolution"] for row in ports} == {"resolved"}
    host = "proxmox:synthetic-lab:node:pve-lab"
    cable = next(row for row in rows if row["relationship_type"] == "physical_cabling" and row["remote_device"] == host)
    assert cable["remote_interface"] == "eno1" and cable["context"]["remote_reference"] == "synthetic-lab/pve-lab"
    capture = next(row for row in rows if row["relationship_type"] == "monitor_cabling" and row["remote_device"] == host)
    assert capture["classification"] == "confirmed"
    assert capture["context"]["capture_link"] == "down"
    assert capture["context"]["capture_delivery"] == "unverified"
    assert capture["context"]["remote_device_resolution"] == "resolved"
    assert next(row for row in ports if row["local_interface"] == "pair-b/spare")["context"]["output_usage"] == "unused"
    assert any(r["relationship_type"] == "virtual_host_interface" and r["context"]["bridge_ports"] == ["eno1"] for r in rows)

    # Two Proxmox clusters can report the same short name. A qualified reference remains usable.
    nodes = coordinator.data.nodes
    root = nodes["hub:gateway"]
    root.relationship_evidence.append({
        **next(row for row in rows if row["relationship_type"] == "virtual_host"),
        "local_device": "proxmox:other:node:pve-lab",
        "context": {"cluster": "other", "name": "pve-lab"},
    })
    entries, redirects = coordinator._physical_entries(nodes, root)
    index = PhysicalEndpoints(entries, redirects)
    assert index.device("pve-lab") == ("pve-lab", "ambiguous")
    assert index.device("synthetic-lab/pve-lab") == (host, "resolved")


def test_monitor_cable_follows_configured_bridge_without_claiming_delivery() -> None:
    def row(local, interface, remote, port, kind, **context):
        return {
            "local_device": local, "local_interface": interface, "remote_device": remote,
            "remote_interface": port, "relationship_type": kind, "classification": "confirmed",
            "freshness": "current", "source": "synthetic", "observed_at": STAMP, "context": context,
        }

    tap, host, sensor = "tap:fixture", "proxmox:fixture:node:pve", "proxmox:fixture:guest:lxc:7"
    rows = [
        row(tap, "M1", host, "capture-nic", "monitor_cabling", remote_interface_resolution="resolved", tool="corelight"),
        row(host, "capture-nic", host, "mirror-bridge", "virtual_bridge_membership", member_type="bridge",
            member_resolution="resolved"),
        row(sensor, "eth0", host, "mirror-bridge", "virtual_interface", bridge_resolution="resolved", vlan_id=40),
        row(host, "capture-nic", None, None, "monitoring_metric", key="net.if.status[fixture]", value=1, reported_interface="fixture"),
        row(sensor, "eth0", None, None, "monitoring_metric", key="net.if.get.in[fixture]", value=8000, units="bps", reported_interface="fixture"),
        row(sensor, None, "zabbix:host:1", None, "monitoring_metric", key="corelight.export.last_received[humio]",
            value=int(datetime.fromisoformat(STAMP).timestamp()), units="unixtime"),
        row(sensor, None, "zabbix:host:1", None, "monitoring_metric", key="corelight.publication.zeek.state",
            status_value="on_schedule", value=None),
        row(sensor, None, "zabbix:host:2", None, "monitoring_metric", key="corelight.export.last_received[humio]",
            value=None, units="unixtime"),
    ]
    paths, limited = capture_paths(rows, datetime.fromisoformat(STAMP))
    assert not limited
    assert [(path.local_interface, path.remote_interface) for path in paths if path.relationship_type == "capture_path"] == [
        ("capture-nic", "mirror-bridge"), ("mirror-bridge", "eth0"),
    ]
    assert all(path.context["capture_delivery"] == "unverified" for path in paths if path.relationship_type == "capture_path")
    assert any(path.relationship_type == "application_ingestion" and path.context["verification_status"] == "receiver_confirmation"
               and path.context["receipt_scope"] == "sensor" and path.remote_device == "zabbix:host:1" for path in paths)
    assert any(path.relationship_type == "application_ingestion" and path.context["verification_status"] == "receiver_unverified"
               and path.remote_device == "zabbix:host:2" and path.context["value"] is None for path in paths)
    observations = {path.context.get("stage"): path.context.get("observation") for path in paths}
    assert observations["operational_link"] == "up" and observations["guest_ingress"] == "observed"
    assert observations["archive_publication"] == "on_schedule"
    assert "application_processing" not in observations
    assert capture_paths(rows, datetime.fromisoformat(STAMP), maximum=1)[1]

    rows[4]["freshness"] = "stale"
    rows.append(row(sensor, None, None, None, "monitoring_metric", key="corelight.processes.state",
                    status_value="fresh", value=None))
    paths, _ = capture_paths(rows, datetime.fromisoformat(STAMP))
    ingress = next(path for path in paths if path.context.get("stage") == "guest_ingress")
    assert ingress.context["observation"] is None and ingress.freshness == "stale"
    health = next(path for path in paths if path.context.get("stage") == "sensor_health")
    assert health.freshness == "current" and health.context["observation"] == "fresh"


async def test_capture_assurance_uses_native_zabbix_item_shapes() -> None:
    now = datetime.fromisoformat(STAMP)
    epoch = str(int(now.timestamp()))
    raw = [
        ("net.if.get.operstate[eno1]", "6", "3", "", epoch),
        ("net.if.status[eno1]", "1", "3", "", epoch),
        ("net.if.get.operstate[eno2]", "1", "3", "", epoch),
        ("net.if.get.in[eno1]", "0", "3", "!bps", "0"),
        ("net.if.in[eno1]", "0", "3", "bps", epoch),
        ("corelight.suricata_packets_s", "200", "0", "!pps", epoch),
        ("corelight.publication.suricata.state", "on_schedule", "1", "", epoch),
        ("corelight.source.suricata.inspection", "incomplete", "1", "", epoch),
        ("corelight.source.suricata.state", "4", "3", "", epoch),
        ("corelight.export.last_received[utmstack]", epoch, "3", "unixtime", epoch),
        ("corelight.export.probe_state[utmstack]", "api_failure", "1", "", epoch),
    ]

    async def get(method, params):
        if method == "host.get":
            return [{"hostid": "1", "host": "synthetic-capture"}]
        if method == "item.get" and params.get("output") == ["itemid", "delay"]:
            return [{"itemid": "40", "delay": "1m"}]
        if method == "item.get":
            return [{"hostid": "1", "itemid": str(i), "key_": key, "lastvalue": value, "value_type": value_type,
                     "units": units, "lastclock": clock, "state": "0", "delay": "0", "master_itemid": "40"}
                    for i, (key, value, value_type, units, clock) in enumerate(raw, 1)
                    if int(value_type) in params["filter"]["value_type"]]
        return []

    devices = {"sensor": {"zabbix_host_id": "1", "interfaces": [{"name": "eno1"}, {"name": "eno2"}]}}
    snapshot = await collect_zabbix(get, ZabbixSnapshot(), STAMP)
    metrics, _ = zabbix_evidence(zabbix_connection("https://zabbix.example", TOKEN, 60), snapshot, devices, now)
    config = deepcopy(TAP)
    config["cables"][1].update(remote_device="sensor", remote_interface="eno1")
    config["cables"].append({**config["cables"][1], "local_interface": "M2", "remote_interface": "eno2"})
    rows = tap_evidence(parse_taps([config])[0], devices.keys(), {}, endpoints=PhysicalEndpoints(devices), now=now)
    paths, _ = capture_paths([asdict(row) for row in [*rows, *metrics["sensor"]]], now)
    evidence = {(r.context.get("output"), r.context.get("key")): r for r in paths}
    assert evidence["M1", "net.if.get.operstate[eno1]"].context["observation"] == "up"
    assert evidence["M1", "net.if.status[eno1]"].context["observation"] == "up"
    assert evidence["M2", "net.if.get.operstate[eno2]"].context["observation"] == "not_present"
    missing = evidence["M1", "net.if.get.in[eno1]"]
    assert (missing.freshness, missing.context["value"], missing.context["observation"]) == ("unknown", None, None)
    assert evidence["M1", "net.if.in[eno1]"].context["observation"] == "no_ingress_in_sample"
    assert evidence["M1", "corelight.suricata_packets_s"].freshness == "stale"
    assert evidence["M1", "corelight.publication.suricata.state"].context["observation"] == "on_schedule"
    assert evidence["M1", "corelight.source.suricata.inspection"].context["observation"] == "incomplete"
    assert evidence["M1", "corelight.export.last_received[utmstack]"].context["verification_status"] == "receiver_unverified"
    assert not any(row.relationship_type == "capture_delivery" for row in paths)


def test_a_sensor_without_an_interface_inventory_reports_the_cabled_port_by_name() -> None:
    def row(kind, device, port, remote=None, remote_port=None, **context):
        return {"local_device": device, "local_interface": port, "local_port": None, "relationship_type": kind, "source": "fixture",
                "observed_at": STAMP, "freshness": "current", "classification": "confirmed", "remote_device": remote,
                "remote_interface": remote_port, "context": context}

    def counter(device, name, resolution="unresolved", port=None):
        return row("monitoring_metric", device, port, key=f'net.if.get.in["{name}"]', metric="net.if.get.in", value=8000, units="bps",
                   reported_interface=name, interface_resolution=resolution, item_id=name)

    rows = [
        row("monitor_cabling", "tap:lab", "D2", "hub:sensor", "eth0", remote_device_resolution="resolved", tool="corelight"),
        counter("hub:sensor", "eth0"), counter("hub:sensor", "eth1"), counter("hub:other", "eth0"), counter("hub:sensor", "ETH0", "ambiguous"),
    ]
    paths, _ = capture_paths(rows, datetime.fromisoformat(STAMP))
    assert [(path.local_device, path.local_interface, path.context["output"], path.context["stage"], path.context["observation"],
             path.context["source_item_id"]) for path in paths] == [("hub:sensor", "eth0", "D2", "interface_ingress", "observed", "eth0")]
