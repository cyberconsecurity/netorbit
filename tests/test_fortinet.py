"""FortiSwitches behind a FortiGate (FortiLink): hubs, placement and ports from the FortiGate's REST API.

The payloads mirror FortiOS 7.4 responses, with made-up serials and documentation addresses.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from homeassistant.core import HomeAssistant

from custom_components.netorbit.actions import export_config, import_config
from custom_components.netorbit.diagnostics import async_get_config_entry_diagnostics
from custom_components.netorbit.fortinet import (
    DEVICES_PATH,
    INTERFACES_PATH,
    ARP_PATH,
    ARP_PATHS,
    LLDP_PATH,
    LOGICAL_READS,
    STATUS_PATH,
    SwitchCounterSample,
    parse_fortigate_arp,
    parse_fortigate_logical,
    policy_forwards,
    tunnel_state,
    parse_fortigate_ports,
    parse_fortiswitches,
    port_label,
    port_number,
    switch_name,
)

from .test_auto_and_tools import SW_MAC, _network
from .test_integration import _entry, _node_states, _setup

CORE = "S124EF0000000001"
EDGE = "S108EP0000000002"
FGT = "FGT60F0000000000"
LAB_MAC = "00:00:5e:00:53:b0"  # a machine on the core FortiSwitch, port 7
CAM_MAC = "00:00:5e:00:53:b1"  # a camera on the edge FortiSwitch, port 3
TOKEN = "example-token-not-real"


def _port(n: int, up: bool, speed: int = 0, **extra) -> dict:
    return {"interface": f"port{n}", "fortilink_port": False, "isl_peer_device_name": "", "isl_peer_port_name": "",
            "status": "up" if up else "down", "speed": speed if up else 0, **extra}


STATUS = {"http_method": "GET", "status": "success", "results": [
    {"serial": CORE, "switch-id": CORE, "status": "Connected", "os_version": "S124EF-v7.6.8-build1164,260709 (GA)",
     "connecting_from": "192.0.2.240", "ports": [
         _port(1, True, 100), _port(2, False), _port(7, True, 1000),
         _port(23, True, 1000, isl_peer_device_name=EDGE, isl_peer_port_name="port8"),
         _port(24, True, 1000, fortilink_port=True, fgt_peer_device_name=FGT, fgt_peer_port_name="FortiLink"),
     ]},
    {"serial": EDGE, "switch-id": "Garage FSW", "status": "Connected", "os_version": "S108EP-v7.4.9-build946,260122 (GA)",
     "connecting_from": "192.0.2.241", "ports": [
         _port(3, True, 100), _port(4, False),
         _port(8, True, 1000, isl_peer_device_name=CORE, isl_peer_port_name="port23"),
     ]},
]}
DEVICES = {"http_method": "GET", "status": "success", "results": [
    {"mac": LAB_MAC, "port_name": "port7", "switch_id": CORE, "vlan_id": 1, "port_id": 7, "last_seen": 39},
    {"mac": CAM_MAC, "port_name": "port3", "switch_id": EDGE, "vlan_id": 1, "port_id": 3, "last_seen": 12},
    # Learned over the ISL and the FortiLink: belongs to the switch at the far end, so it is dropped here.
    {"mac": CAM_MAC, "port_name": "port23", "switch_id": CORE, "vlan_id": 1, "port_id": 23, "last_seen": 12},
    {"mac": LAB_MAC, "port_name": "port8", "switch_id": EDGE, "vlan_id": 1, "port_id": 8, "last_seen": 39},
]}


def test_parse_builds_the_chain_tables_and_ports() -> None:
    sw = parse_fortiswitches(STATUS, DEVICES)
    core, edge = sw[CORE], sw[EDGE]
    assert core.parent is None and core.uplink == 24 and core.down == {23: EDGE}
    assert edge.parent == CORE and edge.uplink == 8 and edge.down == {}
    assert core.table == {LAB_MAC: 7} and edge.table == {CAM_MAC: 3}
    assert core.ports[1] == {"name": "port1", "speed": 100, "up": True}
    assert core.ports[2]["up"] is False and core.ports[2]["speed"] is None
    assert core.name == "FortiSwitch 124EF-0001" and edge.name == "Garage FSW"
    assert core.ip == "192.0.2.240" and core.model == "S124EF"


def test_parse_helpers_and_bad_input() -> None:
    assert port_number("port23") == 23 and port_number("internal") is None and port_number(None) is None
    assert switch_name("S108EP0000000002", "S108EP0000000002", "S108EP") == "FortiSwitch 108EP-0002"
    assert parse_fortiswitches(None, None) == {}
    assert parse_fortiswitches({"results": "nonsense"}, {"results": [None, 3]}) == {}


def _phys(mac: str, up: bool = True, speed: float = 1000.0, alias: str = "") -> dict:
    return {"mac": mac, "link": up, "speed": speed if up else 0.0, "alias": alias}


INTERFACES = {"http_method": "GET", "status": "success", "results": {
    "wan1": _phys("00:00:5e:00:53:e1"),
    "wan2": _phys("00:00:5e:00:53:e2", up=False, alias="(Management_Use)"),
    "internal1": _phys("00:00:5e:00:53:e3"),
    "internal2": _phys("00:00:5e:00:53:e4", speed=100.0),
    "internal3": _phys("00:00:5e:00:53:e7", alias="(Wi-Fi router)"),
    "a": _phys("00:00:5e:00:53:e5", alias="(Backup WAN)"),
    "b": _phys("00:00:5e:00:53:e6"),
    "modem": _phys("00:00:00:00:00:00", up=False),
    "LabVLAN": _phys("00:00:00:00:00:00"),  # a VLAN: no MAC of its own, not a port
}}
LLDP = {"http_method": "GET", "status": "success", "results": [
    {"mac": "00:00:5e:00:53:c2", "chassis_id": "00:00:5E:00:53:C1", "port_name": "b", "port_id": "port24",
     "system_name": CORE, "addresses": [{"type": "ipv4", "address": "192.0.2.240"}]},
    # The UniFi-style core switch from the shared test network, heard on internal2 by its MAC.
    {"mac": SW_MAC, "chassis_id": SW_MAC, "port_name": "internal2", "port_id": "Port 1", "system_name": "core-switch"},
    {"mac": "00:00:5e:00:53:cf", "chassis_id": "00:00:5e:00:53:cf", "port_name": "nonexistent", "system_name": "x"},
]}


def test_parse_fortigate_ports_keeps_physical_ports_and_matches_lldp() -> None:
    ports, nbs = parse_fortigate_ports(INTERFACES, LLDP)
    assert [p["name"] for p in ports.values()] == ["wan1", "wan2", "internal1", "internal2", "internal3", "a", "b"]
    by = {p["name"]: (n, p) for n, p in ports.items()}
    assert by["internal2"][1] == {"name": "internal2", "label": "int2", "alias": None, "speed": 100, "up": True,
                                "mac": "00:00:5e:00:53:e4"}
    assert by["wan2"][1]["up"] is False and by["wan2"][1]["speed"] is None and by["wan2"][1]["alias"] == "Management_Use"
    assert [(nb["port_name"], nb["system_name"]) for nb in nbs] == [
        ("b", CORE), ("internal2", "core-switch"), ("nonexistent", "x"),
    ]
    assert nbs[0]["remote_interface"] == "port24" and nbs[2]["port"] is None
    assert nbs[0]["ip"] == "192.0.2.240" and nbs[0]["port"] == by["b"][0]
    assert port_label("internal3") == "int3" and port_label("wan1") == "wan1" and port_label("b") == "b"
    assert parse_fortigate_ports(None, None) == ({}, [])


WIFI_ROUTER_IP = "203.0.113.2"  # a Wi-Fi router of its own (an AmpliFi, say) on FortiGate port internal3
WIFI_ROUTER_MAC = "00:00:5e:00:53:d0"
PHONE_IP = "203.0.113.20"  # a phone on that router, on a subnet Home Assistant isn't on
PHONE_MAC = "00:00:5e:00:53:d1"
ARP = {"http_method": "GET", "status": "success", "results": [
    {"ip": WIFI_ROUTER_IP, "age": 3, "mac": WIFI_ROUTER_MAC, "interface": "internal3"},
    {"ip": PHONE_IP, "age": 12, "mac": PHONE_MAC, "interface": "internal3"},
    {"ip": "192.0.2.12", "age": 1, "mac": "00:00:5e:00:53:99", "interface": "lan"},  # ARP in HA wins for the NAS
    {"ip": "203.0.113.99", "age": 1, "mac": "00:00:00:00:00:00", "interface": "internal3"},  # incomplete entry
]}


def test_parse_fortigate_arp() -> None:
    arp = parse_fortigate_arp(ARP)
    assert arp[PHONE_IP] == (PHONE_MAC, "internal3")
    assert "203.0.113.99" not in arp
    assert parse_fortigate_arp(None) == {}


def _fortigate(fail: bool = False, ports: bool = True, arp_path: str = ARP_PATH):
    async def get(_self, path):
        if fail:
            raise OSError("unreachable")
        if path in (INTERFACES_PATH, LLDP_PATH, *ARP_PATHS) and not ports:
            raise PermissionError("403: the token's profile has no Network read")
        if path in ARP_PATHS and path != arp_path:
            raise LookupError("404: not on this FortiOS")
        return {STATUS_PATH: STATUS, DEVICES_PATH: DEVICES, INTERFACES_PATH: INTERFACES, LLDP_PATH: LLDP, arp_path: ARP}[path]
    return patch("custom_components.netorbit.coordinator.NetOrbitCoordinator._fortigate_get", autospec=True, side_effect=get)


def _lab(fake_net) -> None:
    _network(fake_net)
    fake_net.alive |= {"192.0.2.30", "192.0.2.31"}
    fake_net.arp["192.0.2.30"] = LAB_MAC
    fake_net.arp["192.0.2.31"] = CAM_MAC
    fake_net.dns["192.0.2.30"] = "lab-host.lan"
    fake_net.dns["192.0.2.31"] = "garage-cam.lan"


async def _run(hass, entry) -> None:
    await _setup(hass, entry)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_fortiswitches_become_hubs_with_devices_and_ports(hass: HomeAssistant, fake_net) -> None:
    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    with _fortigate():
        await _run(hass, entry)
    hubs = {h.get("forti_serial"): h for h in entry.options["hubs"] if h.get("forti_serial")}
    assert hubs[CORE]["parent"] == "gateway" and hubs[CORE]["parent_locked"] and hubs[CORE]["type"] == "switch"
    assert hubs[EDGE]["parent"] == hubs[CORE]["id"] and hubs[EDGE]["parent_locked"]
    assert hubs[CORE]["fields"]["Management IP"] == "192.0.2.240"

    nodes = _node_states(hass)
    lab, cam = nodes["lab-host"].attributes, nodes["garage-cam"].attributes
    assert lab["link"] == f"hub:{hubs[CORE]['id']}" and lab["placement"] == "fortigate" and lab["port"] == 7 and lab["port_speed"] == 1000
    assert cam["link"] == f"hub:{hubs[EDGE]['id']}" and cam["port"] == 3 and cam["port_speed"] == 100
    core = next(n.attributes for n in nodes.values() if n.attributes.get("node_key") == f"hub:{hubs[CORE]['id']}")
    ports = {p["port"]: p for p in core["ports"]}
    assert ports[24]["uplink"] is True
    assert ports[23]["nodes"] == [f"hub:{hubs[EDGE]['id']}"] and ports[23]["speed"] == 1000
    assert ports[2]["up"] is False
    evidence = core["relationship_evidence"]
    isl = next(r for r in evidence if r["context"].get("protocol") == "isl")
    assert (isl["local_interface"], isl["remote_interface"], isl["classification"]) == ("port23", "port8", "confirmed")
    assert isl["remote_device"] == f"hub:{hubs[EDGE]['id']}"
    transit = next(r for r in evidence if r["source"] == "fortiswitch_detected_device" and r["local_port"] == 23)
    assert transit["classification"] == "inferred" and transit["context"]["vlan_id"] == 1
    # The rest of the network is untouched.
    assert nodes["nas"].attributes["link"] == "hub:core_switch"


async def test_a_failed_read_keeps_the_last_good_one(hass: HomeAssistant, fake_net) -> None:
    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    with _fortigate():
        await _run(hass, entry)
    before = _node_states(hass)["Router"].attributes
    with _fortigate(fail=True):
        entry.runtime_data.request_sweep()
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    assert _node_states(hass)["lab-host"].attributes["placement"] == "fortigate"
    after = _node_states(hass)["Router"].attributes
    assert after["ports"] == before["ports"]
    assert after["topology_collections"]["fortigate_lldp"]["status"] == "failed"
    assert [r for r in after["relationship_evidence"] if r["source"] == "fortigate_lldp"] == [
        {**r, "freshness": "stale"} for r in before["relationship_evidence"] if r["source"] == "fortigate_lldp"
    ]


async def test_a_removed_fortiswitch_stays_removed(hass: HomeAssistant, fake_net) -> None:
    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    with _fortigate():
        await _run(hass, entry)
        edge = next(h["id"] for h in entry.options["hubs"] if h.get("forti_serial") == EDGE)
        await hass.services.async_call("netorbit", "remove_hub", {"hub": edge}, blocking=True)
        await hass.async_block_till_done()
        entry.runtime_data.request_sweep()
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    assert EDGE not in {h.get("forti_serial") for h in entry.options["hubs"]}
    assert f"fortiswitch:{EDGE}" in entry.options["dismissed_hubs"]


async def test_no_fortigate_no_requests_and_the_token_stays_out_of_diagnostics(hass: HomeAssistant, fake_net) -> None:
    _lab(fake_net)
    entry = _entry("auto")
    with _fortigate() as get:
        await _run(hass, entry)
    assert not get.called
    assert not any(h.get("forti_serial") for h in entry.options["hubs"])

    entry2 = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    entry2.add_to_hass(hass)
    entry2.runtime_data = entry.runtime_data
    diag = await async_get_config_entry_diagnostics(hass, entry2)
    assert TOKEN not in str(diag)
    assert diag["fortigate"]["configured"] is True


async def test_settings_keep_the_token_until_the_address_is_cleared(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    entry = _entry("auto")
    await _setup(hass, entry)
    base = {"mode": "auto", "ping_interval": 60, "discovery_interval": 300, "stale_hours": 24, "ignore_random_mac": True,
            "auto_hubs": True, "group_by_type": True, "check_internet": True, "prefer_dns_names": False, "snmp_enabled": True}

    async def submit(**fields):
        flow = await hass.config_entries.options.async_init(entry.entry_id)
        flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "settings"})
        await hass.config_entries.options.async_configure(flow["flow_id"], {**base, **fields})
        await hass.async_block_till_done()

    with _fortigate():
        await submit(fortigate_host="192.0.2.1", fortigate_token=TOKEN)
        assert entry.options["fortigate_token"] == TOKEN
        await submit(fortigate_host="192.0.2.1:8443")  # token box left empty: the saved one stays
        assert entry.options["fortigate_token"] == TOKEN and entry.options["fortigate_host"] == "192.0.2.1:8443"
        await submit(fortigate_host="")  # address cleared: FortiGate off, token forgotten
        assert entry.options["fortigate_token"] == "" and entry.options["fortigate_host"] == ""


async def test_diagnostics_leave_out_addresses_and_secrets(hass: HomeAssistant, fake_net) -> None:
    """The settings section of diagnostics never carries the FortiGate's address or token, nor other subnets."""
    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.1:8443", fortigate_token=TOKEN, extra_subnets=["198.51.100.0/24"])
    with _fortigate():
        await _run(hass, entry)
    text = str(await async_get_config_entry_diagnostics(hass, entry))
    for secret in (TOKEN, "192.0.2.1:8443", "198.51.100.0", "fortigate_token", "fortigate_host", "extra_subnets'"):
        assert secret not in text, secret


