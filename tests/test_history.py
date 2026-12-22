"""Atlas local retention, restart reconciliation and change tracking."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
import json

from homeassistant.core import HomeAssistant

from custom_components.netorbit import history as history_store
from custom_components.netorbit.history import AtlasHistory, MAX_CHANGES, MAX_STORAGE_BYTES
from custom_components.netorbit.snmp import InterfaceInfo, InterfaceInventory, LldpNeighbor
from custom_components.netorbit.topology import CollectionStatus, ObservationSnapshot
from custom_components.netorbit.zabbix import ZabbixConnection, ZabbixSnapshot, _event, _host, _problem, zabbix_evidence

from .test_auto_and_tools import AP_MAC, _network
from .test_integration import _entry, _node_states, _setup

NOW = datetime(2026, 1, 2, tzinfo=UTC)
HUB = "hub:switch"


def _state(status="success", rows=None, time=NOW):
    collection = {"status": status, "last_attempt_at": time.isoformat(),
                  "last_success_at": time.isoformat() if status == "success" else None}
    return {HUB: {
        "identity": {"kind": "hub", "ip": "192.0.2.2"},
        "interfaces": None, "collections": {"snmp_lldp": collection} if status else None, "evidence": rows,
    }}


def _row(peer, time=NOW):
    return {"source": "snmp_lldp", "local_device": HUB, "remote_device": peer, "local_interface": "eth0",
            "relationship_type": "protocol_adjacency", "classification": "confirmed", "freshness": "current",
            "observed_at": time.isoformat(), "context": {"token": "not-a-real-secret"}}


def _monitoring_page(start, now, *, host="44"):
    def raw(ident):
        return {"eventid": str(ident), "objectid": "62", "clock": str(int(now.timestamp()) - 300),
                "name": "Synthetic interface alarm", "severity": "2", "acknowledged": "0", "suppressed": "0",
                "hosts": [{"hostid": host}], "value": str(ident % 2), "tags": [{"tag": "scope", "value": "performance"}]}

    stamp = now.isoformat()
    current = CollectionStatus("success", stamp, stamp)
    partial = CollectionStatus("partial", stamp, stamp, ("event_sweep_in_progress",))
    snapshot = ZabbixSnapshot(
        hosts=ObservationSnapshot([_host({"hostid": host, "host": "fixture", "status": "0", "interfaces": []})], current),
        problems=ObservationSnapshot([_problem(raw(i)) for i in range(start, start + 220)], current),
        triggers=ObservationSnapshot({"62": [host]}, current),
        events=ObservationSnapshot([_event(raw(i)) for i in range(start + 220, start + 348)], partial),
    )
    rows, statuses = zabbix_evidence(
        ZabbixConnection("https://192.0.2.200", "test-only"), snapshot, {HUB: {"zabbix_host_id": host}}, now,
    )
    return [asdict(row) for row in rows[HUB]], statuses


def test_monitoring_pages_keep_reported_records_without_rotating_topology_history():
    hist = AtlasHistory()
    scope = {"snmp": "enabled", "zabbix": "fixture"}
    later = NOW + timedelta(minutes=1)

    def state(peer, start, stamp, host="44"):
        rows, statuses = _monitoring_page(start, stamp, host=host)
        result = _state(rows=[_row(peer, stamp), *rows], time=stamp)
        result[HUB]["collections"].update(statuses)
        return result

    hist.reconcile(state("first", 1000, NOW), scope, NOW, 30, HUB)
    hist.reconcile(state("second", 1000, later), scope, later, 30, HUB)
    prior = hist.changes.copy()
    assert len(prior) == 2
    hist = AtlasHistory.load(hist.payload())
    # The previous and replacement pages contribute more rows than the entire journal.
    assert 2 * (220 + 128) > MAX_CHANGES
    latest = later + timedelta(minutes=1)
    projected = hist.reconcile(state("second", 2000, latest), scope, latest, 30, HUB)
    evidence = projected[HUB]["evidence"]
    assert sum(r["relationship_type"] == "monitoring_event" and r["freshness"] == "current" for r in evidence) == 128
    assert sum(r["relationship_type"] == "monitoring_event" and r["freshness"] == "stale" for r in evidence) == 128
    assert sum(r["relationship_type"] == "monitoring_problem" for r in evidence) == 220
    assert hist.changes == prior
    hist.reconcile(state("second", 3000, latest, host="45"), scope, latest, 30, HUB)
    assert hist.changes[:len(prior)] == prior
    assert {change["action"] for change in hist.changes[len(prior):]} == {"added", "removed"}
    assert all((change["before"] or change["after"])["relationship_type"] == "monitoring_host"
               for change in hist.changes[len(prior):])


def test_monitoring_pages_cannot_shift_the_topology_snapshot_limit(monkeypatch):
    monkeypatch.setattr(history_store, "MAX_EVIDENCE", 5)
    hist = AtlasHistory()
    scope = {"snmp": "enabled", "zabbix": "fixture"}
    for i, start in enumerate((1000, 2000)):
        stamp = NOW + timedelta(minutes=i)
        rows, statuses = _monitoring_page(start, stamp)
        state = _state(rows=[_row("peer", stamp)], time=stamp)
        state["hub:gateway"] = {"identity": {"kind": "hub"}, "collections": statuses, "evidence": rows}
        result = hist.reconcile(state, scope, stamp, 30, HUB)
        assert len(result["hub:gateway"]["evidence"]) == len(rows)
        assert len(hist.nodes["hub:gateway"]["evidence"]) == 4
        assert hist.nodes[HUB]["evidence"][0]["remote_device"] == "peer"
        hist = AtlasHistory.load(hist.payload())
    assert hist.changes == []


SITE_SCOPES = {"snmp": "enabled", "fortinet": "fixture", "zabbix": "fixture"}
GATEWAY, SWITCH, PHONE = "hub:gateway", "hub:switch", "00:00:5e:00:53:20"
UNIFI = "unifi_ports:fixture"
ENDPOINTS = [f"00:00:5e:00:53:{30 + i}" for i in range(6)]
FDB = {mac: 3 + i for i, mac in enumerate(ENDPOINTS[:4])}


def _status(state, stamp, last=None):
    return {"status": state, "last_attempt_at": stamp, "last_success_at": stamp if state == "success" else last}


def _ev(source, kind, local, iface, stamp, remote=None, remote_iface=None, **context):
    return {"source": source, "relationship_type": kind, "local_device": local, "local_interface": iface,
            "remote_device": remote, "remote_interface": remote_iface, "classification": "inferred",
            "freshness": "current", "observed_at": stamp, "context": context}


def _site(when, *, metrics=40, events=0, arp=ENDPOINTS, fdb=None, lldp="hub:ap", fortinet="success", snmp="success",
          unifi="success", unifi_ports=range(1, 9), phone_link="switch", last=None):
    """A synthetic multi-source site shaped like a FortiGate, Zabbix and UniFi deployment.

    ``None`` for a collector means it has not been polled yet, as after a restart. While SNMP
    is unavailable, the switch's interfaces and port names come from the UniFi controller.
    """
    stamp = when.isoformat()
    fdb = FDB if fdb is None else fdb
    named = snmp is not None and snmp != "failed"
    port = (lambda n: f"0/{n}") if named else (lambda n: f"Port {n}")
    gateway_rows = [
        *(_ev("zabbix_items", "monitoring_metric", GATEWAY, None, stamp, item_id=str(i)) for i in range(metrics)),
        *(_ev("zabbix_events", "monitoring_event", GATEWAY, None, stamp, event_id=str(i)) for i in range(events, events + 6)),
    ]
    collections = {"zabbix_items": _status("partial", stamp), "zabbix_events": _status("partial", stamp)}
    if fortinet:
        collections["fortigate_arp"] = _status(fortinet, stamp, last)
        if fortinet != "failed":
            gateway_rows[:0] = [_ev("fortigate_arp", "ip_reachability", GATEWAY, "lan", stamp, mac, ip=f"192.0.2.{mac[-2:]}")
                                for mac in dict.fromkeys(arp)]
    if unifi:
        collections[UNIFI] = _status(unifi, stamp, last)
    switch_rows = [_ev(UNIFI, "unifi_port", SWITCH, port(n), stamp) for n in unifi_ports] if unifi else []
    switch_collections = {}
    if snmp:
        switch_collections = {source: _status(snmp, stamp, last) for source in ("snmp_interfaces", "snmp_lldp", "snmp_fdb")}
    if named and snmp:
        switch_rows += [_ev("snmp_fdb", "mac_reachability", SWITCH, f"0/{n}", stamp, mac, vlan_id=1, fdb_id=1)
                        for mac, n in fdb.items()]
        switch_rows.append({**_ev("snmp_lldp", "protocol_adjacency", SWITCH, "0/8", stamp, lldp, "eth0"),
                            "classification": "confirmed"})
    interfaces = (None if snmp == "failed" else
                  [{"id": f"if-name:0/{n}", "name": f"0/{n}", "alias": f"Port {n}", "if_index": n, "oper_status": 1,
                    "source": "snmp_interfaces"} for n in range(1, 9)] if named else
                  [{"id": f"unifi-port:{n}", "name": f"Port {n}", "oper_status": 1, "source": UNIFI} for n in range(1, 9)])
    return {
        PHONE: {"identity": {"kind": "device", "ip": "192.0.2.20", "link": phone_link, "status": "online"},
                "interfaces": None, "collections": None,
                "evidence": [_ev(UNIFI, "protocol_adjacency", PHONE, "eth0", stamp, SWITCH, port(4))] if unifi else None},
        GATEWAY: {"identity": {"kind": "hub", "ip": "192.0.2.1"}, "interfaces": None,
                  "collections": collections, "evidence": gateway_rows},
        "hub:ap": {"identity": {"kind": "hub", "ip": "192.0.2.3"}, "interfaces": None, "collections": None, "evidence": None},
        SWITCH: {"identity": {"kind": "hub", "ip": "192.0.2.2"}, "interfaces": interfaces,
                 "collections": switch_collections or None, "evidence": switch_rows or None},
    }


def _populated(hist, when, count=MAX_CHANGES):
    hist.changes = [{"category": "link", "owner": "hub:earlier", "observed_at": (when + timedelta(minutes=i)).isoformat(),
                     "action": "added", "before": None, "after": {"remote_device": f"peer-{i}"}} for i in range(count)]
    return list(hist.changes)


def test_observation_turnover_restart_and_partial_collection_keep_a_full_journal(monkeypatch):
    # Small enough that the monitoring rows ahead of the switch decide how much of it is stored.
    monkeypatch.setattr(history_store, "MAX_EVIDENCE", 70)
    hist = AtlasHistory()
    def network(when, *, cold=False, **kwargs):
        nodes = _site(when, **kwargs)
        # Use the same fields as the coordinator. Cold renderings may lack a registry
        # label, and successful polls can return different capitalization or presence.
        for i in range(107):
            key = f"endpoint-{i}"
            name = f"Fallback {i}" if cold else f"Fixture {i}" if when == NOW else f"fIXTURE {i}"
            nodes[key] = {"identity": {"kind": "device", "name": name, "mac": f"00:00:5e:00:53:{i:02x}",
                                       "ip": f"192.0.2.{i + 100}", "status": "online" if when == NOW else "recent"},
                          "interfaces": None, "collections": None, "evidence": None}
        return nodes

    hist.reconcile(network(NOW), SITE_SCOPES, NOW, 30, GATEWAY)
    prior = _populated(hist, NOW - timedelta(days=29))
    stored_switch = set()
    tick = NOW

    def poll(**kwargs):
        nonlocal tick, hist
        tick += timedelta(minutes=1)
        hist.reconcile(network(tick, **kwargs), SITE_SCOPES, tick, 30, GATEWAY)
        stored_switch.add(len(hist.nodes[SWITCH]["evidence"]))
        assert hist.changes == prior, kwargs

    for i in range(6):
        # Monitoring volume and event pages rotate, and learned tables age entries in and out.
        poll(metrics=40 + 9 * (i % 3), events=100 * i, arp=ENDPOINTS[i % 2::2],
             fdb={mac: n for mac, n in FDB.items() if mac != ENDPOINTS[i % 4]})
    # The stored snapshot omitted different switch rows as the volume changed.
    assert len(stored_switch) > 1
    # Partial and failed collection does not report absence.
    poll(unifi="partial", unifi_ports=range(1, 4))
    poll(snmp="failed", fortinet="failed", last=NOW.isoformat())
    # A restart loses the largest node to the storage bound, then polls collectors one at a time.
    saved = hist.payload()
    saved["nodes"].pop(GATEWAY)
    hist = AtlasHistory.load(json.loads(json.dumps(saved)))
    hist.reconcile(network(tick, cold=True, fortinet=None, snmp=None, unifi=None), SITE_SCOPES,
                   tick, 30, GATEWAY, record_changes=False)
    assert hist.changes == prior
    poll(fortinet=None, snmp=None, unifi=None)
    poll(fortinet=None, snmp=None)
    poll(snmp=None)
    poll()
    assert hist.facts is not None
    tick += timedelta(minutes=1)
    changed = network(tick)
    changed["endpoint-0"]["identity"].update(name="Renamed endpoint", ip="192.0.2.241")
    hist.reconcile(changed, SITE_SCOPES, tick, 30, GATEWAY)
    assert hist.changes[:-1] == prior[1:]
    assert hist.changes[-1]["after"]["name"] == "Renamed endpoint"
    assert hist.changes[-1]["after"]["ip"] == "192.0.2.241"


def test_genuine_changes_displace_only_the_oldest_entries_and_retention_still_applies():
    hist = AtlasHistory()
    hist.reconcile(_site(NOW), SITE_SCOPES, NOW, 30, GATEWAY)
    prior = _populated(hist, NOW - timedelta(days=29))
    later = NOW + timedelta(minutes=1)
    moved = {**FDB, ENDPOINTS[0]: 7}
    newcomer = "00:00:5e:00:53:40"
    state = _site(later, lldp="hub:ap2", phone_link="ap", fdb=moved, arp=[*ENDPOINTS, newcomer], unifi_ports=range(1, 8))
    hist.reconcile(state, SITE_SCOPES, later, 30, GATEWAY)
    new = hist.changes[len(prior) - 6:]
    assert hist.changes[:len(prior) - 6] == prior[6:]
    assert {(c["category"], c["owner"], c["action"], (c["after"] or c["before"]).get("remote_device")
             or (c["after"] or c["before"]).get("local_interface") or "identity") for c in new} == {
        ("link", SWITCH, "removed", "hub:ap"), ("link", SWITCH, "added", "hub:ap2"),
        ("vlan", SWITCH, "added", ENDPOINTS[0]), ("link", GATEWAY, "added", newcomer),
        ("link", SWITCH, "removed", "0/8"), ("device", PHONE, "changed", "identity"),
    }
    # Survives a restart, and recording continues against the confirmed facts.
    hist = AtlasHistory.load(hist.payload())
    after = later + timedelta(minutes=1)
    hist.reconcile(_site(after, lldp="hub:ap2", phone_link="ap", fdb=moved, unifi_ports=range(1, 8)), SITE_SCOPES, after, 30, GATEWAY)
    assert len(hist.changes) == MAX_CHANGES and hist.changes[-6:] == new
    # Age, not unrelated churn, removes the remaining entries.
    aged = NOW + timedelta(days=1, hours=2)
    hist.reconcile(_site(aged, lldp="hub:ap2", phone_link="ap", fdb=moved, unifi_ports=range(1, 8)), SITE_SCOPES, aged, 30, GATEWAY)
    oldest = aged - timedelta(days=30)
    assert hist.changes == [c for c in [*prior[6:], *new] if datetime.fromisoformat(c["observed_at"]) >= oldest]
    assert len(hist.changes) < MAX_CHANGES - 6


def test_unreported_sources_are_held_only_within_retention():
    hist = AtlasHistory()
    hist.reconcile(_site(NOW), SITE_SCOPES, NOW, 30, GATEWAY)
    later = NOW + timedelta(days=2)
    hist.reconcile(_site(later, snmp="failed", last=NOW.isoformat()), SITE_SCOPES, later, 30, GATEWAY)
    assert hist.changes == []
    # An expired fact is retired without calling a failed poll a removal.
    expired = NOW + timedelta(days=31)
    hist.reconcile(_site(expired, snmp="failed", last=NOW.isoformat()), SITE_SCOPES, expired, 30, GATEWAY)
    assert hist.changes == []
    assert not any(entry["source"] in ("snmp_fdb", "snmp_interfaces", "snmp_lldp") for entry in hist.facts.values())


def test_upgrade_from_a_bounded_snapshot_starts_a_baseline_instead_of_recording_it(monkeypatch):
    monkeypatch.setattr(history_store, "MAX_EVIDENCE", 47)
    hist = AtlasHistory()
    hist.reconcile(_site(NOW), SITE_SCOPES, NOW, 30, GATEWAY)
    legacy = hist.payload()
    legacy.pop("baseline")
    prior = _populated(hist, NOW - timedelta(days=1))
    legacy["changes"] = prior
    assert not hist.nodes[SWITCH]["evidence"]
    monkeypatch.setattr(history_store, "MAX_EVIDENCE", 4096)
    upgraded = AtlasHistory.load(legacy)
    later = NOW + timedelta(minutes=1)
    upgraded.reconcile(_site(later), SITE_SCOPES, later, 30, GATEWAY)
    assert upgraded.changes == prior
    after = later + timedelta(minutes=1)
    upgraded.reconcile(_site(after, lldp="hub:ap2"), SITE_SCOPES, after, 30, GATEWAY)
    assert {(c["action"], (c["after"] or c["before"])["remote_device"]) for c in upgraded.changes[len(prior) - 2:]} == {
        ("added", "hub:ap2"), ("removed", "hub:ap"),
    }


def test_baseline_storage_limit_restarts_devices_it_could_not_keep(monkeypatch):
    hist = AtlasHistory()
    hist.reconcile(_site(NOW), SITE_SCOPES, NOW, 30, GATEWAY)
    monkeypatch.setattr(history_store, "MAX_BASELINE_BYTES", 4000)
    saved = hist.payload()
    assert SWITCH in saved["baseline"]["unknown"] and len(json.dumps(saved["baseline"])) <= 4000
    restored = AtlasHistory.load(saved)
    later = NOW + timedelta(minutes=1)
    restored.reconcile(_site(later, snmp=None, unifi="partial", unifi_ports=range(1, 3)),
                       SITE_SCOPES, later, 30, GATEWAY)
    assert restored.changes == []
    assert SWITCH in restored.unknown
    restored = AtlasHistory.load(restored.payload())
    after = later + timedelta(minutes=1)
    restored.reconcile(_site(after, lldp="hub:ap2"), SITE_SCOPES, after, 30, GATEWAY)
    assert restored.changes == []
    after += timedelta(minutes=1)
    restored.reconcile(_site(after, lldp="hub:ap3"), SITE_SCOPES, after, 30, GATEWAY)
    assert {(c["action"], (c["after"] or c["before"])["remote_device"]) for c in restored.changes} == {
        ("added", "hub:ap3"), ("removed", "hub:ap2"),
    }
    monkeypatch.setattr(history_store, "MAX_BASELINE_BYTES", 32)
    saved = restored.payload()
    assert "baseline" not in saved and saved["changes"] == restored.changes


def test_stale_rows_and_partial_reads_preserve_source_specific_authority():
    hist = AtlasHistory()
    scope = {"snmp": "enabled"}
    other = "unifi_ports:fixture"

    def state(stamp, snmp_status, unifi_status, rows):
        result = _state(snmp_status, rows, stamp)
        result[HUB]["collections"][other] = _status(unifi_status, stamp.isoformat(), stamp.isoformat())
        return result

    report = {**_row("hub:peer"), "source": other}
    hist.reconcile(state(NOW, "success", "success", [_row("first"), report]), scope, NOW, 30, HUB)
    later = NOW + timedelta(minutes=1)
    stale = {**_row("invented-peer", later), "freshness": "stale"}
    hist.reconcile(state(later, "failed", "partial", [stale]), scope, later, 30, HUB)
    assert hist.changes == []
    assert hist.sources[HUB][other]["last_success_at"] == later.isoformat()
    assert hist.sources[HUB][other]["complete"]
    hist = AtlasHistory.load(hist.payload())
    after = later + timedelta(minutes=1)
    hist.reconcile(state(after, "failed", "success", [stale]), scope, after, 30, HUB)
    assert {(row["action"], row["before"]["remote_device"]) for row in hist.changes} == {("removed", "hub:peer")}
    assert any(entry["value"].get("remote_device") == "first" for entry in hist.facts.values())


def test_history_reconciles_partial_failure_and_successful_empty_across_restart():
    history = AtlasHistory()
    scopes = {"snmp": "enabled"}
    history.reconcile(_state(rows=[_row("peer1")]), scopes, NOW, 30, HUB)
    saved = history.payload()
    assert "not-a-real-secret" not in json.dumps(saved)
    assert len(json.dumps(saved)) <= MAX_STORAGE_BYTES
    restored = AtlasHistory.load(saved)
    later = NOW + timedelta(minutes=5)
    result = restored.reconcile(_state(status=None), scopes, later, 30, HUB, record_changes=False)
    assert result[HUB]["evidence"][0]["freshness"] == "stale"
    assert result[HUB]["collections"]["snmp_lldp"]["status"] == "stale"
    result = restored.reconcile(_state(status="partial", rows=[_row("peer2", later)], time=later), scopes, later, 30, HUB)
    assert {row["remote_device"]: row["freshness"] for row in result[HUB]["evidence"]} == {
        "peer1": "stale", "peer2": "current",
    }
    assert [(row["category"], row["action"]) for row in restored.changes] == [("link", "added")]
    result = restored.reconcile(_state(time=later), scopes, later, 30, HUB)
    assert result[HUB]["evidence"] is None
    assert [change["action"] for change in restored.changes] == ["added", "removed", "removed"]
    expired = AtlasHistory.load(saved).reconcile(_state(status=None), scopes, NOW + timedelta(days=31), 30, HUB)
    assert expired[HUB]["evidence"] is None
    assert AtlasHistory.load({"version": 0, "nodes": {HUB: {}}}).nodes == {}


async def test_topology_store_is_private_and_restarts_with_stale_evidence(hass: HomeAssistant, fake_net, hass_storage):
    _network(fake_net)
    host = "192.0.2.2"
    fake_net.interfaces[host] = InterfaceInventory({101: InterfaceInfo(name="eth1", oper_status=1)}, {1: 101})
    fake_net.lldp[host] = [LldpNeighbor(0, 1, 1, "eth1", 5, AP_MAC, 4, "eth0", 5, None)]
    entry = _entry("auto")
    await _setup(hass, entry)
    coord = entry.runtime_data
    await coord._atlas_store.async_save(coord._atlas.payload())
    assert coord._atlas_store._private and coord._atlas_store._atomic_writes
    assert f"netorbit.{entry.entry_id}.atlas" in hass_storage

    fake_net.interfaces[host] = None
    fake_net.lldp[host] = None
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    switch = _node_states(hass)["core-switch"].attributes
    evidence = next(row for row in switch["relationship_evidence"] if row["source"] == "snmp_lldp")
    assert evidence["freshness"] == "stale" and evidence["remote_interface"] == "eth0"
    assert switch["interfaces"][0]["freshness"] == "stale"


def test_retained_rc9_switch_scope_and_identity_are_safe_during_failed_upgrade_poll():
    source = "fortiswitch_port_config:root"
    scopes = {"fortinet": "synthetic-unchanged"}
    old = _state(rows=[{**_row(None), "source": source, "relationship_type": "interface_configuration",
                        "context": {"vdom": "root", "serial": "example-switch", "layer": "logical"}}])
    saved = {"version": 1, "nodes": old, "scopes": scopes, "changes": [{"observed_at": NOW.isoformat(), "category": "device"}]}
    old[HUB]["collections"][source] = old[HUB]["collections"].pop("snmp_lldp")
    old[HUB]["evidence"].append({**_row("hub:unrelated"), "source": "atlas_identity",
                                 "relationship_type": "identity_match", "context": {}})
    restored = AtlasHistory.load(saved)
    current = restored.reconcile(_state(status=None), scopes, NOW + timedelta(minutes=1), 30, HUB)
    assert len(current[HUB]["evidence"]) == 1
    [row] = current[HUB]["evidence"]
    assert row["freshness"] == "stale" and row["context"]["collection_vdom"] == "root" and "vdom" not in row["context"]
    assert saved["nodes"][HUB]["evidence"][0]["context"]["vdom"] == "root"
    assert saved["changes"][0] in restored.changes


def test_disconnected_fortiswitch_retains_counter_totals_across_restart():
    stamp = NOW.isoformat()
    def snapshot(operational, totals, at):
        row = {"source": "fortiswitch_status", "local_device": HUB, "local_interface": "port1",
               "relationship_type": "interface_counters", "observed_at": at,
               "freshness": "current" if at else "stale", "context": {
                   "interface_id": "fortiswitch:fixture:port1", "operational_up": operational,
                   "counters": totals, "counter_observed_at": dict.fromkeys(totals, at),
               }}
        state = _state(rows=[row])
        state[HUB]["collections"]["fortiswitch_status"] = state[HUB]["collections"].pop("snmp_lldp")
        return state

    history = AtlasHistory()
    scope = {"fortinet": "fixture"}
    history.reconcile(snapshot(True, {"rx_packets": "18446744073709551614"}, stamp), scope, NOW, 30, HUB)
    restored = AtlasHistory.load(history.payload())
    result = restored.reconcile(snapshot(False, {}, None), scope, NOW + timedelta(minutes=1), 30, HUB)
    row = result[HUB]["evidence"][0]
    assert row["context"]["counters"] == {"rx_packets": "18446744073709551614"}
    assert row["context"]["counter_observed_at"] == {"rx_packets": stamp}
    assert row["observed_at"] == stamp and row["freshness"] == "stale"
    recovered = restored.reconcile(snapshot(True, {}, None), scope, NOW + timedelta(minutes=2), 30, HUB)
    row = recovered[HUB]["evidence"][0]
    assert row["context"]["counters"] == {"rx_packets": "18446744073709551614"}
    assert row["context"]["measurement_state"] == "retained"
