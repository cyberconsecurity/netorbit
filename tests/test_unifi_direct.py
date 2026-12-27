"""Wireless clients placed from the UniFi Network integration's own client list.

Home Assistant creates UniFi client trackers disabled unless the client is already a known device, so the
tracker entities usually cover only a few clients. NetOrbit also reads the integration's client list directly.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.netorbit.sources import client_access_points, unifi_network

from .test_auto_and_tools import AP_MAC, TV_MAC, _network
from .test_integration import _entry, _node_states, _setup

AP2_MAC = "00:00:5f:00:53:70"  # example-ok: synthetic Ubiquiti-prefixed test value (second AP, as ARP gives it)
AP2_RADIO = "00:00:5e:00:53:7f"  # the same AP as the controller reports it (not close to its ARP MAC)
PHONE_MAC = "00:00:5e:00:53:71"
WIRED_MAC = "00:00:5e:00:53:72"
OLD_MAC = "00:00:5e:00:53:73"


class _Handler(dict):
    """Stands in for an aiounifi API handler: iterate keys, look items up by key."""


def _unifi(hass: HomeAssistant, clients: list[dict], devices: list[dict]) -> MockConfigEntry:
    entry = MockConfigEntry(domain="unifi", title="UniFi")
    entry.add_to_hass(hass)
    entry.runtime_data = SimpleNamespace(api=SimpleNamespace(
        clients=_Handler({c["mac"]: SimpleNamespace(raw=c) for c in clients}),
        devices=_Handler({d["mac"]: SimpleNamespace(raw=d) for d in devices}),
    ))
    return entry


async def test_reads_the_unifi_client_list(hass: HomeAssistant) -> None:
    now = time.time()
    _unifi(hass, [
        {"mac": PHONE_MAC, "ap_mac": AP2_RADIO, "is_wired": False, "last_seen": now - 30},
        {"mac": WIRED_MAC, "ap_mac": AP2_RADIO, "is_wired": True, "last_seen": now - 30},
        {"mac": OLD_MAC, "ap_mac": AP2_RADIO, "is_wired": False, "last_seen": now - 3600},
    ], [{"mac": AP2_RADIO, "ip": "192.0.2.7"}])
    aps, ips = unifi_network(hass, now)
    assert aps == {PHONE_MAC: AP2_RADIO}  # wired and long-gone clients are left out
    assert ips == {AP2_RADIO: "192.0.2.7"}
    assert client_access_points(hass) == {PHONE_MAC: AP2_RADIO}


async def test_tracker_entities_win_over_the_client_list(hass: HomeAssistant) -> None:
    _unifi(hass, [{"mac": PHONE_MAC, "ap_mac": AP2_RADIO, "is_wired": False}], [])
    hass.states.async_set("device_tracker.phone", "home", {"mac": PHONE_MAC, "ap_mac": AP_MAC})
    assert client_access_points(hass) == {PHONE_MAC: AP_MAC}


async def test_nothing_breaks_without_unifi_or_with_an_unloaded_entry(hass: HomeAssistant) -> None:
    assert unifi_network(hass) == ({}, {})
    MockConfigEntry(domain="unifi").add_to_hass(hass)  # set up but not loaded: no runtime_data
    assert unifi_network(hass) == ({}, {})


async def test_wireless_evidence_records_metrics_ap_change_and_source_failure(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    now = time.time()
    raw = {
        "mac": TV_MAC, "ap_mac": AP_MAC, "is_wired": False, "last_seen": now - 30, "essid": "Test WLAN",
        "bssid": AP2_RADIO, "vlan": 17, "signal": -65, "tx_rate": 300_000, "rx_rate": 260_000,
    }
    unifi = _unifi(hass, [raw], [])
    entry = _entry("auto")
    await _setup(hass, entry)

    def association():
        return next(r for r in _node_states(hass)["living-room-tv"].attributes["relationship_evidence"]
                    if r["relationship_type"] == "wireless_association")

    async def refresh():
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()

    first = association()
    assert first["classification"] == "confirmed" and first["remote_device"] == "hub:u6_lite_hall"
    assert first["remote_interface"] == AP2_RADIO
    assert first["context"]["layer"] == "wireless" and first["context"]["vlan_id"] == 17
    assert first["context"]["signal_dbm"] == -65 and first["context"]["tx_rate_kbps"] == 300_000
    assert first["context"]["ssid"] == "Test WLAN"

    raw.update(ap_mac=AP2_MAC, last_seen=now - 5)
    await refresh()
    moved = association()
    assert moved["remote_device"] == AP2_MAC
    assert moved["context"]["previous_ap_mac"] == AP_MAC and moved["context"]["ap_change_observed_at"] == now - 5
    unifi.runtime_data.api.clients = None
    await refresh()
    assert association() == {**moved, "freshness": "stale"}
    assert _node_states(hass)["Router"].attributes["topology_collections"][moved["source"]]["status"] == "failed"

    unifi.runtime_data.api.clients = _Handler()
    await refresh()
    assert _node_states(hass)["living-room-tv"].attributes["relationship_evidence"] is None
    assert _node_states(hass)["Router"].attributes["topology_collections"][moved["source"]]["status"] == "success"


async def test_two_aps_on_one_port_are_told_apart_by_unifi(hass: HomeAssistant, fake_net) -> None:
    """Two APs behind one switch port: the MAC table can't say which a client uses, the controller can. The
    controller's MAC for the second AP doesn't match the one NetOrbit learned, so it is matched by IP."""
    _network(fake_net)
    fake_net.alive.add("192.0.2.7")
    fake_net.arp["192.0.2.7"] = AP2_MAC
    fake_net.dns["192.0.2.7"] = "u6-lite-office.lan"
    fake_net.tables["192.0.2.2"][AP2_MAC] = 6  # same port as the first AP and the TV
    _unifi(hass, [{"mac": TV_MAC, "ap_mac": AP2_RADIO, "is_wired": False}], [{"mac": AP2_RADIO, "ip": "192.0.2.7"}])
    entry = _entry("auto")
    await _setup(hass, entry)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    tv = _node_states(hass)["living-room-tv"].attributes
    assert tv["link"] == "hub:u6_lite_office"
    assert tv["placement"] == "controller"


async def test_two_aps_on_one_port_without_unifi_stay_on_the_switch(hass: HomeAssistant, fake_net) -> None:
    """The same network with no controller: the device stays on the switch, as before."""
    _network(fake_net)
    fake_net.alive.add("192.0.2.7")
    fake_net.arp["192.0.2.7"] = AP2_MAC
    fake_net.dns["192.0.2.7"] = "u6-lite-office.lan"
    fake_net.tables["192.0.2.2"][AP2_MAC] = 6
    entry = _entry("auto")
    await _setup(hass, entry)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _node_states(hass)["living-room-tv"].attributes["link"] == "hub:core_switch"


async def test_unifi_presence_marks_ping_shy_devices_online(hass: HomeAssistant, fake_net) -> None:
    """An Echo that ignores pings is online when the controller heard from it lately, and not when it didn't."""
    _network(fake_net)
    entry = _entry("auto")
    await _setup(hass, entry)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    fake_net.alive.discard("192.0.2.10")  # the TV stops answering pings
    fake_net.alive.discard("192.0.2.6")  # and so does the access point
    now = time.time()
    _unifi(hass, [{"mac": TV_MAC, "ap_mac": AP_MAC, "is_wired": False, "last_seen": now - 20}],
           [{"mac": AP_MAC, "ip": "192.0.2.6", "state": 1}])
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    nodes = _node_states(hass)
    assert nodes["living-room-tv"].state == "online"
    assert nodes["u6-lite-hall"].state == "online"