async def test_the_router_gets_the_fortigate_ports_and_switches_learn_theirs(hass: HomeAssistant, fake_net) -> None:
    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    with _fortigate():
        await _run(hass, entry)
    nodes = _node_states(hass)
    core_id = next(h["id"] for h in entry.options["hubs"] if h.get("forti_serial") == CORE)
    router = next(n.attributes for n in nodes.values() if n.attributes.get("node_key") == "hub:gateway")
    ports = {p["name"]: p for p in router["ports"]}
    assert set(ports) == {"wan1", "wan2", "internal1", "internal2", "internal3", "a", "b"}
    assert ports["b"]["nodes"] == [f"hub:{core_id}"] and ports["b"]["label"] == "b"
    assert ports["internal2"]["nodes"] == ["hub:core_switch"] and ports["internal2"]["speed"] == 100
    assert ports["wan1"]["uplink"] is True and ports["wan2"]["uplink"] is False
    fsw = next(n.attributes for n in nodes.values() if n.attributes.get("node_key") == f"hub:{core_id}")
    assert fsw["port_name"] == "b" and fsw["port_speed"] == 1000
    assert nodes["core-switch"].attributes["port_name"] == "internal2"


async def test_without_network_read_the_fortiswitches_still_work(hass: HomeAssistant, fake_net) -> None:
    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    with _fortigate(ports=False):
        await _run(hass, entry)
    nodes = _node_states(hass)
    assert nodes["lab-host"].attributes["placement"] == "fortigate"
    router = next(n.attributes for n in nodes.values() if n.attributes.get("node_key") == "hub:gateway")
    assert router["ports"] is None


