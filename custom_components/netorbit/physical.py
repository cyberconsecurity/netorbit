"""Resolve operator-supplied physical endpoint references without guessing."""

from collections import defaultdict
from ipaddress import ip_address
from typing import Any

from .snmp import parse_mac


def identity(value: str) -> str:
    value = value.strip().casefold().rstrip(".")
    try:
        return str(ip_address(value))
    except ValueError:
        return parse_mac(value) or value


class PhysicalEndpoints:
    """Canonical device keys and interface names, including reported index namespaces."""

    def __init__(self, entries: dict[str, dict[str, Any]]) -> None:
        self.entries = entries
        self.aliases: dict[str, set[str]] = defaultdict(set)
        for key, entry in entries.items():
            for name in entry.get("aliases", ()):
                if name:
                    self.aliases[identity(name)].add(key)

    def device(self, reference: str) -> tuple[str, str]:
        if reference in self.entries:
            return reference, "resolved"
        candidates = self.aliases.get(identity(reference), ())
        if len(candidates) == 1:
            return next(iter(candidates)), "resolved"
        return reference, "ambiguous" if candidates else "unresolved"

    def interface(self, key: str, reference: str | int | None) -> tuple[str | int | None, str]:
        if reference is None:
            return None, "unspecified"
        inventory = self.entries.get(key, {}).get("interfaces", ())
        ref = str(reference).strip().casefold()
        network_names = [row for row in inventory if row.get("name") is not None]
        exact = [row for row in network_names if str(row["name"]).casefold() == ref]
        if exact:
            return self._select(inventory, exact, reference)
        matches = []
        for row in inventory:
            candidates = [row.get("id")]
            if row.get("if_index") is not None:
                candidates.append(f"if-index:{row['if_index']}")
            for port in row.get("bridge_ports") or ():
                candidates.extend((str(port), f"bridge-port:{port}"))
            if row.get("port") is not None:
                candidates.append(str(row["port"]))
            if row.get("name"):
                candidates.append(f"if-name:{row['name']}")
            if ref in {str(item).casefold() for item in candidates if item is not None}:
                matches.append(row)
        if not matches:
            matches = [row for row in inventory if row.get("alias") and row["alias"].casefold() == ref]
        return self._select(inventory, matches, reference)

    @staticmethod
    def _select(inventory, matches, reference):
        if len(matches) != 1:
            return reference, "ambiguous" if matches else "unresolved"
        row = matches[0]
        name = row.get("name")
        if name is not None and sum(
            other.get("name") is not None and str(other["name"]).casefold() == str(name).casefold()
            for other in inventory
        ) == 1:
            return name, "resolved"
        if row.get("if_index") is not None:
            return f"if-index:{row['if_index']}", "resolved"
        return reference, "unresolved"
