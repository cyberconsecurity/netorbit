"""Atlas local retention, restart reconciliation and change tracking."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
import json

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.json import prepare_save_json

from custom_components.netorbit import history as history_store
from custom_components.netorbit.history import AtlasHistory, AtlasStorageEncoder, MAX_CHANGES, MAX_STORAGE_BYTES
from custom_components.netorbit.snmp import InterfaceInfo, InterfaceInventory, LldpNeighbor
from custom_components.netorbit.tap import capture_paths
from custom_components.netorbit.topology import CollectionStatus, ObservationSnapshot
from custom_components.netorbit.zabbix import ZabbixConnection, ZabbixSnapshot, _event, _host, _metric, _problem, zabbix_evidence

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
        assert sum(r["freshness"] == "current" for r in result["hub:gateway"]["evidence"]) == len(rows)
        assert len(hist.nodes["hub:gateway"]["evidence"]) == 4
        assert hist.nodes[HUB]["evidence"][0]["remote_device"] == "peer"
        hist = AtlasHistory.load(hist.payload())
    assert hist.changes == []


SITE_SCOPES = {"snmp": "enabled", "fortinet": "fixture", "zabbix": "fixture"}
CAPTURE_SCOPES = {**SITE_SCOPES, "proxmox:fixture": "fixture"}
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


def _encode_snapshot(payload):
    wrapper = {"version": 1, "minor_version": 1, "key": "netorbit.01JABCDEFGHJKMNPQRSTVWXYZ0.atlas", "data": payload}
    _, encoded = prepare_save_json(wrapper, encoder=AtlasStorageEncoder)
    return encoded.encode() if isinstance(encoded, str) else encoded


def _capture_site(when, background):
    """Two TAP receives, two Proxmox bridges and the eight numeric items collected by Zabbix."""
    start = _site(when, metrics=0)
    stamp = when.isoformat()
    host = "proxmox:fixture:node:capture-host"
    tap = "tap:fixture"
    ports = ("eno1", "vmbr1", "eno2", "vmbr2")
    values = (32000, 0, 1500, 120)
    capture_ids = {str(i) for i in range(1, 9)}
    raw_items = [
        {"itemid": str(2 * index + offset), "hostid": "44", "key_": f"{key}[{port}]", "state": "0",
         "name": f"Interface {port}: {label}", "lastclock": str(int(when.timestamp())), "lastvalue": str(value),
         "value_type": "3", "delay": "0", "master_itemid": "91", "units": units}
        for index, (port, rx) in enumerate(zip(ports, values, strict=True))
        for offset, (key, label, value, units) in enumerate((("net.if.in", "Bits received", rx, "bps"),
                                                            ("net.if.status", "Operational status", 1, "")), 1)
    ]
    good = CollectionStatus("success", stamp, stamp)
    snapshot = ZabbixSnapshot(
        hosts=ObservationSnapshot([_host({"hostid": "44", "host": "capture-host", "status": "0"})], good),
        items=ObservationSnapshot([_metric(row) for row in raw_items], good), master_cadences={"91": 60},
    )
    by_owner, statuses = zabbix_evidence(
        ZabbixConnection("https://192.0.2.200", "test-only"), snapshot,
        {host: {"dns": ["capture-host"], "interfaces": [{"name": port} for port in ports]}}, when,
    )
    metrics = [asdict(row) for row in by_owner[host]]
    assert {r["context"]["item_id"] for r in metrics if r["relationship_type"] == "monitoring_metric"
            and r["context"]["interface_resolution"] == "resolved"} == capture_ids
    cables = []
    for output, physical, bridge in (("M1", "eno1", "vmbr1"), ("M2", "eno2", "vmbr2")):
        cables.extend((
            {**_ev("manual_tap", "monitor_cabling", tap, output, stamp, host, physical,
                   remote_device_resolution="resolved", remote_interface_resolution="resolved"), "classification": "confirmed"},
            _ev("proxmox:fixture:node:capture-host:network", "virtual_bridge_membership", host, physical, stamp, host, bridge,
                member_type="bridge", member_resolution="resolved"),
        ))
    paths, limited = capture_paths([*cables, *metrics], when)
    assert not limited
    assert sum(row.relationship_type == "capture_telemetry" for row in paths) == 8
    # Like the live coordinator, publish virtual-only device evidence through the existing gateway sensor.
    root = start[GATEWAY]
    root["collections"].update(statuses)
    root["collections"]["proxmox:fixture:node:capture-host:network"] = asdict(good)
    root["evidence"].extend(
        _ev("zabbix_items", "monitoring_metric", GATEWAY, None, stamp, item_id=str(1000 + i), key=f"net.if.in[port{i}]",
            name=f"Interface lab-switching-stack port {i}: inbound throughput", sample_state="fresh", units="bps",
            history=[[int(when.timestamp()) - sample * 60, 10000000 + sample + i] for sample in range(25)])
        for i in range(background)
    )
    root["evidence"].extend([*cables, *metrics, *(asdict(path) for path in paths)])
    return start, capture_ids


def test_oversized_gateway_retains_capture_metrics_topology_and_full_journal_after_restart():
    hist = AtlasHistory()
    state, capture_ids = _capture_site(NOW, 4000)
    hist.reconcile(state, CAPTURE_SCOPES, NOW, 30, GATEWAY)
    prior = _populated(hist, NOW - timedelta(days=1))
    # RC16 fitted whole owner records. This record alone is larger than its entire budget.
    assert len(json.dumps({GATEWAY: hist.nodes[GATEWAY]})) > MAX_STORAGE_BYTES
    saved = hist.payload()
    assert len(_encode_snapshot(saved)) <= MAX_STORAGE_BYTES
    root = saved["nodes"][GATEWAY]
    assert root["collections"]["zabbix_items"]["status"] == "success"
    report = saved["snapshot_retention"]
    assert report["status"] == "partial" and report["omitted"]["other"] > 0
    assert "capture" not in report["omitted"] and "topology" not in report["omitted"]

    def check_rows(rows, freshness):
        assert {r["context"].get("item_id") for r in rows if r["freshness"] == freshness} >= capture_ids
        assert {r["context"].get("source_item_id") for r in rows if r["freshness"] == freshness} >= capture_ids
        assert sum(r["relationship_type"] == "monitor_cabling" for r in rows) == 2
        assert sum(r["relationship_type"] == "virtual_bridge_membership" and r["freshness"] == freshness for r in rows) == 2

    check_rows(root["evidence"], "current")
    restored = AtlasHistory.load(json.loads(json.dumps(saved)))
    assert restored.omissions == report["omitted"] and restored.changes == prior
    assert restored.nodes[GATEWAY]["evidence"] == root["evidence"]  # Includes more than 512 rows.
    later = NOW + timedelta(minutes=1)
    cold = _site(later, fortinet=None, snmp=None, unifi=None, metrics=0)
    cold[GATEWAY]["collections"] = cold[GATEWAY]["evidence"] = None
    # Manual TAP cabling is rebuilt from configuration while the collector is still cold.
    cold[GATEWAY]["evidence"] = [row for row in state[GATEWAY]["evidence"] if row["relationship_type"] == "monitor_cabling"]
    result = restored.reconcile(cold, CAPTURE_SCOPES, later, 30, GATEWAY, record_changes=False)
    check_rows(result[GATEWAY]["evidence"], "stale")
    state, _ = _capture_site(later, 3700)
    restored.reconcile(state, CAPTURE_SCOPES, later, 30, GATEWAY)
    assert restored.changes == prior
    after = later + timedelta(minutes=1)
    state[SWITCH]["evidence"][-1]["remote_device"] = "hub:replacement-ap"
    restored.reconcile(state, CAPTURE_SCOPES, after, 30, GATEWAY)
    assert restored.changes[:-2] == prior[2:]
    assert {change["action"] for change in restored.changes[-2:]} == {"added", "removed"}


@pytest.mark.parametrize(("vlans", "retained"), [(32, 512), (64, 446), (100, 358)])
def test_vlan_journal_preserves_rc16_compact_retention_across_restart(vlans, retained):
    state, _ = _capture_site(NOW, 4000)
    hist = AtlasHistory()
    hist.reconcile(state, CAPTURE_SCOPES, NOW, 30, GATEWAY)
    relation = {"source": "fortiswitch_port_config", "relationship_type": "interface_configuration",
                "classification": "confirmed", "local_device": "hub:fixture-switch", "local_interface": "port24",
                "remote_device": None, "remote_interface": None, "native_vlan": 1}
    hist.changes = [{"category": "vlan", "owner": "hub:fixture-switch", "action": "changed",
                     "observed_at": (NOW + timedelta(seconds=i)).isoformat(),
                     "before": {**relation, "allowed_vlans": list(range(1, vlans + 1))},
                     "after": {**relation, "allowed_vlans": list(range(2, vlans + 2))}} for i in range(MAX_CHANGES)]
    # Match the exact RC16 boundary (the compact journal must be strictly below one eighth of the budget).
    expected = hist.changes[-retained:]
    used = sum(len(json.dumps(change, ensure_ascii=True)) + 1 for change in expected)
    assert used < MAX_STORAGE_BYTES // 8
    if retained < MAX_CHANGES:
        assert used + len(json.dumps(hist.changes[-retained - 1], ensure_ascii=True)) + 1 >= MAX_STORAGE_BYTES // 8
    encoded = _encode_snapshot(hist.payload())
    assert len(encoded) <= MAX_STORAGE_BYTES
    restored = AtlasHistory.load(json.loads(encoded)["data"])
    assert restored.changes == restored.payload()["changes"] == expected


@pytest.mark.parametrize("cutoff", ["count", "bytes"])
@pytest.mark.parametrize("shared", [False, True], ids=["separate-owner", "shared-owner"])
def test_reachability_and_capture_precede_bulk_metrics_with_owner_fairness(monkeypatch, cutoff, shared):
    stamp = NOW.isoformat()
    other = "hub:second-switch"
    state = _state(rows=[_row("peer")])
    state[other] = {**state[HUB], "evidence": []}
    state[HUB]["evidence"] += [
        _ev("zabbix_items", "monitoring_metric", HUB, "eth1", stamp, item_id="99", value=100, units="bps"),
        _ev("zabbix_items", "capture_telemetry", HUB, "eth1", stamp, stage="interface_ingress", source_item_id="99"),
    ]
    for owner in (HUB, other):
        state[owner]["evidence"] += [
            _ev("fortigate_arp", "ip_reachability", owner, "lan1", stamp, "fixture-endpoint", ip="192.0.2.40"),
            _ev("snmp_fdb", "mac_reachability", owner, "lan1", stamp, "fixture-endpoint", fdb_id=1),
            *(_ev("zabbix_items", "monitoring_metric", owner, "eth0", stamp, item_id=str(i + 100), name="x" * 400)
              for i in range(80)),
        ]
    if shared:
        state[HUB]["evidence"].extend(state[other]["evidence"])
        state[other]["evidence"] = []
    limit = MAX_STORAGE_BYTES if cutoff == "count" else 12_000
    monkeypatch.setattr(history_store, "MAX_STORAGE_BYTES", limit)
    monkeypatch.setattr(history_store, "MAX_EVIDENCE", 19 if cutoff == "count" else 4096)
    hist = AtlasHistory(redaction_salt="a" * 64)
    hist.reconcile(state, SITE_SCOPES, NOW, 30, HUB)
    saved = hist.payload()
    assert len(_encode_snapshot(saved)) <= limit
    counts = []
    retained = [r for node in saved["nodes"].values() for r in node["evidence"]]
    for owner in (HUB, other):
        rows = [r for r in retained if r["local_device"] == owner]
        assert {r["relationship_type"] for r in rows} >= {"ip_reachability", "mac_reachability"}
        counts.append(sum(bool(r["context"].get("name")) for r in rows))
        if owner == HUB:
            assert {r["context"].get("item_id") for r in rows} >= {"99"}
            assert any(r["relationship_type"] == "capture_telemetry" for r in rows)
    assert min(counts) > 0 and abs(counts[0] - counts[1]) <= 1
    assert saved["snapshot_retention"]["omitted"] == {"other": 160 - sum(counts)}
    reversed_state = {key: {**node, "evidence": list(reversed(node["evidence"]))} for key, node in reversed(list(state.items()))}
    again = AtlasHistory(redaction_salt="a" * 64)
    again.reconcile(reversed_state, SITE_SCOPES, NOW, 30, HUB)
    assert again.payload() == saved


def test_non_json_evidence_is_normalized_before_ranking_and_reload():
    hist = AtlasHistory()
    stamp = NOW.isoformat()
    observation = _ev("zabbix_items", "monitoring_metric", HUB, "eth1", stamp,
                      item_id=NOW, sample={"time": NOW, "rate": float("nan"), "valid": 0})
    state = _state(rows=[_row("peer"), observation])
    state[HUB]["collections"]["zabbix_items"] = _status("success", stamp)
    result = hist.reconcile(state, SITE_SCOPES, NOW, 30, HUB)
    assert result[HUB]["evidence"][-1]["context"]["item_id"] == NOW
    saved = hist.payload()
    assert saved["nodes"][HUB]["evidence"][-1]["context"] == {
        "item_id": None, "sample": {"time": None, "rate": None, "valid": 0},
    }
    restored = AtlasHistory.load(saved)
    restored.reconcile(state, SITE_SCOPES, NOW, 30, HUB)
    assert restored.changes == []
    assert restored.payload() == saved


def test_restart_distinguishes_current_omissions_from_unavailable_carry_forward(monkeypatch):
    monkeypatch.setattr(history_store, "MAX_EVIDENCE", 4)
    state = _state(rows=[_row("peer"), *(_ev("zabbix_items", "monitoring_metric", HUB, "eth1", NOW.isoformat(), item_id=str(i))
                                       for i in range(6))])
    state[HUB]["collections"]["zabbix_items"] = _status("success", NOW.isoformat())
    hist = AtlasHistory()
    hist.reconcile(state, SITE_SCOPES, NOW, 30, HUB)
    same_snapshot = hist.payload()
    assert same_snapshot["snapshot_retention"] == {"status": "partial", "omitted": {"other": 3}, "previous_omitted": {}}
    restored = AtlasHistory.load(json.loads(_encode_snapshot(same_snapshot))["data"])
    later = NOW + timedelta(minutes=1)
    cold = _state(status=None, time=later)
    restored.reconcile(cold, SITE_SCOPES, later, 30, HUB, record_changes=False)
    assert restored.payload() == same_snapshot
    restored.reconcile(cold, SITE_SCOPES, later, 30, HUB)
    current_snapshot = restored.payload()
    first_report = {"status": "complete", "omitted": {}, "previous_omitted": {"other": 3}}
    assert current_snapshot["snapshot_retention"] == first_report
    later += timedelta(minutes=1)
    restored.reconcile(cold, SITE_SCOPES, later, 30, HUB)
    current_snapshot = restored.payload()
    assert current_snapshot["snapshot_retention"] == first_report
    assert restored.payload() == current_snapshot
    assert restored.changes == []

    restarted = AtlasHistory.load(json.loads(_encode_snapshot(current_snapshot))["data"])
    assert restarted.payload() == current_snapshot
    later += timedelta(minutes=1)
    restarted.reconcile(cold, SITE_SCOPES, later, 30, HUB, record_changes=False)
    assert restarted.payload() == current_snapshot
    restarted.reconcile(cold, SITE_SCOPES, later, 30, HUB)
    complete_report = {"status": "complete", "omitted": {}, "previous_omitted": {}}
    assert restarted.payload()["snapshot_retention"] == complete_report
    later += timedelta(minutes=1)
    restarted.reconcile(cold, SITE_SCOPES, later, 30, HUB)
    latest = restarted.payload()
    assert latest["snapshot_retention"] == complete_report
    assert restarted.payload() == latest
    assert restarted.changes == []


def test_snapshot_selection_is_deterministic_and_discloses_capture_omission(monkeypatch):
    state, capture_ids = _capture_site(NOW, 80)
    monkeypatch.setattr(history_store, "MAX_EVIDENCE", 40)
    history = AtlasHistory(redaction_salt="a" * 64)
    history.reconcile(state, SITE_SCOPES, NOW, 30, GATEWAY)
    saved = history.payload()
    rows = saved["nodes"][GATEWAY]["evidence"]
    assert {row["context"].get("item_id") for row in rows} >= capture_ids
    assert saved["snapshot_retention"]["omitted"].keys() == {"reachability", "other"}
    reordered = {key: {**node, "evidence": list(reversed(node["evidence"] or ()))}
                 for key, node in reversed(list(state.items()))}
    same = AtlasHistory(redaction_salt="a" * 64)
    same.reconcile(reordered, SITE_SCOPES, NOW, 30, GATEWAY)
    assert same.payload() == saved
    monkeypatch.setattr(history_store, "MAX_EVIDENCE", 19)
    same.reconcile(reordered, SITE_SCOPES, NOW, 30, GATEWAY)
    clipped = same.payload()
    assert clipped["snapshot_retention"]["omitted"]["capture"] > 0
    assert clipped["nodes"][GATEWAY]["collections"]["zabbix_items"]["status"] == "success"
    assert same.changes == []


def test_observation_turnover_restart_and_partial_collection_keep_a_full_journal(monkeypatch):
    # The evidence cap clips the changing monitoring volume while keeping switch topology and reachability.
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
    assert stored_switch == {12}  # Eight port rows, three learned MACs and one LLDP adjacency.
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
    legacy.pop("snapshot_retention")
    legacy["nodes"][SWITCH]["evidence"] = []  # Legacy owner-order clipping.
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
    assert not coord._atlas_store._serialize_in_event_loop
    assert coord._atlas_store._encoder is AtlasStorageEncoder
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


def test_open_problems_and_use_are_kept_before_learned_addresses():
    from custom_components.netorbit.history import _ranked_evidence

    row = lambda kind, **context: {"relationship_type": kind, "local_device": "hub:a", "freshness": "current", "context": context}  # noqa: E731
    evidence = [row("security_detection", event_id="1"), row("mac_reachability", fdb_id=1), row("monitoring_problem", event_id="2", suppressed=True),
                row("monitoring_metric", item_id="3"), row("monitoring_metric", item_id="4", usage="disk"), row("monitoring_problem", event_id="5"),
                row("monitoring_problem", event_id="6", suppressed=True, category="security_control"), row("physical_cabling")]
    order = [entry[2] for entry in _ranked_evidence({"hub:a": {"evidence": evidence}})]
    assert order[0]["relationship_type"] == "physical_cabling"
    assert {item["context"].get("event_id") or item["context"].get("item_id") for item in order[1:4]} == {"4", "5", "6"}
    assert order[4]["relationship_type"] == "mac_reachability" and order[-1]["context"]["suppressed"]