@pytest.mark.parametrize("arp_path", ARP_PATHS)
async def test_a_router_on_a_routed_fortigate_port_gets_its_devices(hass: HomeAssistant, fake_net, arp_path: str) -> None:
    """A Wi-Fi router of its own on FortiGate port internal3, with a subnet Home Assistant isn't on: the FortiGate's
    ARP table gives the MACs, the router's devices go under it, and the router shows on port internal3. FortiOS 7
    serves the ARP table under network/, some older releases under system/; either is found."""
    _lab(fake_net)
    fake_net.alive |= {WIFI_ROUTER_IP, PHONE_IP}
    hub = {"id": "wifi_router", "name": "Wi-Fi Router", "type": "access_point", "host": WIFI_ROUTER_IP, "parent": "gateway"}
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN, extra_subnets=["203.0.113.0/24"])
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "hubs": entry.options.get("hubs", []) + [hub]})
    with _fortigate(arp_path=arp_path):
        await _run(hass, entry)
        entry.runtime_data.request_sweep()  # the FortiGate's ARP table is used from the sweep after it is read
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    nodes = _node_states(hass)
    phone = next(n.attributes for n in nodes.values() if n.attributes.get("ip") == PHONE_IP)
    assert phone["mac"].lower() == PHONE_MAC
    assert phone["link"] == "hub:wifi_router" and phone["placement"] == "fortigate"
    router = next(n.attributes for n in nodes.values() if n.attributes.get("node_key") == "hub:gateway")
    ports = {p["name"]: p for p in router["ports"]}
    assert ports["internal3"]["nodes"] == ["hub:wifi_router"]
    wifi = next(n.attributes for n in nodes.values() if n.attributes.get("node_key") == "hub:wifi_router")
    assert wifi["port_name"] == "internal3"
    arp_rows = [r for r in router["relationship_evidence"] if r["local_interface"] == "internal3"]
    assert {r["context"]["mac"] for r in arp_rows} == {PHONE_MAC, WIFI_ROUTER_MAC}
    assert all(r["relationship_type"] == "ip_reachability" and r["classification"] == "inferred" for r in arp_rows)
    assert all(r["remote_interface"] is None for r in arp_rows)
    # ARP on Home Assistant's own subnet still wins over the FortiGate's table.
    assert nodes["nas"].attributes["mac"].lower() == "00:00:5e:00:53:12"