async def test_unifi_presence_needs_a_recent_last_seen_and_can_be_turned_off(hass: HomeAssistant, fake_net) -> None:
    _network(fake_net)
    entry = _entry("auto", controller_presence=False)
    await _setup(hass, entry)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    fake_net.alive.discard("192.0.2.10")
    _unifi(hass, [{"mac": TV_MAC, "ap_mac": AP_MAC, "is_wired": False, "last_seen": time.time() - 20}], [])
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _node_states(hass)["living-room-tv"].state != "online"  # turned off: pings only
    # On, but the controller has no recent last-seen time for the NAS: no claim either way, so pings decide.
    hass.config_entries.async_update_entry(entry, options={**entry.options, "controller_presence": True})
    await hass.async_block_till_done()
    fake_net.alive.discard("192.0.2.12")
    _unifi(hass, [{"mac": "00:00:5e:00:53:12", "is_wired": True}], [])
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _node_states(hass)["nas"].state != "online"


def test_unifi_home_assistant_port_cache_reuses_reported_identity_and_freshness():
    from types import SimpleNamespace
    from unittest.mock import patch

    from custom_components.netorbit.sources import unifi_ports

    raw = {"mac": "00:00:5e:00:53:44", "last_seen": 500, "port_table": [
        {"port_idx": 2, "ifname": "eth2", "name": "Reported uplink", "speed": 2500, "up": True,
         "poe_enable": True, "poe_power": "6.5", "ifindex": 17},
    ]}
    device = SimpleNamespace(area_id="laboratory", connections={("mac", raw["mac"])})
    entry = SimpleNamespace(entry_id="unifi-fixture", runtime_data=SimpleNamespace(
        api=SimpleNamespace(devices={"switch": SimpleNamespace(raw=raw)})))
    hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda domain: [entry]))
    with patch("custom_components.netorbit.sources.dr.async_get", return_value=SimpleNamespace(devices=[device])):
        records, reasons = unifi_ports(hass, 600)["unifi-fixture"]
        assert not reasons
        assert records[1]["if_index"] == 17 and records[1]["port"] == 2
        assert records[1]["area_id"] == "laboratory" and records[1]["poe_watts"] == 6.5
        records, reasons = unifi_ports(hass, 900)["unifi-fixture"]
        assert records[1]["freshness"] == "stale" and "controller_observations_stale" in reasons


