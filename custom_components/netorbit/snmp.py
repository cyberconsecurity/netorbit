"""Read-only SNMP helpers: identify switches and read their MAC address tables."""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, field, replace
import logging
import re
from time import monotonic
from typing import Any

_LOGGER = logging.getLogger(__name__)

OID_SYS_DESCR = "1.3.6.1.2.1.1.1.0"
OID_SYS_NAME = "1.3.6.1.2.1.1.5.0"
OID_SYS_OBJECT_ID = "1.3.6.1.2.1.1.2.0"
OID_BRIDGE_PORTS = "1.3.6.1.2.1.17.1.2.0"  # dot1dBaseNumPorts
OID_Q_FDB_PORT = "1.3.6.1.2.1.17.7.1.2.2.1.2"  # dot1qTpFdbPort.<fdb id>.<mac>
OID_VLAN_FDB_ID = "1.3.6.1.2.1.17.7.1.4.2.1.3"  # dot1qVlanFdbId.<time mark>.<VLAN index>, RFC 4363
OID_FDB_PORT = "1.3.6.1.2.1.17.4.3.1.2"  # dot1dTpFdbPort.<mac>
# Per-port details, so the card can draw a switch's ports. All read-only.
OID_BASE_PORT_IFINDEX = "1.3.6.1.2.1.17.1.4.1.2"  # dot1dBasePortIfIndex.<bridge port> = ifIndex
OID_IF_NAME = "1.3.6.1.2.1.31.1.1.1.1"  # ifName.<ifIndex>
OID_IF_ALIAS = "1.3.6.1.2.1.31.1.1.1.18"  # ifAlias.<ifIndex> (the port description set on the switch)
OID_IF_HIGH_SPEED = "1.3.6.1.2.1.31.1.1.1.15"  # ifHighSpeed.<ifIndex>, Mb/s
OID_IF_SPEED = "1.3.6.1.2.1.2.2.1.5"  # ifSpeed.<ifIndex>, b/s (older switches without ifHighSpeed)
OID_IF_OPER_STATUS = "1.3.6.1.2.1.2.2.1.8"  # ifOperStatus.<ifIndex>: 1 up, 2 down, ...
OID_IF_ADMIN_STATUS = "1.3.6.1.2.1.2.2.1.7"
OID_IF_DESCR = "1.3.6.1.2.1.2.2.1.2"
OID_IF_TYPE = "1.3.6.1.2.1.2.2.1.3"
OID_IF_DUPLEX = "1.3.6.1.2.1.10.7.2.1.19"
OID_IF_HC_IN_OCTETS = "1.3.6.1.2.1.31.1.1.1.6"
OID_IF_HC_OUT_OCTETS = "1.3.6.1.2.1.31.1.1.1.10"
OID_IF_COUNTER_DISCONTINUITY = "1.3.6.1.2.1.31.1.1.1.19"
OID_SYS_UPTIME = "1.3.6.1.2.1.1.3"
OID_AGG_PORT_ATTACHED_ID = "1.2.840.10006.300.43.1.2.1.1.13"
OID_LLDP_LOC_SUBTYPE = "1.0.8802.1.1.2.1.3.7.1.2"
OID_LLDP_LOC_ID = "1.0.8802.1.1.2.1.3.7.1.3"
OID_LLDP_REM_CHASSIS_SUBTYPE = "1.0.8802.1.1.2.1.4.1.1.4"
OID_LLDP_REM_CHASSIS_ID = "1.0.8802.1.1.2.1.4.1.1.5"
OID_LLDP_REM_PORT_SUBTYPE = "1.0.8802.1.1.2.1.4.1.1.6"
OID_LLDP_REM_PORT_ID = "1.0.8802.1.1.2.1.4.1.1.7"
OID_LLDP_REM_NAME = "1.0.8802.1.1.2.1.4.1.1.9"
MAX_PORTS = 256

# Grandstream GWN access points list their Wi-Fi clients in GRANDSTREAM-GWN-MIB (gwnClientTable).
GRANDSTREAM_OID_PREFIX = "1.3.6.1.4.1.42397"
OID_GWN_CLIENT_MAC = "1.3.6.1.4.1.42397.1.1.3.3.1.1"  # gwnClientMACAddress, also the table index
OID_GWN_CLIENT_IP = "1.3.6.1.4.1.42397.1.1.3.3.1.2"  # gwnClientIPAddress, same index