async def test_lldp_conflict_manual_cabling_and_source_specific_freshness(hass: HomeAssistant, fake_net) -> None:
    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    lldp = [
        *LLDP["results"], {"port_name": "b", "chassis_id": "synthetic-peer"},
        {"port_name": "a", "chassis_id": "synthetic-third-peer"},
    ]
    arp = [{**ARP["results"][0]}, {**ARP["results"][0], "mac": PHONE_MAC}]
    payloads = {
        INTERFACES_PATH: INTERFACES, LLDP_PATH: {"results": lldp}, ARP_PATH: {"results": arp},
        STATUS_PATH: STATUS, DEVICES_PATH: DEVICES,
    }

    async def get(_self, path):
        return payloads[path]

    def router():
        return _node_states(hass)["Router"].attributes

    with patch("custom_components.netorbit.coordinator.NetOrbitCoordinator._fortigate_get", autospec=True, side_effect=get):
        await _run(hass, entry)
        rows = router()["relationship_evidence"]
        on_b = [r for r in rows if r["local_interface"] == "b"]
        assert len(on_b) == 2 and all(r["classification"] == "conflicting" for r in on_b)
        assert {r["remote_interface"] for r in on_b} == {"port24", None}
        on_a = next(r for r in rows if r["local_interface"] == "a")
        assert on_a["classification"] == "confirmed" and on_a["remote_interface"] is None
        assert len([r for r in rows if r["source"] == "fortigate_arp" and r["classification"] == "conflicting"]) == 2

        coord = entry.runtime_data
        backup = export_config(coord)
        cable = {
            "local_interface": "internal1", "remote_device": "hub:core_switch",
            "remote_interface": "port1", "observed_at": "2026-01-01T00:00:00+00:00",
        }
        backup["hubs"][0]["verified_cabling"] = [cable]
        await import_config(hass, entry, coord, backup)
        assert export_config(coord)["hubs"][0]["verified_cabling"] == [cable]
        manual = next(r for r in router()["relationship_evidence"] if r["source"] == "manual_cabling")
        assert manual["local_port"] is not None and manual["relationship_type"] == "physical_cabling"
        assert manual["classification"] == "confirmed" and manual["observed_at"] == cable["observed_at"]

        payloads[LLDP_PATH] = {"status": "error", "results": []}
        payloads[ARP_PATH] = {"results": []}
        coord.request_sweep()
        await coord.async_refresh()
        await hass.async_block_till_done()
        attrs = router()
        assert attrs["topology_collections"]["fortigate_arp"]["status"] == "success"
        assert attrs["topology_collections"]["fortigate_lldp"]["status"] == "failed"
        assert all(r["source"] != "fortigate_arp" for r in attrs["relationship_evidence"])
        assert next(r for r in attrs["relationship_evidence"] if r["local_interface"] == "a") == {**on_a, "freshness": "stale"}

        payloads[LLDP_PATH] = {"results": []}
        coord.request_sweep()
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert router()["topology_collections"]["fortigate_lldp"]["status"] == "success"
        assert all(r["source"] != "fortigate_lldp" for r in router()["relationship_evidence"])


