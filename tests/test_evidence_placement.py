"""Overview placement from recorded cables, neighbor reports and controller uplinks."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

from custom_components.netorbit.const import CONF_HUBS
from custom_components.netorbit.coordinator import NetOrbitCoordinator, Node
from custom_components.netorbit.fortinet import STATUS_PATH
from custom_components.netorbit.paths import cabled_hubs, measured_parents

ROOT = "hub:gateway"
ROLES = {
    ROOT: "firewall", "hub:core": "switch", "hub:flex": "switch", "hub:ap": "access_point", "hub:mesh": "access_point",
    "hub:isp": "isp", "hub:branch": "remote_gateway", "hub:bswitch": "switch", "hub:bap": "access_point", "hub:bisp": "isp",
}


def _row(kind, local, remote, a=None, b=None, **over):
    return {"relationship_type": kind, "local_device": local, "remote_device": remote, "local_interface": a, "remote_interface": b,
            "source": "fixture", "freshness": "current", "classification": "confirmed", "context": {}, **over}


def _evidence():
    return [
        _row("physical_cabling", "tap:lan", ROOT, "A2", "lan2"),
        _row("physical_cabling", "tap:lan", "hub:core", "B2", "p1"),
        _row("tap_forwarding", "tap:lan", "tap:lan", "A2", "B2"),
        _row("tap_forwarding", "tap:lan", "tap:lan", "B2", "A2"),
        _row("physical_cabling", "hub:flex", "hub:core", "Port 1", "p18"),
        _row("physical_cabling", "hub:ap", "hub:flex", "Port 1", "Port 3"),
        _row("controller_uplink", "hub:mesh", "hub:ap", classification="inferred", context={"layer": "wireless"}),
        _row("physical_cabling", "hub:isp", ROOT, "lan", "wan1"),
        _row("physical_cabling", "hub:bisp", "hub:branch", "lan", "wan1"),
        _row("physical_cabling", "hub:branch", "hub:bswitch", "internal1", "Port 1"),
        _row("physical_cabling", "hub:bswitch", "hub:bap", "Port 2", "Port 1"),
        _row("physical_cabling", "hub:bswitch", "camera", "Port 3"),
    ]


def test_parents_follow_cables_through_a_tap_and_mesh_uplinks():
    found = measured_parents(ROLES, _evidence(), ROOT)
    assert found == {
        "hub:core": (ROOT, True), "hub:flex": ("hub:core", True), "hub:ap": ("hub:flex", True), "hub:mesh": ("hub:ap", False),
        "hub:bswitch": ("hub:branch", True), "hub:bap": ("hub:bswitch", True),
    }


def test_a_cable_beats_a_report_and_a_current_report_beats_a_stale_one():
    cables = _evidence()
    shortcut = _row("protocol_adjacency", "hub:ap", ROOT, classification="inferred")
    assert measured_parents(ROLES, [shortcut, *cables], ROOT)["hub:ap"] == ("hub:flex", True)
    old = _row("controller_uplink", "hub:mesh", "hub:core", freshness="stale", classification="inferred")
    assert measured_parents(ROLES, [old, *cables], ROOT)["hub:mesh"] == ("hub:ap", False)


def test_disputed_and_monitoring_rows_do_not_place_anything():
    rows = [
        _row("protocol_adjacency", "hub:core", ROOT, classification="conflicting"),
        _row("protocol_adjacency", "hub:flex", ROOT, context={"layer": "monitoring"}),
        _row("protocol_adjacency", "hub:ap", ROOT, context={"competes_with_verified_cabling": True}),
    ]
    assert measured_parents(ROLES, rows, ROOT) == {}


def test_a_device_cabled_to_two_hubs_is_not_placed():
    rows = [_row("physical_cabling", "hub:core", "nvr", "p5"), _row("physical_cabling", "hub:core", "host", "p6"),
            _row("physical_cabling", "hub:flex", "host", "Port 2")]
    assert cabled_hubs(ROLES, rows) == {"nvr": "hub:core"}


def _node(key, link, kind="hub", placement="snmp", **over):
    return Node(key=key, kind=kind, name=key, ip=None, mac=None, icon="mdi:lan", link=link, status="online",
                topology_role=ROLES.get(key, "endpoint"), placement=placement, **over)


def _place(evidence, nodes, locked=()):
    coordinator = SimpleNamespace(opts={CONF_HUBS: [{"id": key.removeprefix("hub:"), "parent_locked": key in locked} for key in ROLES]})
    nodes = {node.key: node for node in nodes}
    return NetOrbitCoordinator._place_from_evidence(coordinator, nodes, evidence, {}), nodes


def _hubs(**over):
    links = {ROOT: None, "hub:branch": "gateway", "hub:bisp": "branch", **over}
    return [_node(key, links.get(key, "core" if key != "hub:core" else "gateway")) for key in ROLES]


def test_hubs_and_devices_move_to_where_the_evidence_puts_them():
    port = [_row("controller_client_port", switch, client, "Port 2", classification="inferred")
            for switch, client in (("hub:flex", "sensor"), ("hub:flex", "pinned"), ("hub:bswitch", "elsewhere"))]
    devices = [_node(key, "core", "device", placement) for key, placement in
               (("camera", "snmp"), ("sensor", "snmp"), ("pinned", "manual"), ("elsewhere", "snmp"))]
    moved, nodes = _place([*_evidence(), *port], [*_hubs(), *devices])
    assert moved
    assert {key: nodes[key].link for key in ("hub:flex", "hub:ap", "hub:mesh", "hub:bswitch", "hub:bap", "hub:branch", "hub:bisp")} == {
        "hub:flex": "core", "hub:ap": "flex", "hub:mesh": "ap", "hub:bswitch": "branch", "hub:bap": "bswitch",
        "hub:branch": "gateway", "hub:bisp": "branch",
    }
    assert (nodes["camera"].link, nodes["camera"].placement) == ("bswitch", "cable")
    assert (nodes["sensor"].link, nodes["sensor"].placement) == ("flex", "controller")
    # A person's placement stands, and a client port only refines within the branch the device is already in.
    assert nodes["pinned"].link == nodes["elsewhere"].link == "core"


def test_a_locked_parent_yields_to_a_recorded_cable_only():
    _, nodes = _place(_evidence(), _hubs(), locked={"hub:ap", "hub:mesh"})
    assert nodes["hub:ap"].link == "flex" and nodes["hub:mesh"].link == "core"


def test_placement_never_makes_a_loop():
    # The person hung core below the access point and locked it; the report alone may not close the loop.
    rows = [_row("protocol_adjacency", "hub:core", ROOT, classification="inferred"),
            _row("protocol_adjacency", "hub:flex", "hub:core", classification="inferred"),
            _row("protocol_adjacency", "hub:ap", "hub:flex", classification="inferred")]
    _, nodes = _place(rows, _hubs(**{"hub:core": "ap", "hub:flex": "gateway", "hub:ap": "gateway"}), locked={"hub:core"})
    for key in ROLES:
        seen, at = set(), key
        while at != ROOT:
            assert at not in seen
            seen.add(at)
            at = f"hub:{nodes[at].link}"


def test_a_switch_the_fortigate_reports_connected_is_online_without_an_address():
    switch = _node("hub:core", "gateway")
    switch.status = ""
    def run(connected, read):
        switch.status = ""
        coordinator = SimpleNamespace(_forti_hubs={"S1": "core"}, _forti={"S1": SimpleNamespace(connected=connected)},
                                      _forti_reads={STATUS_PATH: SimpleNamespace(status=SimpleNamespace(status=read))})
        NetOrbitCoordinator._mark_connected_switches(coordinator, {"hub:core": switch}, {"hub:core": "core"}, datetime.now(UTC))
        return switch.status
    assert (run(True, "success"), run(False, "success"), run(True, "failed")) == ("online", "", "")