_ENTERPRISES_NAME = "SNMPv2-SMI::enterprises."

PROBE_TIMEOUT = 1.0
WALK_TIMEOUT = 2.0
WALK_DEADLINE = 15.0  # a whole client table walk; WALK_TIMEOUT only bounds one request
MAX_TABLE = 4096


@dataclass
class ProbeResult:
    """What a host told us over SNMP."""

    descr: str | None
    name: str | None
    bridge: bool
    object_id: str | None = None  # sysObjectID, e.g. 1.3.6.1.4.1.42397... for Grandstream


@dataclass
class PortInfo:
    """One switch port as the switch describes it."""

    name: str | None = None
    alias: str | None = None
    speed: int | None = None  # Mb/s, only while the link is up
    up: bool | None = None
    if_index: int | None = None  # only when dot1dBasePortIfIndex supplies the mapping


@dataclass(frozen=True)
class InterfaceInfo:
    """An IF-MIB interface keyed by ifIndex within a collection."""

    name: str | None = None
    alias: str | None = None
    description: str | None = None
    if_type: int | None = None
    admin_status: int | None = None
    oper_status: int | None = None
    duplex: str | None = None
    speed_mbps: int | None = None
    rx_octets: int | None = None
    tx_octets: int | None = None
    counter_discontinuity_ticks: int | None = None


@dataclass
class InterfaceInventory:
    interfaces: dict[int, InterfaceInfo] = field(default_factory=dict)
    bridge_ports: dict[int, int] = field(default_factory=dict)
    aggregates: dict[int, int] | None = None  # member ifIndex -> attached aggregate ifIndex
    uptime_ticks: int | None = None
    sampled_at: float | None = None
    traffic: dict[int, dict[str, float]] = field(default_factory=dict)

    def interface_ids(self) -> dict[int, str]:
        counts = Counter(info.name for info in self.interfaces.values() if info.name)
        return {
            index: f"if-name:{info.name}" if counts[info.name] == 1 else f"if-index:{index}"
            for index, info in self.interfaces.items()
        }

    def legacy_ports(self) -> dict[int, PortInfo]:
        return build_port_info(
            self.bridge_ports,
            {index: info.name for index, info in self.interfaces.items()},
            {index: info.alias for index, info in self.interfaces.items()},
            {index: info.speed_mbps for index, info in self.interfaces.items()},
            {},
            {index: info.oper_status for index, info in self.interfaces.items() if info.oper_status is not None},
        ) or {}

    def with_traffic(self, previous: InterfaceInventory | None) -> InterfaceInventory:
        if previous is None or self.sampled_at is None or previous.sampled_at is None:
            return self
        if self.uptime_ticks is None or previous.uptime_ticks is None:
            return self
        elapsed = self.sampled_at - previous.sampled_at
        uptime_delta = (self.uptime_ticks - previous.uptime_ticks) / 100
        if elapsed <= 0 or uptime_delta <= 0 or abs(uptime_delta - elapsed) > max(2, elapsed * 0.05):
            return self
        traffic = {}
        for index in self.interfaces.keys() & previous.interfaces.keys():
            rates = _traffic_rates(previous.interfaces[index], self.interfaces[index], uptime_delta)
            if rates:
                traffic[index] = rates
        return replace(self, traffic=traffic)


def _traffic_rates(previous: InterfaceInfo, current: InterfaceInfo, seconds: float) -> dict[str, float]:
    identity = (current.name, current.description, current.if_type)
    if (
        not (current.name or current.description)
        or identity != (previous.name, previous.description, previous.if_type)
        or previous.oper_status != 1 or current.oper_status != 1
        or current.counter_discontinuity_ticks is None
        or current.counter_discontinuity_ticks != previous.counter_discontinuity_ticks
    ):
        return {}
    speed_bps = current.speed_mbps * 1_000_000 if current.speed_mbps and current.speed_mbps == previous.speed_mbps else None
    rates = {}
    for direction in ("rx", "tx"):
        field = f"{direction}_octets"
        before, after = getattr(previous, field), getattr(current, field)
        if before is None or after is None or before > after:
            continue
        bps = (after - before) * 8 / seconds
        if speed_bps and bps > speed_bps:
            continue
        rates[f"{direction}_bps"] = round(bps, 1)
        if speed_bps:
            rates[f"{direction}_utilization_pct"] = round(100 * bps / speed_bps, 2)
    return rates


