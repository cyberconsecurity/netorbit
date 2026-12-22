"""Exercise stored RC15 address hints and the source fields that can corroborate them."""

from datetime import timedelta
import time

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.netorbit import actions
from custom_components.netorbit.addresses import select_address
from custom_components.netorbit.topology import ObservationSnapshot
from custom_components.netorbit.utmstack import UtmstackConnection

from .conftest import GATEWAY, MAC_B, MAC_C
from .test_integration import _entry, _setup
from .test_unifi_direct import _unifi

CACHED, VERIFIED, ETHERNET, LEASE = ("192.0.2.70", "192.0.2.71", "192.0.2.72", "192.0.2.73")


def config(when):
    return {
        MAC_B: {"name": "Lab WLAN", "host": VERIFIED, "fields": {"Verified address": f"{VERIFIED} @ {when.isoformat()}"}},
        MAC_C: {"name": "Lab Ethernet", "host": ETHERNET, "fields": {"Zabbix host ID": "88"}},
    }


async def test_verified_interface_beats_cached_routed_address(hass, fake_net):
    now = dt_util.utcnow()
    # A routed ICMP reply can update presence, even when ARP has no evidence for the replying MAC.
    fake_net.alive = {GATEWAY, CACHED, ETHERNET}
    fake_net.arp = {ETHERNET: MAC_C}
    entry = _entry("manual", devices=config(now - timedelta(hours=2)))
    await _setup(hass, entry)
    coord = entry.runtime_data
    coord._seen[MAC_B] = {
        "mac": MAC_B, "discovered": True, "ip": CACHED, "hostname": "other-host",
        "first_seen": (now - timedelta(days=1)).isoformat(), "last_seen": now.isoformat(),
    }
    await coord.async_refresh()
    wlan = coord.data.nodes[MAC_B]
    eth = coord.data.nodes[MAC_C]
    assert (wlan.key, wlan.ip, wlan.hostname) == (MAC_B, VERIFIED, None)
    assert (eth.key, eth.ip, eth.fields["Zabbix host ID"]) == (MAC_C, ETHERNET, "88")
    assert coord._seen[MAC_B]["ip"] == CACHED
    assert coord.find_key(ip=CACHED) is None
    assert coord.find_key(ip=VERIFIED) == MAC_B
    assert actions.candidate_paths(coord, source=VERIFIED, destination=ETHERNET)["source"] == MAC_B
    assert actions.candidate_paths(coord, source=CACHED, destination=ETHERNET).get("source") != MAC_B
    assert wlan.relationship_evidence[0]["source"] == "administrator"


async def test_corroborated_dhcp_supersedes_verified_address_without_entity_churn(hass, fake_net, freezer):
    now = dt_util.utcnow()
    old_controller_sample = {"mac": MAC_B.replace(":", "-").upper(), "ip": CACHED, "last_seen": time.time() - 3600}
    _unifi(hass, [old_controller_sample], [])
    fake_net.alive = {GATEWAY, VERIFIED, ETHERNET}
    fake_net.arp = {VERIFIED: MAC_B, ETHERNET: MAC_C}
    entry = _entry("manual", devices=config(now))
    await _setup(hass, entry)
    coord = entry.runtime_data
    registry = er.async_get(hass)
    def entity_ids():
        return {e.unique_id: e.entity_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)}
    ids = entity_ids()
    assert coord.data.nodes[MAC_B].ip == VERIFIED

    # A recent controller row conflicts with the ARP + successful reply on the previous address.
    freezer.tick(timedelta(seconds=35))
    old_controller_sample.update(ip=LEASE, last_seen=time.time())
    await coord.async_refresh()
    assert coord.data.nodes[MAC_B].ip is None
    evidence = coord.data.nodes[MAC_B].relationship_evidence
    assert {r["context"]["ip"] for r in evidence if r["classification"] == "conflicting"} == {VERIFIED, LEASE}
    assert actions.candidate_paths(coord, source=LEASE, destination=ETHERNET).get("source") != MAC_B

    # The lease is now corroborated by a fresh controller observation and by local ARP and reply.
    freezer.tick(timedelta(minutes=6))
    old_controller_sample["last_seen"] = time.time()
    fake_net.arp = {LEASE: MAC_B, ETHERNET: MAC_C}
    fake_net.alive = {GATEWAY, LEASE, ETHERNET}
    await coord.async_refresh()
    assert coord.data.nodes[MAC_B].ip == LEASE
    assert actions.candidate_paths(coord, source=LEASE, destination=ETHERNET)["source"] == MAC_B
    assert entry.options["devices"][MAC_B]["host"] == VERIFIED
    assert entity_ids() == ids
    assert coord.data.nodes[MAC_C].ip == ETHERNET

    freezer.tick(timedelta(hours=1))
    fake_net.alive = {GATEWAY, ETHERNET}
    fake_net.arp = {ETHERNET: MAC_C, CACHED: MAC_B}
    await coord.async_refresh()
    assert coord.data.nodes[MAC_B].ip == LEASE