async def test_logical_reads_are_scoped_and_refresh_independently(hass: HomeAssistant, fake_net) -> None:
    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN, fortigate_vdoms=["root", "lab"])
    before = {
        INTERFACES_PATH: INTERFACES, LLDP_PATH: LLDP, ARP_PATH: ARP,
        STATUS_PATH: STATUS, DEVICES_PATH: DEVICES,
    }
    scoped = {
        ("fortigate_interface_config", "lab"): [
            {"name": "uplink", "type": "aggregate", "role": "wan", "fortilink": "enable", "member": [{"name": "port1"}]},
            {"name": "tenant", "interface": "uplink", "type": "vlan", "vlanid": 120,
             "ip": "198.51.100.1 255.255.255.0", "private-password": "omit-me",  # example-ok: IPv4 netmask
             "snmp-index": 45, "secondary-IP": "enable", "secondaryip": [{"ip": "203.0.113.1/24"}],
             "ipv6": {"ip6-address": "2001:db8::1/64"}},
            {"name": "branch-lan", "type": "hard-switch", "vrf": 2},
        ],
        ("fortigate_hardware_switches", "lab"): [
            {"name": "branch-lan", "physical-switch": "fixture-fabric", "port": [{"name": "port2"}, {"name": "port3"}]},
        ],
        ("fortigate_hardware_switches", "root"): [
            {"name": "branch-lan", "physical-switch": "fixture-fabric", "port": [{"name": "port4"}]},
        ],
        ("fortigate_zones", "lab"): [{"name": "Tenant zone", "interface": [{"name": "tenant"}]}],
        ("fortigate_ipv4_routes", "lab"): [
            {"ip_mask": "0.0.0.0/0", "gateway": "192.0.2.254", "interface": "uplink", "vrf": 2},
        ],
        ("fortiswitch_port_config", "root"): [
            {"switch-id": CORE, "ports": [{"port-name": "port7", "type": "trunk", "vlan": "native",
                                          "allowed-vlans": [{"vlan-name": "tenant"}]}]},
        ],
        ("fortigate_ipsec_config", "lab"): [
            {"name": "branch-ipsec", "interface": "uplink", "type": "static", "remote-gw": "203.0.113.7",
             "psksecret": "omit-me"},
        ],
        ("fortigate_ipsec_status", "lab"): [{"name": "branch-ipsec", "proxyid": [{"status": "up"}, {"status": "up"}]}],
    }

    async def get(_self, path):
        url = urlsplit(path)
        if not url.query:
            return before[url.path]
        domain = parse_qs(url.query)["vdom"][0]
        source = next(key for key, spec in LOGICAL_READS.items() if spec[0] == url.path)
        result = scoped.get((source, domain), [])
        if result is None:
            return {"status": "error", "results": []}
        return {"vdom": domain, "results": result}

    def attrs():
        return _node_states(hass)["Router"].attributes

    with patch("custom_components.netorbit.coordinator.NetOrbitCoordinator._fortigate_get", autospec=True, side_effect=get):
        await _run(hass, entry)
        rows = attrs()["relationship_evidence"]
        active = next(r for r in rows if r["source"] == "fortigate_ipv4_routes:lab")
        assert active["context"]["default_route"] and active["context"]["configured"] is False
        assert active["remote_device"] == "192.0.2.254" and active["context"]["vrf"] == 2
        assert active["local_port"] is None and active["context"]["vdom"] == "lab"
        assert next(r for r in rows if r["relationship_type"] == "vpn_tunnel")["context"]["operational_state"] == "up"
        wan = next(r for r in rows if r["relationship_type"] == "wan_next_hop")
        assert wan["classification"] == "inferred" and wan["remote_device"] == "192.0.2.254"
        svi = next(r for r in rows if r["source"] == "fortigate_interface_config:lab" and r["local_interface"] == "tenant")
        assert svi["context"]["parent_interface"] == "uplink" and svi["context"]["subnet"] == "198.51.100.0/24"
        assert svi["context"]["if_index"] == 45
        assert svi["context"]["addresses"] == ["203.0.113.1/24", "2001:db8::1/64"]
        assert "omit-me" not in str(svi)
        membership = {row["local_interface"]: row for row in rows if row["relationship_type"] == "hardware_switch_membership"}
        assert set(membership) == {"port2", "port3", "port4"}
        assert membership["port2"]["remote_interface"] == "branch-lan"
        assert membership["port2"]["context"]["vdom"] == "lab"
        assert membership["port4"]["context"]["collection_vdom"] == "root"
        assert membership["port4"]["context"]["vdom"] is None
        vpn = next(row for row in rows if row["relationship_type"] == "vpn_tunnel")
        assert vpn["context"]["vdom"] == "lab" and vpn["context"]["operational_state"] == "up"
        assert vpn["context"]["configured"] is True and vpn["remote_device"] == "203.0.113.7"
        assert "omit-me" not in str(vpn)
        core = _node_states(hass)["FortiSwitch 124EF-0001"].attributes
        trunk = next(r for r in core["relationship_evidence"] if r["source"] == "fortiswitch_port_config:root")
        assert trunk["context"]["allowed_vlans"] == ["tenant"]
        assert trunk["context"]["collection_vdom"] == "root" and "vdom" not in trunk["context"]
        from custom_components.netorbit.actions import query_atlas

        inventory = query_atlas(entry.runtime_data, dataset="performance", limit=100)["items"]
        switches = [row for row in inventory if row["relationship"] == "performance_inventory"]
        assert len(switches) == 2 and all(row["measurement_state"] == "unavailable" for row in switches)
        assert any(row["relationship"] == "interface_counters" and row["counters"] == {} for row in inventory)
        assert "fortigate_vdoms" not in str(await async_get_config_entry_diagnostics(hass, entry))

        scoped["fortigate_ipv4_routes", "lab"] = None
        scoped["fortigate_zones", "lab"] = []
        coord = entry.runtime_data
        coord.request_sweep()
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert attrs()["topology_collections"]["fortigate_ipv4_routes:lab"]["status"] == "failed"
        assert next(r for r in attrs()["relationship_evidence"] if r["source"] == active["source"]) == {
            **active, "freshness": "stale",
        }
        assert next(r for r in attrs()["relationship_evidence"] if r["relationship_type"] == "wan_next_hop") == {
            **wan, "freshness": "stale",
        }
        assert attrs()["topology_collections"]["fortigate_zones:lab"]["status"] == "success"
        assert all(r["relationship_type"] != "zone_membership" for r in attrs()["relationship_evidence"])