@dataclass(frozen=True)
class LldpNeighbor:
    time_mark: int
    local_port_number: int
    remote_index: int
    local_id: str | None
    local_subtype: int | None
    chassis_id: str | None
    chassis_subtype: int | None
    remote_id: str | None
    remote_subtype: int | None
    system_name: str | None


@dataclass(frozen=True)
class FdbObservation:
    mac: str
    port: int
    fdb_id: int | None = None


@dataclass
class ForwardingTable:
    observations: list[FdbObservation]
    qbridge: bool = False
    vlan_indices: dict[int, list[int]] = field(default_factory=dict)  # FDB ID -> VLAN indices

    def legacy_table(self) -> dict[str, int]:
        """Keep the same last-row selection for the layout."""
        return {row.mac: row.port for row in self.observations}


def build_port_info(
    to_if: dict[int, Any],
    names: dict[int, Any],
    aliases: dict[int, Any],
    high: dict[int, Any],
    low: dict[int, Any],
    oper: dict[int, Any],
) -> dict[int, PortInfo] | None:
    """Join the interface columns onto bridge ports. Pure, so it can be tested without a switch.

    to_if maps bridge port -> ifIndex. Without it bridge port n is taken to be interface n, and only
    interfaces with a link state are kept (that leaves out VLAN and loopback interfaces on most switches).
    """
    if to_if:
        ports = {int(p): int(i) for p, i in to_if.items() if isinstance(i, int) and i > 0}
    else:
        ports = {i: i for i in oper}
    if not ports:
        return None
    out: dict[int, PortInfo] = {}
    for port, ifx in sorted(ports.items())[:MAX_PORTS]:
        state = oper.get(ifx)
        up = None if not isinstance(state, int) else state == 1
        speed = _speed_mbps(high.get(ifx), low.get(ifx))
        name = names.get(ifx)
        alias = aliases.get(ifx)
        out[port] = PortInfo(
            name=str(name).strip()[:32] or None if name else None,
            alias=str(alias).strip()[:64] or None if alias else None,
            speed=speed if up is not False and speed else None,
            up=up,
            if_index=ifx if to_if else None,
        )
    return out


def _speed_mbps(high: object, low: object) -> int | None:
    if isinstance(high, int) and high > 0:
        return high
    # Saturation means the speed cannot be represented in ifSpeed.
    return low // 1_000_000 or None if isinstance(low, int) and 0 < low < 4_294_967_295 else None


def _text(value: Any, limit: int = 255) -> str | None:
    if hasattr(value, "asOctets"):
        value = bytes(value.asOctets())
    if isinstance(value, bytes):
        try:
            decoded = value.decode("utf-8")
            value = decoded if not decoded or decoded.isprintable() else "0x" + value.hex()
        except UnicodeDecodeError:
            value = "0x" + value.hex()
    return (value.strip()[:limit] or None) if isinstance(value, str) else None


def _identifier(value: Any, subtype: int | None, mac_subtype: int) -> str | None:
    if subtype == mac_subtype:
        return parse_mac(value) or _text(value)
    return _text(value)


def is_grandstream(object_id: str | None, descr: str | None = None) -> bool:
    """True for a Grandstream device, by its sysObjectID or, failing that, its description."""
    oid = (object_id or "").strip().lstrip(".")
    if oid.startswith(_ENTERPRISES_NAME):
        # pysnmp prints known prefixes by name: SNMPv2-SMI::enterprises.42397.1.1
        oid = "1.3.6.1.4.1." + oid[len(_ENTERPRISES_NAME) :]
    if oid == GRANDSTREAM_OID_PREFIX or oid.startswith(GRANDSTREAM_OID_PREFIX + "."):
        return True
    return "grandstream" in (descr or "").lower()


_HEX_MAC = re.compile(r"^[0-9a-f]{12}$")


