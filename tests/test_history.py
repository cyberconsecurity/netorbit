"""Atlas local retention, restart reconciliation and change tracking."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json

from homeassistant.core import HomeAssistant

from custom_components.netorbit.history import AtlasHistory, MAX_STORAGE_BYTES
from custom_components.netorbit.snmp import InterfaceInfo, InterfaceInventory, LldpNeighbor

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