def test_fortigate_rejects_mismatched_scope_and_truncated_route_tables() -> None:
    assert parse_fortigate_logical("fortigate_ipv4_routes", {"vdom": "root", "results": []}, "lab") is None
    assert parse_fortigate_logical("fortigate_static_routes", {"results": [], "limit_reached": True}, None) is None
    assert parse_fortigate_logical("fortigate_static_routes", {"results": [{"dst": "broken"}]}, None) is None
    assert parse_fortigate_logical("fortigate_hardware_switches", [{"name": "lan", "port": [{}]}], "root") is None


async def test_managed_switch_inventory_survives_unavailable_monitor(hass: HomeAssistant, fake_net):
    from custom_components.netorbit.actions import query_atlas

    _lab(fake_net)
    payloads = {INTERFACES_PATH: INTERFACES, LLDP_PATH: LLDP, ARP_PATH: ARP, DEVICES_PATH: {"results": []},
                STATUS_PATH: {"status": "error", "results": []},
                LOGICAL_READS["fortiswitch_port_config"][0]: {"vdom": "root", "results": [{"switch-id": CORE}]}}

    async def fortinet(_coord, path):
        return payloads.get(urlsplit(path).path, {"results": []})

    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    with patch("custom_components.netorbit.coordinator.NetOrbitCoordinator._fortigate_get", autospec=True, side_effect=fortinet):
        await _run(hass, entry)
    hubs = [hub for hub in entry.options["hubs"] if hub.get("forti_serial")]
    assert [hub["forti_serial"] for hub in hubs] == [CORE]
    [device] = query_atlas(entry.runtime_data, dataset="performance")["items"]
    assert device["relationship"] == "performance_inventory"
    assert device["measurement_state"] == "unavailable"


async def test_fortigate_on_another_address_does_not_reclassify_the_gateway(hass: HomeAssistant, fake_net) -> None:
    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.254", fortigate_token=TOKEN)
    with _fortigate():
        await _run(hass, entry)
    gateway = next(node.attributes for node in _node_states(hass).values() if node.attributes["node_key"] == "hub:gateway")
    assert gateway["topology_role"] == "gateway"
    assert not any(port["name"] == "wan1" for port in (gateway.get("ports") or ()))
    interfaces = [row for row in gateway["relationship_evidence"] if row["relationship_type"] == "interface_inventory"]
    assert {row["local_device"] for row in interfaces} == {"fortigate:configured"}
    assert any(row["local_interface"] == "wan1" and row["context"]["device_role"] == "firewall" for row in interfaces)


def test_fortigate_normalizes_display_port_names_without_guessing() -> None:
    from custom_components.netorbit.fortinet import fortigate_interface_name, fortigate_port_index
    from custom_components.netorbit.physical import PhysicalEndpoints

    port = {"name": "internal5", "up": True}
    assert fortigate_port_index({5: port}, "Internal 5") == 5
    assert fortigate_port_index({5: port, 8: {"name": "Internal  5"}}, "Internal 5") is None
    inventory = PhysicalEndpoints({"fgt": {"interfaces": [port], "normalize_interface": fortigate_interface_name}})
    assert inventory.interface("fgt", "Internal 5") == ("internal5", "resolved")
    inventory.entries["fgt"]["interfaces"].append({"name": "internal6", "alias": "Internal 5"})
    assert inventory.interface("fgt", "Internal 5") == ("Internal 5", "ambiguous")


def test_policy_metadata_retains_direction_and_filters_scope_without_policy_evaluation():
    result = parse_fortigate_logical("fortigate_policies", {"vdom": "lab", "results": [
        {"policyid": 7, "name": "Example policy", "srcintf": [{"name": "tenant"}],
         "dstintf": [{"name": "wan1"}, {"name": "vpn"}], "action": "accept", "status": "enable",
         "srcaddr": [{"name": "excluded"}]},
    ]}, "lab")
    assert result == [{"vdom": "lab", "policy_id": 7, "name": "Example policy", "source_interfaces": ["tenant"],
                       "destination_interfaces": ["wan1", "vpn"], "policy_action": "accept", "policy_status": "enable",
                       "policy_order": 0, "policy_limits": None, "policy_services": [], "destination_objects": None}]
    assert parse_fortigate_logical("fortigate_policies", {"vdom": "other", "results": []}, "lab") is None


