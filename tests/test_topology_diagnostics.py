"""Atlas diagnostics distinguish observations, possible causes and coverage gaps."""

from datetime import UTC, datetime

from homeassistant.core import HomeAssistant

from custom_components.netorbit.topology_diagnostics import diagnose_topology

from .test_auto_and_tools import _network
from .test_integration import _entry, _setup


def test_correlates_failed_presence_links_visibility_and_history():
    now = datetime(2026, 1, 2, tzinfo=UTC)
    timestamp = now.isoformat()
    devices = {
        "hub:core": {
            "status": "stale", "kind": "hub", "interfaces": [{
                "name": "eth1", "admin_status": 1, "oper_status": 2, "freshness": "current", "observed_at": timestamp,
            }],
            "collections": {"snmp_lldp": {"status": "failed", "last_attempt_at": timestamp}},
        },
        "pc": {"status": "stale", "kind": "device", "link": "hub:core"},
        "camera": {"status": "stale", "kind": "device", "link": "hub:core"},
        "sensor": {"status": "stale", "kind": "device", "link": "hub:core", "sleepy": True},
    }
    evidence = [
        {"relationship_type": "monitoring_problem", "local_device": "hub:core", "freshness": "current",
         "context": {"event_id": "5", "severity": 4}},
        {"relationship_type": "visibility_gap", "local_device": "tap:test", "classification": "unknown",
         "context": {"detail": "No capture cable confirmed"}},
    ]
    changes = [
        {"owner": "hub:core", "category": "interface", "observed_at": timestamp,
         "before": {"oper_status": 1}, "after": {"name": "eth1", "oper_status": 2}},
        {"owner": "hub:gateway", "category": "placement", "action": "changed", "observed_at": timestamp,
         "before": {"host": "a"}, "after": {"host": "b", "local_device": "guest:1"}},
        {"owner": "pc", "category": "wireless", "action": "changed", "observed_at": timestamp,
         "before": {"remote_device": "ap1"}, "after": {"remote_device": "ap2"}},
    ]
    records = diagnose_topology(devices, evidence, changes, now)["findings"]
    matching = {r["code"]: r for r in records}
    domain = matching["possible_upstream_dependency"]
    assert domain["type"] == "inference" and domain["potential_dependents"] == ["camera", "pc"]
    assert domain["details"]["correlated_problem_ids"] == ["5"]
    assert matching["link_reported_down"]["type"] == "observation"
    assert matching["monitor_visibility_gap"]["type"] == "unknown"
    assert matching["collector_incomplete"]["details"]["source"] == "snmp_lldp"
    assert matching["guest_host_changed"]["device"] == "guest:1"
    assert matching["wireless_ap_changed"]["details"]["transition_time"] == "unknown"
    bounded = diagnose_topology(devices, evidence, changes, now, limit=2)
    assert len(bounded["findings"]) == 2 and bounded["total"] == len(records)


async def test_diagnostic_service_reads_existing_data(hass: HomeAssistant, fake_net):
    _network(fake_net)
    await _setup(hass, _entry("auto"))
    result = await hass.services.async_call("netorbit", "diagnose_topology", {"limit": 10}, blocking=True, return_response=True)
    assert result["hours"] == 24
    assert len(result["findings"]) <= 10
