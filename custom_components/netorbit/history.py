"""Bounded, local snapshots and topology changes. No collector configuration is stored."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
from secrets import token_hex
from typing import Any

from .topology import collection_scope

HISTORY_VERSION = 1
DEFAULT_RETENTION_DAYS = 30
MAX_RETENTION_DAYS = 365
MAX_NODES = 2048
MAX_EVIDENCE = 4096
MAX_CHANGES = 512
MAX_STORAGE_BYTES = 4 * 1024 * 1024
_MONITORING_RECORDS = ("monitoring_event", "monitoring_problem")
_PRIVATE = ("credential", "password", "secret", "token", "community", "authorization")
_OBSERVED_FIELDS = (
    "vlan_id", "vlan_indices", "native_vlan", "allowed_vlans", "untagged_vlans", "trunk_vlans", "subnet",
    "parent_interface", "members", "bridge_ports", "bond_members", "vlan_aware", "bridge", "gateway",
    "configured", "interface_type", "role", "admin_status", "route_type", "zone", "vdom", "vrf",
    "ssid", "bssid", "host", "status", "previous_host", "aggregation_configured", "observed_direction",
    "port_role", "tool", "model", "detail", "operational_state",
)


def _clean(value: Any, depth: int = 0) -> Any:
    if depth >= 8:
        return None
    if isinstance(value, dict):
        return {
            key: _clean(child, depth + 1) for key, child in value.items()
            if isinstance(key, str) and key != "url" and not any(part in key.casefold() for part in _PRIVATE)
        }
    if isinstance(value, (list, tuple)):
        return [_clean(child, depth + 1) for child in value[:512]]
    if isinstance(value, str):
        return value[:512]
    return value if value is None or type(value) in (int, float, bool) else None


def _family(source: str | None) -> str | None:
    if not source:
        return None
    if source.startswith("snmp_"):
        return "snmp"
    if source.startswith(("fortigate_", "fortiswitch_")):
        return "fortinet"
    if source.startswith("zabbix_"):
        return "zabbix"
    if source.startswith("utmstack_"):
        return "utmstack"
    if source.startswith("proxmox:"):
        return ":".join(source.split(":")[:2])
    if source.startswith("unifi_wireless:"):
        return source
    return None


def _valid_stamp(value: Any, oldest: datetime) -> bool:
    if isinstance(value, str):
        try:
            at = datetime.fromisoformat(value)
            return at.tzinfo is not None and at >= oldest
        except ValueError:
            pass
    return False


def _row_id(row: dict) -> str:
    context = row.get("context") or {}
    kind = row.get("relationship_type")
    base = [row.get("source"), kind, row.get("local_device"), row.get("local_interface")]
    if kind in ("guest_placement", "wireless_association", "virtual_interface"):
        return json.dumps(base, separators=(",", ":"))
    return json.dumps(
        [*base, row.get("local_port"), row.get("remote_device"), row.get("remote_interface"),
         *(context.get(k) for k in ("fdb_id", "vlan_id", "subnet", "event_id", "item_id", "observed_direction", "record_id")),
         *([context.get("vdom"), context.get("vrf"), context.get("route_id")] if kind in ("route", "vpn_tunnel") else [])],
        sort_keys=True, separators=(",", ":"),
    )


def _retain_switch_counters(evidence: list[dict], stored: list[dict], oldest: datetime) -> None:
    previous = {row["context"].get("interface_id"): row["context"] for row in stored
                if row.get("relationship_type") == "interface_counters"}
    for row in evidence:
        context = row["context"]
        if (row.get("relationship_type") != "interface_counters" or row.get("source") != "fortiswitch_status"
                or not context.get("interface_id")):
            continue
        prior = previous.get(context["interface_id"], {})
        times = context["counter_observed_at"]
        previous_times = prior.get("counter_observed_at") or {}
        retained = {key: value for key, value in prior.get("counters", {}).items()
                    if key not in times and _valid_stamp(previous_times.get(key), oldest)
                    and isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 20}
        if retained:
            row["context"] = {
                **context, **{key: int(value) for key, value in retained.items()},
                "counters": {**retained, **context["counters"]},
                "counter_observed_at": {**{key: previous_times[key] for key in retained}, **times},
            }
            row["observed_at"] = row["observed_at"] or max(row["context"]["counter_observed_at"].values())
            if row["freshness"] != "current":
                row["freshness"] = "stale"
                row["context"]["measurement_state"] = "retained"


def _related(row: dict) -> dict:
    context = row.get("context") or {}
    return {
        **{key: row.get(key) for key in ("source", "relationship_type", "classification", "local_device",
                                         "local_interface", "remote_device", "remote_interface")},
        **{field: context[field] for field in _OBSERVED_FIELDS if context.get(field) is not None},
    }


def _facts(nodes: dict[str, dict]) -> dict[tuple[str, str, str], dict]:
    facts = {}
    for key, node in nodes.items():
        facts["device", key, key] = node["identity"]
        for iface in node.get("interfaces") or ():
            ident = iface.get("id")
            if ident:
                facts["interface", key, ident] = {
                    field: iface.get(field) for field in (
                        "name", "alias", "description", "if_index", "admin_status", "oper_status",
                        "speed_mbps", "duplex", "bridge_ports",
                    )
                }
        for row in node.get("evidence") or ():
            kind = row.get("relationship_type")
            context = row.get("context") or {}
            # A collector page can add or retire old alerts and problems without
            # changing the topology they describe.
            if kind in _MONITORING_RECORDS or kind in (
                None, "unknown", "monitoring_metric", "interface_counters", "identity_match",
                "address_observation", "security_detection", "controller_client_port",
            ):
                continue
            category = "wireless" if kind == "wireless_association" else "placement" if kind == "guest_placement" else (
                "vlan" if context.get("vlan_id") or context.get("vlan_indices") or context.get("native_vlan") else "link"
            )
            facts[category, key, _row_id(row)] = _related(row)
    return facts


@dataclass
class AtlasHistory:
    nodes: dict[str, dict] = field(default_factory=dict)
    scopes: dict[str, str] = field(default_factory=dict)
    changes: list[dict] = field(default_factory=list)
    baseline: bool = False
    redaction_salt: str = field(default_factory=lambda: token_hex(32), repr=False)

    @classmethod
    def load(cls, payload: Any) -> AtlasHistory:
        if not isinstance(payload, dict) or payload.get("version") != HISTORY_VERSION:
            return cls()
        raw_nodes, scopes, changes = (payload.get(key) for key in ("nodes", "scopes", "changes"))
        nodes = {}
        for key, node in list(raw_nodes.items())[:MAX_NODES] if isinstance(raw_nodes, dict) else ():
            if not isinstance(key, str) or not isinstance(node, dict) or not isinstance(node.get("identity"), dict):
                continue
            rows, interfaces, statuses = (node.get(k) for k in ("evidence", "interfaces", "collections"))
            nodes[key] = _clean({
                "identity": node["identity"],
                "evidence": [row for row in rows if isinstance(row, dict) and isinstance(row.get("context"), dict)]
                if isinstance(rows, list) else [],
                "interfaces": [iface for iface in interfaces if isinstance(iface, dict)] if isinstance(interfaces, list) else None,
                "collections": {s: status for s, status in statuses.items() if isinstance(status, dict)}
                if isinstance(statuses, dict) else {},
            })
        salt = payload.get("redaction_salt")
        valid_salt = isinstance(salt, str) and len(salt) == 64 and all(char in "0123456789abcdef" for char in salt)
        return cls(
            nodes,
            _clean(scopes) if isinstance(scopes, dict) else {},
            [_clean(change) for change in changes[-MAX_CHANGES:] if isinstance(change, dict)] if isinstance(changes, list) else [],
            bool(nodes),
            salt if valid_salt else token_hex(32),
        )

    def reconcile(
        self, current: dict[str, dict], scopes: dict[str, str], now: datetime, retention: int,
        shared: str, *, record_changes: bool = True,
    ) -> dict[str, dict]:
        oldest = now - timedelta(days=retention)
        applicable = {key for key in scopes if scopes[key] == self.scopes.get(key)}
        shared_sources = current.get(shared, {}).get("collections") or {}
        previous = self.nodes
        old_shared = previous.get(shared, {}).get("collections") or {}
        reconciled = {}
        for key, node in current.items():
            evidence = [collection_scope(row) for row in node.get("evidence") or ()]
            interfaces = node.get("interfaces")
            collections = dict(node.get("collections") or {})
            stored = previous.get(key)
            if stored and (node["identity"]["kind"] != "hub" or stored["identity"].get("ip") == node["identity"].get("ip")):
                old_collections = stored.get("collections") or {}
                staged: dict[str, list[dict]] = defaultdict(list)
                for row in stored.get("evidence") or ():
                    if source := row.get("source"):
                        staged[source].append(row)
                if "fortinet" in applicable:
                    _retain_switch_counters(evidence, staged["fortiswitch_status"], oldest)
                ids = {_row_id(row) for row in evidence}
                fallback_sources = {source: old_shared[source] for source in staged if source in old_shared and _family(source) != "snmp"}
                for source, old_status in {**fallback_sources, **old_collections}.items():
                    state = collections.get(source) or (shared_sources.get(source) if _family(source) != "snmp" else None)
                    if _family(source) not in applicable or (state and state.get("status") == "success"):
                        continue
                    if not _valid_stamp(old_status.get("last_success_at"), oldest):
                        continue
                    if source not in collections and source not in shared_sources:
                        collections[source] = {**old_status, "status": "stale"}
                    if source == "snmp_interfaces" and interfaces is None:
                        interfaces = [{**iface, "freshness": "stale"} for iface in stored.get("interfaces") or ()
                                      if iface.get("source", source) == source]
                    if source == "fortiswitch_status":
                        names = {str(iface.get("name")).casefold() for iface in interfaces or ()}
                        retained = [{**iface, "freshness": "stale"} for iface in stored.get("interfaces") or ()
                                    if iface.get("source") == source and str(iface.get("name")).casefold() not in names]
                        if retained:
                            interfaces = [*(interfaces or ()), *retained]
                    for row in staged[source]:
                        if _row_id(row) not in ids and (
                            row.get("observed_at") is None or _valid_stamp(row["observed_at"], oldest)
                        ):
                            evidence.append(collection_scope({**row, "freshness": "stale"}))
            reconciled[key] = {
                "identity": node["identity"], "evidence": evidence or None,
                "interfaces": interfaces, "collections": collections or None,
            }
        saved = self._bounded(reconciled, previous)
        self.changes = [row for row in self.changes if _valid_stamp(row.get("observed_at"), oldest)]
        if record_changes and self.baseline and saved != previous:
            after, before = _facts(saved), _facts(previous)
            for key in sorted(before.keys() | after.keys()):
                if before.get(key) == after.get(key):
                    continue
                category, owner, _ = key
                self.changes.append({
                    "category": category, "owner": owner, "observed_at": now.isoformat(),
                    "action": "changed" if key in before and key in after else "added" if key in after else "removed",
                    "before": before.get(key), "after": after.get(key),
                })
        self.changes = self.changes[-MAX_CHANGES:]
        if record_changes:
            self.nodes = saved
            self.scopes = scopes
            self.baseline = bool(saved)
        return reconciled

    @staticmethod
    def _bounded(current: dict[str, dict], previous: dict[str, dict]) -> dict[str, dict]:
        saved = {}
        nodes = sorted(current.items())[:MAX_NODES]
        # Keep the snapshot's topology baseline stable as monitoring pages rotate.
        other_rows = sum(row.get("relationship_type") not in _MONITORING_RECORDS
                         for _, node in nodes for row in node.get("evidence") or ())
        monitoring_remaining = max(0, MAX_EVIDENCE - other_rows)
        remaining = MAX_EVIDENCE
        for key, node in nodes:
            evidence = []
            for row in node.get("evidence") or ():
                if len(evidence) == remaining:
                    break
                if row.get("relationship_type") in _MONITORING_RECORDS:
                    if monitoring_remaining == 0:
                        continue
                    monitoring_remaining -= 1
                evidence.append(row)
            remaining -= len(evidence)
            raw = {**node, "evidence": evidence}
            if previous.get(key) == raw:
                saved[key] = previous[key]
            else:
                saved[key] = {
                    "identity": _clean(node["identity"]), "interfaces": _clean(node.get("interfaces")),
                    "collections": _clean(node.get("collections")), "evidence": [_clean(row) for row in evidence],
                }
        return saved

    def payload(self) -> dict:
        nodes, remaining = {}, MAX_STORAGE_BYTES
        changes = []
        history_budget = MAX_STORAGE_BYTES // 8
        for change in reversed(self.changes[-MAX_CHANGES:]):
            history_budget -= len(json.dumps(change, ensure_ascii=True)) + 1
            if history_budget <= 0:
                break
            changes.append(change)
        payload = {
            "version": HISTORY_VERSION, "nodes": nodes, "scopes": self.scopes,
            "changes": list(reversed(changes)), "redaction_salt": self.redaction_salt,
        }
        remaining -= len(json.dumps(payload, ensure_ascii=True))
        for key, node in self.nodes.items():
            size = len(json.dumps({key: node}, ensure_ascii=True))
            if size > remaining:
                continue
            nodes[key] = node
            remaining -= size
        return payload