def test_fortiswitch_rate_intervals_and_discontinuities():
    counter_max = (1 << 64) - 1

    def reading(counters, second, prior=None, *, up=True, marker=4):
        info = {"counters": counters, "operational_up": up, "interface_kind": "physical",
                "counter_discontinuity": marker}
        return SwitchCounterSample.update(prior, info, f"2026-12-18T12:00:{second:02}+00:00", True)

    first = reading({"rx_bytes": counter_max - 9, "tx_packets": 1 << 60, "rx_discards": 10,
                     "tx_discards": 4, "rx_errors": 20, "tx_errors": 12}, 0)
    second = reading({"rx_bytes": 15, "tx_packets": (1 << 60) + 30, "rx_discards": 410,
                      "tx_discards": 9, "rx_errors": 1, "tx_errors": 22}, 5, first)
    assert second.interval == 5
    assert second.rates == {"rx_bytes": 40, "tx_packets": 6, "rx_discards": 80,
                            "tx_discards": 1, "tx_errors": 2}
    assert second.transitions == {"rx_bytes": "rollover", "rx_errors": "reset"}
    reset = reading({"rx_bytes": 400}, 10, second, marker=5)
    assert reset.rates == {} and reset.transitions == {"rx_bytes": "discontinuity"}
    disconnected = reading({}, 15, reset, up=False, marker=5)
    assert disconnected.counters == reset.counters
    assert disconnected.counter_times == reset.counter_times
    assert reading({"rx_bytes": 900}, 20, disconnected, marker=5).rates == {}
    assert reading({"rx_bytes": 1}, 2, reading({"rx_bytes": counter_max}, 0, marker=None),
                   marker=None).transitions == {"rx_bytes": "reset"}


async def test_a_device_in_the_current_firewall_arp_table_is_online_and_keeps_its_place(hass: HomeAssistant, fake_net) -> None:
    """A laptop whose own firewall drops pings. The FortiGate still hears it answer ARP."""
    _lab(fake_net)
    fake_net.alive |= {WIFI_ROUTER_IP, PHONE_IP}
    hub = {"id": "wifi_router", "name": "Wi-Fi Router", "type": "access_point", "host": WIFI_ROUTER_IP, "parent": "gateway"}
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN, extra_subnets=["203.0.113.0/24"])
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "hubs": entry.options.get("hubs", []) + [hub]})

    def phone():
        return next(n for n in _node_states(hass).values() if (n.attributes.get("mac") or "").lower() == PHONE_MAC)

    with _fortigate():
        await _run(hass, entry)
        coord = entry.runtime_data
        coord.request_sweep()
        await coord.async_refresh()
        fake_net.alive.discard(PHONE_IP)
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert phone().state == "online"
        # The same setting that covers UniFi and Zabbix turns it off.
        coord.opts["controller_presence"] = False
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert phone().state == "recent"
        coord.opts["controller_presence"] = True
        # An old read says nothing about now.
        read_at, macs = coord._fgt_arp_present
        coord._fgt_arp_present = (read_at - timedelta(hours=1), macs)
        await coord.async_refresh()
        await hass.async_block_till_done()
        assert phone().state == "recent"

        # Off for ten days: still drawn where it was. Seen elsewhere long after that placement: not.
        key = phone().attributes["node_key"]
        away = datetime.now(UTC) - timedelta(days=10)
        coord._fgt_arp = {}  # the firewall no longer places it
        coord._seen[key].update(last_seen=away.isoformat(), auto={"hub": "wifi_router", "source": "fortigate", "at": away.isoformat()})
        coord.async_rebuild()
        assert phone().attributes["link"] == "hub:wifi_router"
        coord._seen[key]["last_seen"] = datetime.now(UTC).isoformat()
        coord.async_rebuild()
        assert phone().attributes["link"] == "hub:gateway"


async def test_the_firewalls_own_lan_interface_is_not_a_separate_device(hass: HomeAssistant, fake_net) -> None:
    """Discovery finds the FortiGate again at the address of one of its other interfaces."""
    _lab(fake_net)
    mac = INTERFACES["results"]["internal1"]["mac"]
    fake_net.alive.add("192.0.2.50")
    fake_net.arp["192.0.2.50"] = mac
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    with _fortigate():
        await _run(hass, entry)
        coord = entry.runtime_data
        coord.request_sweep()
        await coord.async_refresh()
        assert mac in coord._seen and mac not in coord.data.nodes
        assert LAB_MAC in coord.data.nodes
        coord.opts["devices"][mac] = {"name": "Kept on purpose"}
        coord.async_rebuild()
        assert mac in coord.data.nodes


@pytest.mark.parametrize(("change", "limits"), [
    ({}, []),
    ({"srcaddr": [{"name": "Cameras"}]}, ["source"]),
    ({"dstaddr-negate": "enable"}, ["destination"]),
    ({"internet-service": "enable", "dstaddr": [], "service": []}, ["destination", "service"]),
    ({"service": [{"name": "HTTPS"}, {"name": "DNS"}]}, ["service"]),
    ({"schedule": "weekdays", "groups": [{"name": "staff"}]}, ["schedule", "users"]),
    ({"service": None}, None),
])
def test_a_firewall_rule_says_what_it_is_limited_to(change, limits):
    everything = {"srcaddr": [{"name": "all"}], "dstaddr": [{"name": "all"}], "service": [{"name": "ALL"}], "schedule": "always", "groups": [], "users": []}
    [row] = parse_fortigate_logical("fortigate_policies", {"results": [
        {"policyid": 1, "srcintf": [{"name": "a"}], "dstintf": [{"name": "b"}], "action": "accept", **everything, **change}]}, None)
    assert row["policy_limits"] == limits
    assert "Cameras" not in str(row) and "staff" not in str(row)


