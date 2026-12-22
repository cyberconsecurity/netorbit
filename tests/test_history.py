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