async def test_clients_only_the_controller_can_see_join_the_map(hass: HomeAssistant, fake_net) -> None:
    """A camera and a plug at another site: no scan reaches them, but the controller knows them."""
    from .test_integration import GATEWAY, MAC_B, _entry as map_entry, _setup

    now = time.time()
    switch, stranger = "00:00:5e:00:53:a1", "00:00:5e:00:53:a2"
    camera, guest, elsewhere, gone = (f"00:00:5e:00:53:b{n}" for n in range(1, 5))
    silent, guest_nic = "00:00:5e:00:53:b5", "00:00:5e:00:53:b6"
    fake_net.alive = {GATEWAY, "192.0.2.11"}
    fake_net.arp = {GATEWAY: "00:00:5e:00:53:01", "192.0.2.11": MAC_B}
    entry = map_entry("auto")
    await _setup(hass, entry)
    coordinator = entry.runtime_data
    coordinator.opts["hubs"].append({"id": "branch", "name": "Branch switch", "type": "switch", "parent": "gateway", "mac": switch})
    wired = {"is_wired": True, "sw_port": 3, "last_seen": now}
    # Proxmox reports this address as an interface of a guest.
    coordinator.data.nodes["hub:gateway"].relationship_evidence = [{"relationship_type": "virtual_interface", "context": {"mac": guest_nic.upper()}}]
    _unifi(hass, [
        {**wired, "mac": silent, "sw_mac": switch, "name": "Capture port"},
        {**wired, "mac": guest_nic, "sw_mac": switch, "ip": "198.51.100.203", "name": "Guest"},
        {**wired, "mac": camera, "sw_mac": switch, "ip": "198.51.100.200", "name": "Branch camera"},
        {**wired, "mac": elsewhere, "sw_mac": stranger, "ip": "198.51.100.201", "name": "Not on this map"},
        {**wired, "mac": gone, "sw_mac": switch, "ip": "198.51.100.202", "name": "Left", "last_seen": now - 3600},
        {"mac": guest, "is_wired": False, "ap_mac": switch, "ip": "192.0.2.11", "last_seen": now},
    ], [])
    coordinator.request_sweep()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    nodes = coordinator.data.nodes
    assert (nodes[camera].name, nodes[camera].ip, nodes[camera].link, nodes[camera].status) == (
        "Branch camera", "198.51.100.200", "branch", "online")
    assert not {elsewhere, gone, silent, guest_nic} & set(nodes)
    # An address both sites use stays with the device the scan found there.
    assert nodes[MAC_B].ip == "192.0.2.11" and nodes[MAC_B].status == "online" and guest not in nodes