def test_tunnel_status_counts_the_selectors_that_are_up():
    rows = parse_fortigate_logical("fortigate_ipsec_status", {"results": [
        {"name": "branch", "rgwy": "203.0.113.7", "proxyid": [{"p2name": "a", "status": "up"}, {"p2name": "b", "status": "down"}]},
        {"name": "idle", "proxyid": []}]}, None)
    assert [(row["name"], row["selectors_up"], row["selectors"]) for row in rows] == [("branch", 1, 2), ("idle", 0, 0)]
    assert "203.0.113.7" not in str(rows)
    assert parse_fortigate_logical("fortigate_ipsec_status", {"results": [{"name": "broken"}]}, None) is None


async def test_a_ping_reply_from_the_new_owner_of_an_address_does_not_keep_the_old_device_online(hass: HomeAssistant, fake_net) -> None:
    from datetime import UTC, datetime, timedelta

    _lab(fake_net)
    entry = _entry("auto", fortigate_host="192.0.2.1", fortigate_token=TOKEN)
    with _fortigate():
        await _run(hass, entry)
        coord = entry.runtime_data
        old, ip = "00:00:5e:00:53:f1", "192.0.2.77"
        coord._seen[old] = {"mac": old, "ip": ip, "discovered": True, "first_seen": "2026-01-01T00:00:00+00:00"}
        now = datetime.now(UTC)
        coord._fgt_arp, coord._fgt_arp_present = {ip: ("00:00:5e:00:53:f2", "lan")}, (now, set())
        assert coord._answered_by_another(old, ip)
        assert not coord._answered_by_another("hub:gateway", ip) and not coord._answered_by_another(old, "192.0.2.78")
        coord._fgt_arp[ip] = (old.upper(), "lan")
        assert not coord._answered_by_another(old, ip)
        coord._fgt_arp[ip] = ("00:00:5e:00:53:f2", "lan")
        coord._fgt_arp_present = (now - timedelta(hours=3), set())
        assert not coord._answered_by_another(old, ip), "an old ARP table proves nothing"


@pytest.mark.parametrize(("kind", "live", "state"), [
    ("dynamic", [("hub", None, 0, 0), ("hub_0", None, 2, 2)], "up"),  # The template is listed beside the connected peer.
    ("dynamic", [("hub", None, 0, 0), ("peer", "hub", 1, 2)], "partly up"),
    ("dynamic", [("hub", None, 0, 2)], "not connected"),
    ("dynamic", [("hub_1", None, 1, 1)], "not connected"),  # Another tunnel is configured under that name.
    ("dynamic", [], "not connected"),
    ("static", [("hub", None, 2, 2)], "up"),
    ("static", [("hub", None, 0, 2)], "down"),
    ("static", [("hub_0", None, 1, 1)], "unknown"),
])
def test_a_dial_up_tunnel_is_up_through_its_connected_peers(kind, live, state):
    rows = [{"name": name, "parent": parent, "selectors_up": up, "selectors": total} for name, parent, up, total in live]
    assert tunnel_state({"name": "hub", "gateway_type": kind}, rows, {"hub", "hub_1"}) == state


def test_port_forwards_are_joined_to_the_rules_that_use_them():
    forwards = parse_fortigate_logical("fortigate_virtual_ips", {"vdom": "lab", "results": [
        {"name": "web", "extip": "203.0.113.2", "extintf": "wan1", "mappedip": [{"range": "192.0.2.9"}],
         "portforward": "enable", "protocol": "tcp", "extport": "443", "mappedport": "8443", "comment": "omit-me"},
        {"name": "all", "extintf": "any", "mappedip": [{"range": "192.0.2.10"}], "portforward": "disable", "extport": "0-65535"},
        {"name": "off", "status": "disable", "extintf": "wan1", "mappedip": [{"range": "192.0.2.11"}]},
    ]}, "lab")
    groups = parse_fortigate_logical("fortigate_virtual_ip_groups", {"vdom": "lab", "results": [
        {"name": "public", "member": [{"name": "all"}, {"name": "off"}]}]}, "lab")
    assert "omit-me" not in str(forwards)
    web = {"interface": "wan1", "addresses": ["192.0.2.9"], "protocol": "tcp", "external_port": "443", "port": "8443"}
    whole = {"interface": "any", "addresses": ["192.0.2.10"], "protocol": None, "external_port": None, "port": None}
    assert policy_forwards(["web"], forwards, groups) == [web]
    assert policy_forwards(["public"], forwards, groups) == [whole]
    assert policy_forwards(["web", "public"], forwards, groups) == [web, whole]
    assert policy_forwards(["all-addresses"], forwards, groups) == []
    assert policy_forwards(["web"], None, groups) is None and policy_forwards(None, forwards, groups) is None


def test_only_ways_to_manage_the_firewall_count_as_admin_access():
    rows = parse_fortigate_logical("fortigate_interface_config", {"vdom": "lab", "results": [
        {"name": "wan1", "allowaccess": "ping https ssh fabric"}, {"name": "wan2"}]}, "lab")
    assert [row["admin_access"] for row in rows] == [["https", "ssh"], []]