async def test_security_uses_resolved_address_and_observation_time(hass, fake_net, monkeypatch):
    now = dt_util.utcnow()
    last_hour = now - timedelta(hours=1)
    entry = _entry("manual", devices=config(last_hour))
    await _setup(hass, entry)
    coord = entry.runtime_data
    coord._seen[MAC_B] = {"mac": MAC_B, "ip": CACHED, "first_seen": now.isoformat(), "last_seen": now.isoformat()}
    monkeypatch.setattr(coord, "_utmstack_connection", lambda: UtmstackConnection("https://192.0.2.200", "test-only"))
    coord._utmstack = ObservationSnapshot(data=[{
        "id": name, "name": name, "severity": "medium", "category": "network", "status": "new", "tags": [],
        "adversary": {"ip": ip, "host": None, "mac": None, "port": None},
        "target": {"ip": ETHERNET, "host": None, "mac": None, "port": 443}, "protocol": "tcp",
        "reason": None, "technique": None, "data_type": None, "data_source": None,
        "started_at": when.isoformat(), "updated_at": None, "repeats": 0,
    } for name, ip, when in (
        ("stale-ip", CACHED, now), ("verified-ip", VERIFIED, now),
        ("before-verification", VERIFIED, last_hour - timedelta(minutes=1)),
    )])
    coord.async_rebuild()
    rows = {row["context"]["record_id"]: row["context"] for row in coord.data.nodes["hub:gateway"].relationship_evidence
            if row["relationship_type"] == "security_detection"}
    assert rows["stale-ip"]["source_node"] is None
    assert rows["verified-ip"]["source_node"] == MAC_B
    assert rows["before-verification"]["source_node"] is None
    assert all(row["destination_node"] == MAC_C for row in rows.values())


async def test_recent_address_reuse_keeps_both_device_identities(hass, fake_net, freezer):
    now = dt_util.utcnow()
    fake_net.alive = {GATEWAY, VERIFIED}
    fake_net.arp = {VERIFIED: MAC_C}
    entry = _entry("manual", devices=config(now - timedelta(seconds=30)))
    await _setup(hass, entry)
    coord = entry.runtime_data
    assert coord.data.nodes[MAC_B].ip is None
    assert coord.data.nodes[MAC_C].ip is None
    assert coord.find_key(ip=VERIFIED) is None
    assert actions.candidate_paths(coord, source=VERIFIED, destination="hub:gateway").get("source") not in (MAC_B, MAC_C)
    freezer.tick(timedelta(minutes=6))
    await coord.async_refresh()
    assert coord.data.nodes[MAC_B].ip is None
    assert coord.data.nodes[MAC_C].ip == VERIFIED
    assert coord.data.nodes[MAC_C].fields["Zabbix host ID"] == "88"
    assert coord.find_key(ip=VERIFIED) == MAC_C


def test_legacy_configured_fallback_and_unusable_verification():
    now = dt_util.utcnow()
    assert select_address({}, VERIFIED, "", now).ip == VERIFIED
    for stamp in ("invalid", "2026-01-01T12:00", (now + timedelta(hours=1)).isoformat()):
        assert select_address({"ip": CACHED}, VERIFIED, f"{VERIFIED} @ {stamp}", now).ip == CACHED
    assert select_address({"ip": CACHED}, VERIFIED, f"{LEASE} @ {now.isoformat()}", now).ip == CACHED