def parse_mac(value: Any) -> str | None:
    """A MAC as colon separated lowercase hex from raw bytes (6 octets) or from text in
    colon, dash or bare hex, optionally with a 0x prefix."""
    if value is None:
        return None
    raw: bytes | None = None
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    elif hasattr(value, "asOctets"):
        try:
            raw = bytes(value.asOctets())
        except Exception:  # noqa: BLE001
            return None
    elif isinstance(value, str):
        text = value.strip().lower()
        if not text.isascii():
            return None
        return _mac_from_text(text)
    if raw is None:
        return None
    if len(raw) == 6:
        return ":".join(f"{b:02x}" for b in raw)
    try:
        text = raw.decode("ascii").strip().lower()
    except UnicodeDecodeError:
        return None
    return _mac_from_text(text)


def _mac_from_text(text: str) -> str | None:
    """A MAC from lowercase ASCII text in colon, dash, dot or bare hex form."""
    if text.startswith("0x"):
        text = text[2:]
    text = re.sub(r"[\s:.\-]", "", text)
    if _HEX_MAC.match(text):
        return ":".join(text[i : i + 2] for i in range(0, 12, 2))
    return None


class SnmpClient:
    """Thin wrapper so the rest of NetOrbit never touches pysnmp directly."""

    def __init__(self, hass) -> None:
        self.hass = hass
        self._engine = None
        self._mod: Any = None
        self._lock = asyncio.Lock()

    async def _ensure(self) -> bool:
        async with self._lock:
            if self._engine is not None:
                return True
            try:
                self._mod, self._engine = await self.hass.async_add_executor_job(_load)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("SNMP unavailable: %s", err)
                return False
            return True

    async def _target(self, host: str, timeout: float):
        return await self._mod.UdpTransportTarget.create((host, 161), timeout=timeout, retries=0)

    async def probe(self, host: str, community: str) -> ProbeResult | None:
        """Ask a host what it is. None when it does not answer with this community."""
        if not await self._ensure():
            return None
        m = self._mod
        try:
            target = await self._target(host, PROBE_TIMEOUT)
            err_ind, err_stat, _idx, binds = await m.get_cmd(
                self._engine, m.CommunityData(community, mpModel=1), target, m.ContextData(),
                m.ObjectType(m.ObjectIdentity(OID_SYS_DESCR)),
                m.ObjectType(m.ObjectIdentity(OID_SYS_NAME)),
                m.ObjectType(m.ObjectIdentity(OID_BRIDGE_PORTS)),
                m.ObjectType(m.ObjectIdentity(OID_SYS_OBJECT_ID)),
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("SNMP probe of %s failed: %s", host, err)
            return None
        if err_ind or err_stat:
            return None
        values = [_value(v) for _n, v in binds]
        descr, name, ports, _ = (values + [None, None, None, None])[:4]
        # pysnmp prints a sysObjectID under a known prefix by name, so take the numbers from it.
        object_id = _oid_text(binds[3][1]) if len(binds) > 3 else None
        bridge = isinstance(ports, int) and ports > 0
        return ProbeResult(
            descr=str(descr) if descr else None, name=str(name) if name else None, bridge=bridge,
            object_id=object_id or None,
        )

    async def mac_table(self, host: str, community: str) -> dict[str, int] | None:
        """{mac: port} from the switch's forwarding table, or None when unreadable."""
        table = await self.forwarding_table(host, community)
        return table.legacy_table() if table is not None else None

    async def forwarding_table(
        self, host: str, community: str, previous_qbridge: bool | None = None,
    ) -> ForwardingTable | None:
        """Keep the legacy MIB preference and retain all rows from the selected table."""
        if not await self._ensure():
            return None
        try:
            async with asyncio.timeout(WALK_DEADLINE):
                rows = await self._walk_fdb(host, community, OID_Q_FDB_PORT)
        except TimeoutError:
            rows = None
        if rows:
            vlan_indices: dict[int, list[int]] = {}
            try:
                async with asyncio.timeout(WALK_DEADLINE):
                    mapping = await self._walk_indexed_column(host, community, OID_VLAN_FDB_ID, index_size=2)
            except TimeoutError:
                mapping = {}
            for (_, index), fdb_id in sorted((mapping or {}).items()):
                if isinstance(fdb_id, int):
                    indices = vlan_indices.setdefault(fdb_id, [])
                    if index not in indices:
                        indices.append(index)
            return ForwardingTable(rows, qbridge=True, vlan_indices=vlan_indices)
        if previous_qbridge and rows is None:
            return None
        try:
            async with asyncio.timeout(WALK_DEADLINE):
                fallback = await self._walk_fdb(host, community, OID_FDB_PORT)
        except TimeoutError:
            fallback = None
        if fallback is not None:
            return ForwardingTable(fallback)
        if rows is not None and previous_qbridge is not False:
            return ForwardingTable(rows, qbridge=True)
        return None

    async def port_info(self, host: str, community: str) -> dict[int, PortInfo] | None:
        """The switch's legacy port view."""
        inventory = await self.interface_inventory(host, community)
        return (inventory.legacy_ports() or None) if inventory is not None else None

    async def interface_inventory(self, host: str, community: str) -> InterfaceInventory | None:
        """Read IF-MIB and the bridge-port map as separate namespaces."""
        if not await self._ensure():
            return None
        oids = {
            "oper_status": OID_IF_OPER_STATUS, "name": OID_IF_NAME, "alias": OID_IF_ALIAS,
            "description": OID_IF_DESCR, "if_type": OID_IF_TYPE, "admin_status": OID_IF_ADMIN_STATUS,
            "duplex": OID_IF_DUPLEX, "high": OID_IF_HIGH_SPEED, "low": OID_IF_SPEED,
            "bridge": OID_BASE_PORT_IFINDEX,
            "rx_octets": OID_IF_HC_IN_OCTETS, "tx_octets": OID_IF_HC_OUT_OCTETS,
            "discontinuity": OID_IF_COUNTER_DISCONTINUITY, "aggregation": OID_AGG_PORT_ATTACHED_ID,
            "uptime": OID_SYS_UPTIME,
        }
        try:
            async with asyncio.timeout(WALK_DEADLINE):
                results = await asyncio.gather(*(
                    self._walk_indexed_column(host, community, oid, raw=field in ("name", "alias", "description"))
                    for field, oid in oids.items()
                ))
        except TimeoutError:
            return None
        columns = dict(zip(oids, results, strict=True))
        if columns["oper_status"] is None:
            return None
        bridge = {
            key[0]: val for key, val in (columns.pop("bridge") or {}).items()
            if key[0] > 0 and isinstance(val, int) and val > 0
        }
        aggregate_rows = columns.pop("aggregation")
        aggregates = None if aggregate_rows is None else {
            key[0]: val for key, val in aggregate_rows.items()
            if key[0] > 0 and isinstance(val, int) and val > 0 and key[0] != val
        }
        uptime = _unsigned((columns.pop("uptime") or {}).get((0,)), 32)
        indices = sorted({key[0] for col in columns.values() if col for key in col if key[0] > 0})
        interfaces = {}
        for index in indices[:MAX_PORTS]:
            row = {field: (col or {}).get((index,)) for field, col in columns.items()}
            interfaces[index] = InterfaceInfo(
                name=_text(row["name"]), alias=_text(row["alias"]), description=_text(row["description"]),
                if_type=_integer(row["if_type"]), admin_status=_integer(row["admin_status"]),
                oper_status=_integer(row["oper_status"]),
                duplex={1: "unknown", 2: "half", 3: "full"}.get(_integer(row["duplex"])),
                speed_mbps=_speed_mbps(row["high"], row["low"]),
                rx_octets=_unsigned(row["rx_octets"], 64), tx_octets=_unsigned(row["tx_octets"], 64),
                counter_discontinuity_ticks=_unsigned(row["discontinuity"], 32),
            )
        return InterfaceInventory(interfaces, bridge, aggregates, uptime, monotonic() if uptime is not None else None)

    async def lldp_neighbors(self, host: str, community: str) -> list[LldpNeighbor] | None:
        """Read LLDP neighbors with the complete (time mark, local port, remote index) key."""
        if not await self._ensure():
            return None
        try:
            async with asyncio.timeout(WALK_DEADLINE):
                chassis, chassis_type, remote, remote_type, names, local, local_type = await asyncio.gather(
                    *(self._walk_indexed_column(host, community, oid, index_size=3, raw=raw) for oid, raw in (
                        (OID_LLDP_REM_CHASSIS_ID, True), (OID_LLDP_REM_CHASSIS_SUBTYPE, False),
                        (OID_LLDP_REM_PORT_ID, True), (OID_LLDP_REM_PORT_SUBTYPE, False),
                        (OID_LLDP_REM_NAME, True),
                    )),
                    self._walk_indexed_column(host, community, OID_LLDP_LOC_ID, raw=True),
                    self._walk_indexed_column(host, community, OID_LLDP_LOC_SUBTYPE),
                )
        except TimeoutError:
            return None
        if any(column is None for column in (chassis, chassis_type, remote, remote_type)):
            return None
        # Each remote row has all four mandatory columns. A table change during the walks
        # can yield inconsistent rows, so preserve the previous snapshot in that case.
        if not chassis.keys() == chassis_type.keys() == remote.keys() == remote_type.keys():
            return None
        neighbors = []
        for index in sorted(chassis):
            mark, port, peer = index
            local_key = (port,)
            own_type = _integer((local_type or {}).get(local_key))
            peer_type = _integer(remote_type[index])
            ch_type = _integer(chassis_type[index])
            neighbors.append(LldpNeighbor(
                mark, port, peer, _identifier((local or {}).get(local_key), own_type, 3), own_type,
                _identifier(chassis[index], ch_type, 4), ch_type,
                _identifier(remote[index], peer_type, 3), peer_type, _text((names or {}).get(index)),
            ))
        return neighbors

    async def _walk_indexed_column(
        self, host: str, community: str, base: str, *, index_size: int = 1, raw: bool = False,
    ) -> dict[tuple[int, ...], Any] | None:
        """Return a complete table column or None on failure or truncation."""
        m = self._mod
        base_t = tuple(int(x) for x in base.split("."))
        out: dict[tuple[int, ...], Any] = {}
        try:
            target = await self._target(host, WALK_TIMEOUT)
            async for err_ind, err_stat, _idx, binds in m.bulk_walk_cmd(
                self._engine, m.CommunityData(community, mpModel=1), target, m.ContextData(),
                0, 40, m.ObjectType(m.ObjectIdentity(base)), lexicographicMode=False,
            ):
                if err_ind or err_stat:
                    return None
                for name, val in binds:
                    oid = tuple(name)
                    if oid[: len(base_t)] != base_t:
                        continue
                    kind = val.__class__.__name__
                    if kind in ("NoSuchObject", "NoSuchInstance"):
                        return None
                    if kind in ("EndOfMibView", "Null") or len(oid) != len(base_t) + index_size:
                        continue
                    value = val if raw else _value(val)
                    if value is not None:
                        out[oid[len(base_t):]] = value
                    if len(out) > MAX_TABLE:
                        return None
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("SNMP column %s failed: %s", base, type(err).__name__)
            return None
        return out

    async def wireless_clients(self, host: str, community: str) -> set[str] | None:
        """MACs of the Wi-Fi clients a Grandstream GWN access point lists, or None when unreadable.

        An empty set means the AP answered but has no clients right now. The table is indexed by
        the client MAC, so when the MAC column cannot be read (an index column may be hidden) the
        MAC is taken from the row index of the IP column instead.
        """
        if not await self._ensure():
            return None
        try:
            # WALK_TIMEOUT only bounds one request, so a slow AP answering a row at a time could
            # hold the whole scan; the deadline covers the walk as a whole.
            async with asyncio.timeout(WALK_DEADLINE):
                found = await self._walk_gwn(host, community, OID_GWN_CLIENT_MAC)
                if found is None:
                    return None
                if not found:
                    found = await self._walk_gwn(host, community, OID_GWN_CLIENT_IP)
                return found
        except TimeoutError:
            _LOGGER.debug("SNMP client walk of %s took longer than %ss", host, WALK_DEADLINE)
            return None

    async def _walk_gwn(self, host: str, community: str, base: str) -> set[str] | None:
        m = self._mod
        base_t = tuple(int(x) for x in base.split("."))
        out: set[str] = set()
        try:
            target = await self._target(host, WALK_TIMEOUT)
            async for err_ind, err_stat, _idx, binds in m.bulk_walk_cmd(
                self._engine, m.CommunityData(community, mpModel=1), target, m.ContextData(),
                0, 40, m.ObjectType(m.ObjectIdentity(base)), lexicographicMode=False,
            ):
                if err_ind or err_stat:
                    _LOGGER.debug("SNMP client walk of %s %s: %s", host, base, err_ind or err_stat)
                    return out or None
                for name, val in binds:
                    oid = tuple(name)
                    if oid[: len(base_t)] != base_t:
                        continue
                    index = oid[len(base_t) :]
                    mac = parse_mac(val) or (
                        ":".join(f"{b:02x}" for b in index[-6:]) if len(index) >= 6 and all(0 <= b <= 255 for b in index[-6:]) else None
                    )
                    if mac:
                        out.add(mac)
                    if len(out) >= MAX_TABLE:
                        return out
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("SNMP client walk of %s %s failed: %s", host, base, err)
            return out or None
        return out

    async def _walk_fdb(self, host: str, community: str, base: str) -> list[FdbObservation] | None:
        m = self._mod
        base_t = tuple(int(x) for x in base.split("."))
        qbridge = base == OID_Q_FDB_PORT
        out: list[FdbObservation] = []
        try:
            target = await self._target(host, WALK_TIMEOUT)
            async for err_ind, err_stat, _idx, binds in m.bulk_walk_cmd(
                self._engine, m.CommunityData(community, mpModel=1), target, m.ContextData(),
                0, 40, m.ObjectType(m.ObjectIdentity(base)), lexicographicMode=False,
            ):
                if err_ind or err_stat:
                    return None
                for name, val in binds:
                    oid = tuple(name)
                    if oid[: len(base_t)] != base_t:
                        continue
                    if val.__class__.__name__ in ("NoSuchObject", "NoSuchInstance"):
                        return None
                    tail = oid[len(base_t) :]
                    mac_part = tail[-6:]
                    if len(tail) != (7 if qbridge else 6) or not all(0 <= b <= 255 for b in mac_part):
                        continue
                    port = _value(val)
                    if not isinstance(port, int) or port <= 0:
                        continue
                    out.append(FdbObservation(":".join(f"{b:02x}" for b in mac_part), port, tail[0] if qbridge else None))
                    if len(out) >= MAX_TABLE:
                        return out
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("SNMP walk of %s %s failed: %s", host, base, err)
            return None
        return out


def _load():
    """Import pysnmp and build the engine off the event loop (both are slow)."""
    import pysnmp.hlapi.v3arch.asyncio as mod  # noqa: PLC0415
    from pysnmp.smi import view  # noqa: PLC0415

    engine = mod.SnmpEngine()
    # pysnmp reads its MIB files from disk on first use. Do that here, off the event loop,
    # the same way Home Assistant's own SNMP integration does.
    controller = view.MibViewController(engine.message_dispatcher.mib_instrum_controller.get_mib_builder())
    engine.cache["mibViewController"] = controller
    controller.mibBuilder.load_modules()
    return mod, engine


def _oid_text(val: Any) -> str | None:
    """A sysObjectID value as dotted numbers (1.3.6.1.4.1...), or None."""
    try:
        get_oid = getattr(val, "get_oid", None) or getattr(val, "asTuple", None)
        if get_oid is None:
            return None
        parts = get_oid()
        return ".".join(str(int(x)) for x in parts) or None
    except Exception:  # noqa: BLE001
        return None


def _value(val: Any) -> Any:
    if isinstance(val, (bytes, str)):
        return val
    try:
        if val.__class__.__name__ in ("NoSuchObject", "NoSuchInstance", "EndOfMibView", "Null"):
            return None
        if hasattr(val, "prettyPrint") and val.__class__.__name__ in ("OctetString", "DisplayString"):
            return val.prettyPrint()
        return int(val)
    except (TypeError, ValueError):
        try:
            return val.prettyPrint()
        except Exception:  # noqa: BLE001
            return None


def _integer(value: Any) -> int | None:
    return value if isinstance(value, int) else None


def _unsigned(value: Any, bits: int) -> int | None:
    return value if isinstance(value, int) and 0 <= value < 2**bits else None
