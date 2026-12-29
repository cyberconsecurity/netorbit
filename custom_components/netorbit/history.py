"""Bounded, local snapshots and topology changes. No collector configuration is stored."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
from math import isfinite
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
MAX_BASELINE_BYTES = MAX_STORAGE_BYTES // 4
# Home Assistant adds a version and storage key around the payload.
_STORE_ENVELOPE_BYTES = 256
# Learned forwarding and neighbor tables age entries out on their own schedule, so
# an entry that leaves the table is not evidence that the endpoint left.
_LEARNED_RECORDS = ("ip_reachability", "mac_reachability")
_MONITORING_RECORDS = ("monitoring_event", "monitoring_problem")
_SNAPSHOT_COUNTS = ("nodes", "interfaces", "collections", "topology", "capture", "reachability", "other")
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
    if type(value) is float:
        return value if isfinite(value) else None
    return value if value is None or type(value) in (int, bool) else None


class AtlasStorageEncoder(json.JSONEncoder):
    """Keep Atlas JSON unindented so the journal's compact budget also fits on disk."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**{**kwargs, "indent": None, "ensure_ascii": True})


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
        fields = base
    else:
        fields = [*base, row.get("local_port"), row.get("remote_device"), row.get("remote_interface"),
                  *(context.get(k) for k in ("fdb_id", "vlan_id", "subnet", "event_id", "item_id", "observed_direction", "record_id")),
                  *([context.get("vdom"), context.get("vrf"), context.get("route_id")] if kind in ("route", "vpn_tunnel") else [])]
    try:
        return json.dumps(fields, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return json.dumps(_clean(fields), sort_keys=True, separators=(",", ":"))


def _by_owner(entries):
    """Give each owner one turn before any owner gets another."""
    owners = deque(iter(entries[key]) for key in sorted(entries))
    while owners:
        rows = owners.popleft()
        if (row := next(rows, None)) is not None:
            yield row
            owners.append(rows)


def _ranked_evidence(nodes, *, normalize=False):
    """Rank evidence by priority, then fairly by the device it describes."""
    capture_items = {
        row["context"]["source_item_id"] for node in nodes.values() for row in node.get("evidence") or ()
        if isinstance((row.get("context") or {}).get("source_item_id"), str)
        and row["context"].get("stage") != "interface_counters"
    }
    groups = ("topology", "capture", "other", "reachability", "other", "other")
    ranked = [defaultdict(list) for _ in groups]
    for owner, node in nodes.items():
        for row in node.get("evidence") or ():
            if normalize:
                row = _clean(row)
            kind = row.get("relationship_type")
            item = (row.get("context") or {}).get("item_id")
            if kind in ("application_ingestion", "capture_telemetry") or (
                    kind == "monitoring_metric" and isinstance(item, str) and item in capture_items):
                priority = 1
            elif (kind == "monitoring_problem" and (not (row.get("context") or {}).get("suppressed")
                                                     or (row.get("context") or {}).get("category") == "security_control")
                  or kind == "monitoring_metric" and (row.get("context") or {}).get("usage")):
                priority = 2  # What is failing or full comes before a long list of counters and learned addresses.
            elif kind in _LEARNED_RECORDS:
                priority = 3
            elif kind in _MONITORING_RECORDS:
                priority = 5
            elif kind in ("monitoring_metric", "interface_counters", "security_detection"):
                priority = 4
            else:
                priority = 0
            device = row.get("local_device")
            text = json.dumps(row, sort_keys=True)
            order = (row.get("freshness") != "current", _row_id(row), owner, text)
            ranked[priority][device if isinstance(device, str) and device else owner].append(
                (order, (groups[priority], owner, row, len(text) + 2)),
            )
    for owners in ranked:
        for rows in owners.values():
            rows.sort(key=lambda entry: entry[0])
        yield from (entry for _, entry in _by_owner(owners))


def _ordered_interfaces(interfaces):
    return sorted((_clean(row) for row in interfaces), key=lambda row: (str(row.get("id")), json.dumps(row, sort_keys=True)))[:512]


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


def _device_fact(identity: dict) -> dict:
    """Presence stays in the live sensor and recorder, outside topology history."""
    return {key: value for key, value in identity.items() if key != "status"}


def _same_fact(before: dict | None, after: dict | None, category: str) -> bool:
    if before is None or after is None or category != "device":
        return before == after
    return {
        key: value.casefold() if key == "name" and isinstance(value, str) else value for key, value in before.items()
    } == {
        key: value.casefold() if key == "name" and isinstance(value, str) else value for key, value in after.items()
    }


def _facts(nodes: dict[str, dict]) -> dict[tuple[str, str, str], tuple[dict, str | None, bool]]:
    """Each journaled fact, with the source that reported it."""
    facts = {}
    for key, node in nodes.items():
        facts["device", key, key] = _device_fact(node["identity"]), None, True
        for iface in node.get("interfaces") or ():
            ident = iface.get("id")
            if ident:
                source = iface.get("source")
                facts["interface", key, json.dumps([source, ident], separators=(",", ":"))] = {
                    field: iface.get(field) for field in (
                        "name", "alias", "description", "if_index", "admin_status", "oper_status",
                        "speed_mbps", "duplex", "bridge_ports",
                    )
                }, source, iface.get("freshness") not in ("stale", "unknown")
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
            facts[category, key, _row_id(row)] = (
                _related(collection_scope(row)), row.get("source"), row.get("freshness") not in ("stale", "unknown"),
            )
    return facts


def _authority(collections: Any) -> dict[str, dict]:
    return {
        source: {"status": state.get("status"), "last_success_at": state.get("last_success_at"),
                 "complete": state.get("complete") is True or state.get("status") == "success"}
        for source, state in (collections or {}).items() if isinstance(source, str) and isinstance(state, dict)
    }


@dataclass
class AtlasHistory:
    nodes: dict[str, dict] = field(default_factory=dict)
    scopes: dict[str, str] = field(default_factory=dict)
    changes: list[dict] = field(default_factory=list)
    redaction_salt: str = field(default_factory=lambda: token_hex(32), repr=False)
    # The journal compares against the last confirmed facts, kept apart from the bounded
    # evidence snapshot so storage limits and unreported sources never read as removals.
    # None means no confirmed baseline yet: the next recorded poll establishes one.
    facts: dict[tuple[str, str, str], dict] | None = None
    # Collection results behind each device's confirmed facts.
    sources: dict[str, dict[str, dict]] = field(default_factory=dict)
    # Devices whose confirmed facts did not fit in storage. Their next poll re-establishes them.
    unknown: dict[str, set[str]] = field(default_factory=dict)
    omissions: dict[str, int] | None = None
    previous_omissions: dict[str, int] = field(default_factory=dict)
    _snapshot_rows: list[tuple[str, str, dict, int]] | None = field(default=None, init=False, repr=False)

    def retention_report(self, omissions: dict[str, int]) -> dict:
        return {"status": "partial" if any(omissions.values()) else "complete", "omitted": dict(omissions),
                "previous_omitted": dict(self.previous_omissions)}

    @classmethod
    def load(cls, payload: Any) -> AtlasHistory:
        if not isinstance(payload, dict) or payload.get("version") != HISTORY_VERSION:
            return cls()
        raw_nodes, scopes, changes = (payload.get(key) for key in ("nodes", "scopes", "changes"))
        nodes = {}
        remaining = MAX_EVIDENCE
        for key, node in list(raw_nodes.items())[:MAX_NODES] if isinstance(raw_nodes, dict) else ():
            if not isinstance(key, str) or not isinstance(node, dict) or not isinstance(node.get("identity"), dict):
                continue
            rows, interfaces, statuses = (node.get(k) for k in ("evidence", "interfaces", "collections"))
            clean = {
                "identity": _clean(node["identity"]),
                "interfaces": _ordered_interfaces(iface for iface in interfaces if isinstance(iface, dict))
                if isinstance(interfaces, list) else None,
                "collections": _clean({s: status for s, status in statuses.items() if isinstance(status, dict)})
                if isinstance(statuses, dict) else {},
            }
            # Evidence has its own global row cap. The generic nested-list cap would
            # silently lose records on restart for a shared owner with over 512 rows.
            clean["evidence"] = [_clean(row) for row in rows[:remaining] if isinstance(row, dict)
                                 and isinstance(row.get("context"), dict)] if isinstance(rows, list) else []
            remaining -= len(clean["evidence"])
            nodes[key] = clean
        salt = payload.get("redaction_salt")
        valid_salt = isinstance(salt, str) and len(salt) == 64 and all(char in "0123456789abcdef" for char in salt)
        facts, sources, unknown = None, {}, {}
        stored = payload.get("baseline")
        # A store written before the baseline existed holds only the bounded snapshot,
        # which may omit evidence that is still present. Start a fresh baseline instead.
        if isinstance(stored, dict) and isinstance(stored.get("facts"), list):
            facts = {}
            for item in stored["facts"]:
                if (isinstance(item, list) and len(item) == 6 and all(isinstance(part, str) for part in item[:3])
                        and isinstance(item[4], dict) and (item[3] is None or isinstance(item[3], str))):
                    value = _device_fact(item[4]) if item[0] == "device" else item[4]
                    facts[tuple(item[:3])] = {"value": _clean(value), "source": item[3], "seen": item[5]}
            raw_sources = stored.get("sources")
            sources = {owner: _authority(states) for owner, states in raw_sources.items()
                       if isinstance(owner, str) and isinstance(states, dict)} if isinstance(raw_sources, dict) else {}
            raw_unknown = stored.get("unknown")
            if isinstance(raw_unknown, dict):
                unknown = {owner: {s for s in pending if isinstance(s, str)}
                           for owner, pending in list(raw_unknown.items())[:MAX_NODES] if isinstance(pending, list)}
            elif isinstance(raw_unknown, list):
                unknown = {owner: set() for owner in raw_unknown[:MAX_NODES] if isinstance(owner, str)}
        def counts(raw):
            return {name: count for name in _SNAPSHOT_COUNTS if type(count := raw.get(name)) is int and count > 0} if isinstance(raw, dict) else {}

        report = payload.get("snapshot_retention")
        omissions = counts(report.get("omitted")) if isinstance(report, dict) else None
        previous = counts(report.get("previous_omitted")) if isinstance(report, dict) else {}
        return cls(
            nodes,
            _clean(scopes) if isinstance(scopes, dict) else {},
            [_clean(change) for change in changes[-MAX_CHANGES:] if isinstance(change, dict)] if isinstance(changes, list) else [],
            salt if valid_salt else token_hex(32),
            facts, sources, unknown, omissions, previous,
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
                if "fortinet" in applicable and (switch_counters := staged.get("fortiswitch_status")):
                    _retain_switch_counters(evidence, switch_counters, oldest)
                ids = None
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
                    if candidates := staged.get(source):
                        if ids is None:
                            ids = {_row_id(row) for row in evidence}
                        for row in candidates:
                            if _row_id(row) not in ids and (
                                row.get("observed_at") is None or _valid_stamp(row["observed_at"], oldest)
                            ):
                                evidence.append(collection_scope({**row, "freshness": "stale"}))
            reconciled[key] = {
                "identity": node["identity"], "evidence": evidence or None,
                "interfaces": interfaces, "collections": collections or None,
            }
        self.changes = [row for row in self.changes if _valid_stamp(row.get("observed_at"), oldest)]
        if record_changes:
            saved, omitted, ranked = self._bounded(reconciled, shared)
            self._journal({key: current[key] for key in saved}, shared, now, oldest)
            if self._snapshot_rows is None and self.omissions is not None:
                # A restart can only carry forward the rows present in the loaded checkpoint.
                self.previous_omissions = self.omissions
            self.nodes, self.omissions, self._snapshot_rows = saved, omitted, ranked
            self.scopes = scopes
        self.changes = self.changes[-MAX_CHANGES:]
        return reconciled

    def _journal(self, current: dict[str, dict], shared: str, now: datetime, oldest: datetime) -> None:
        """Record what changed since the last confirmed facts.

        A fact is confirmed only by a source that reported. While a source that reported
        before is stale, failed or not yet polled, its facts keep their confirmed value and
        nothing is recorded for them. Interface names come from inventory sources, so an
        interrupted inventory holds every fact that names that device's interfaces.
        """
        stamp = now.isoformat()
        facts = {key: (_clean(value), source, fresh) for key, (value, source, fresh) in _facts(current).items()}
        statuses = {key: _authority(node.get("collections")) for key, node in current.items()}
        previous = self.facts or {}

        def state(collections: dict, owner: str, source: str | None) -> dict:
            return collections.get(owner, {}).get(source) or collections.get(shared, {}).get(source) or {}

        def interrupted(owner: str, source: str | None) -> bool:
            prior = state(self.sources, owner, source)
            return state(statuses, owner, source).get("status") not in ("success", "partial") and bool(
                prior or state(statuses, owner, source))

        inventory: dict[str, set] = defaultdict(set)
        for (category, owner, _), entry in previous.items():
            if category == "interface":
                inventory[owner].add(entry["source"])
        renamed = {owner for owner, sources in inventory.items() if owner in current
                   and any(interrupted(owner, source) for source in sources)}
        pending_owners = {}
        for owner, pending in self.unknown.items():
            if owner in current and (remaining := {s for s in pending if state(statuses, owner, s).get("status") != "success"}):
                pending_owners[owner] = remaining
        unstable_interfaces = renamed | pending_owners.keys()

        def held(category: str, owner: str, value: dict | None, source: str | None) -> bool:
            if category == "device" or value is None:
                return False
            if interrupted(owner, source):
                return True
            return bool(unstable_interfaces & {owner, value.get("local_device"), value.get("remote_device")})

        confirmed = {}
        for key in sorted(previous.keys() | facts.keys()):
            entry = previous.get(key)
            value, source, fresh = facts.get(key, (None, None, True))
            category, owner, _ = key
            before = entry["value"] if entry else None
            if not fresh or held(category, owner, before, entry and entry["source"]) or held(category, owner, value, source):
                if entry and _valid_stamp(entry.get("seen"), oldest):
                    confirmed[key] = entry
                continue
            if value is None:
                # Neither an aged-out table entry nor a partial page confirms a removal. The
                # fact is kept until it is older than retention, then dropped unrecorded.
                report = state(statuses, owner, entry["source"])
                if before.get("relationship_type") in _LEARNED_RECORDS or report.get("status") == "partial":
                    if _valid_stamp(entry.get("seen"), oldest):
                        confirmed[key] = entry
                    continue
            else:
                confirmed[key] = {"value": value, "source": source, "seen": stamp}
            # A newly reporting source may be discovering old facts a page at a time.
            is_first_page = (entry is None and state(statuses, owner, source)
                             and not state(self.sources, owner, source).get("complete"))
            references = {owner}
            for fact in (before, value):
                if fact and category != "device":
                    references.update((fact.get("local_device"), fact.get("remote_device")))
            rebaselining = bool(self.unknown.keys() & references) and (category != "device" or entry is None)
            if (self.facts is not None and not _same_fact(before, value, category)
                    and not is_first_page and not rebaselining):
                self.changes.append({
                    "category": category, "owner": owner, "observed_at": stamp,
                    "action": "changed" if entry and value is not None else "added" if value is not None else "removed",
                    "before": before, "after": value,
                })
        self.facts = confirmed
        self.unknown = pending_owners
        for owner, known in self.sources.items():
            if owner not in current:
                continue
            active = statuses[owner]
            for source, prior in known.items():
                if source in active:
                    active[source]["complete"] |= prior["complete"]
                    active[source]["last_success_at"] = active[source]["last_success_at"] or prior["last_success_at"]
                elif _valid_stamp(prior.get("last_success_at"), oldest):
                    active[source] = prior
        self.sources = statuses

    @staticmethod
    def _bounded(current: dict[str, dict], shared: str) -> tuple[dict[str, dict], dict[str, int], list]:
        # Keep the shared evidence owner even when the inventory exceeds the node cap.
        owners = sorted(current, key=lambda key: (key != shared, current[key]["identity"]["kind"] != "hub", key))
        saved = {}
        for key in owners[:MAX_NODES]:
            node = current[key]
            interfaces = node.get("interfaces")
            saved[key] = {"identity": _clean(node["identity"]), "collections": _clean(node.get("collections")), "evidence": [],
                          "interfaces": _ordered_interfaces(interfaces) if interfaces is not None else None}
        omitted = Counter(nodes=len(current) - len(saved))
        for key, node in current.items():
            omitted["interfaces"] += len(node.get("interfaces") or ()) - len(saved.get(key, {}).get("interfaces") or ())
            if key not in saved:
                omitted["collections"] += len(node.get("collections") or {})
        ranked = []
        for entry in _ranked_evidence(current, normalize=True):
            group, owner, row, _ = entry
            if owner in saved and len(ranked) < MAX_EVIDENCE:
                saved[owner]["evidence"].append(row)
                ranked.append(entry)
            else:
                omitted[group] += 1
        return saved, {key: omitted[key] for key in _SNAPSHOT_COUNTS if omitted[key]}, ranked

    def payload(self) -> dict:
        nodes = {}
        changes = []
        history_budget = MAX_STORAGE_BYTES // 8
        for change in reversed(self.changes[-MAX_CHANGES:]):
            history_budget -= len(json.dumps(change, ensure_ascii=True)) + 1
            if history_budget <= 0:
                break
            changes.append(change)
        payload = {
            "version": HISTORY_VERSION, "nodes": nodes, "scopes": dict(self.scopes),
            "changes": list(reversed(changes)), "redaction_salt": self.redaction_salt,
        }
        if self.facts is not None:
            owned: dict[str, list] = defaultdict(list)
            for (category, owner, ident), entry in self.facts.items():
                owned[owner].append([category, owner, ident, entry["source"], entry["value"], entry["seen"]])
            known_sources = {source for sources in self.sources.values() for source in sources}
            owners = sorted(owned.keys() | self.sources.keys() | self.unknown.keys())
            unknown = {
                owner: sorted(self.unknown.get(owner, {
                    row[3] for row in owned.get(owner, ()) if row[3] in known_sources
                })) for owner in owners
            }
            stored: dict[str, Any] = {"facts": [], "sources": {}, "unknown": unknown}
            budget = min(MAX_BASELINE_BYTES, MAX_STORAGE_BYTES // 4) - len(json.dumps(stored, ensure_ascii=True))
            # Reserve the omission markers first. If they cannot fit, a cold baseline is
            # safer than interpreting the missing sources as a complete snapshot.
            if budget >= 0 and len(owners) <= MAX_NODES:
                for owner in owners:
                    if owner in self.unknown:
                        continue
                    facts, sources = owned.get(owner, []), self.sources.get(owner, {})
                    size = len(json.dumps(facts, ensure_ascii=True)) + len(json.dumps({owner: sources}, ensure_ascii=True))
                    if size > budget:
                        continue
                    budget -= size
                    del unknown[owner]
                    stored["facts"].extend(facts)
                    if sources:
                        stored["sources"][owner] = sources
                payload["baseline"] = stored
        self._pack_snapshot(payload)
        return payload

    def _pack_snapshot(self, payload: dict) -> None:
        nodes = payload["nodes"]
        ranked = self._snapshot_rows if self._snapshot_rows is not None else list(_ranked_evidence(self.nodes))
        omitted = Counter(self.omissions or {})
        # Reserve room to report even total omission without exceeding the budget.
        upper = omitted + Counter(group for group, _, _, _ in ranked) + Counter(
            nodes=len(self.nodes), interfaces=sum(len(n.get("interfaces") or ()) for n in self.nodes.values()),
            collections=sum(len(n.get("collections") or {}) for n in self.nodes.values()),
        )
        payload["snapshot_retention"] = {**self.retention_report(upper), "status": "complete"}
        remaining = MAX_STORAGE_BYTES - _STORE_ENVELOPE_BYTES - len(json.dumps(payload))

        def fits(size):
            nonlocal remaining
            if size > remaining:
                return False
            remaining -= size
            return True

        for key, node in self.nodes.items():
            shell = {"identity": node["identity"], "interfaces": [] if node.get("interfaces") is not None else None,
                     "collections": {} if node.get("collections") is not None else None, "evidence": []}
            if fits(len(json.dumps({key: shell}))):
                nodes[key] = shell
            else:
                omitted["nodes"] += 1
        collections = {key: [(key, source, status) for source, status in sorted((node.get("collections") or {}).items())]
                       for key, node in self.nodes.items()}
        for key, source, collection in _by_owner(collections):
            if key in nodes and fits(len(json.dumps({source: collection}))):
                nodes[key]["collections"][source] = collection
            else:
                omitted["collections"] += 1

        def store_evidence(rows):
            for group, key, row, size in rows:
                if key in nodes and fits(size):
                    nodes[key]["evidence"].append(row)
                else:
                    omitted[group] += 1

        store_evidence(entry for entry in ranked if entry[0] in ("topology", "capture"))
        interfaces = {key: [(key, interface) for interface in node.get("interfaces") or ()] for key, node in self.nodes.items()}
        for key, interface in _by_owner(interfaces):
            if key in nodes and fits(len(json.dumps(interface)) + 2):
                nodes[key]["interfaces"].append(interface)
            else:
                omitted["interfaces"] += 1
        store_evidence(entry for entry in ranked if entry[0] in ("reachability", "other"))
        payload["snapshot_retention"] = self.retention_report({key: omitted[key] for key in _SNAPSHOT_COUNTS if omitted[key]})
