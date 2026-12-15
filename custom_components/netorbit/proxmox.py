"""Read-only Proxmox VE network and guest inventory."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, replace
from ipaddress import ip_interface
from pathlib import Path
import re
import ssl
import stat
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

from .collector_http import bounded_json
from .logic import normalize_mac
from .topology import CollectionStatus, ObservationSnapshot, RelationshipEvidence

MAX_CLUSTERS = 4
MAX_HOSTS = 32
MAX_GUESTS = 512
GUEST_CONFIG_BATCH = 48
MAX_INTERFACES = 256
POLL_DEADLINE = 15
_KEY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}")
_NIC = re.compile(r"net[0-9]{1,3}")
_TOKEN_ID = re.compile(r"[^\s!=@]+@[^\s!=@]+![^\s!=@]+")
_NIC_MODELS = ("virtio", "e1000", "e1000e", "rtl8139", "vmxnet3", "ne2k_pci", "pcnet")


@dataclass(frozen=True)
class ProxmoxConnection:
    url: str
    token_id: str = field(repr=False)
    token_secret: str = field(repr=False)
    ca_file: str | None = field(default=None, repr=False)
    ssl_context: ssl.SSLContext | None = field(default=None, repr=False, compare=False)


class ProxmoxCAError(ValueError):
    """A custom CA could not be loaded safely."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def load_proxmox_ca(ca_file: str, config_dir: str) -> ssl.SSLContext:
    """Load a private PEM trust store from the Home Assistant config directory."""
    config = Path(config_dir)
    directory = config / "netorbit" / "certs"
    path = Path(ca_file)
    outside = "Use an absolute path to a CA file under the Home Assistant config directory's netorbit/certs folder."
    invalid = "Use a PEM file containing at least one CA certificate."
    if not path.is_absolute() or not path.is_relative_to(directory) or ".." in path.parts:
        raise ProxmoxCAError("proxmox_ca_path", outside)
    try:
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(config.resolve() / "netorbit" / "certs"):
            raise ProxmoxCAError("proxmox_ca_path", outside)
        if not stat.S_ISREG(resolved.stat().st_mode):
            raise ProxmoxCAError("proxmox_ca_invalid", invalid)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=resolved)
        if not context.get_ca_certs():
            raise ProxmoxCAError("proxmox_ca_invalid", invalid)
    except ssl.SSLError as err:
        raise ProxmoxCAError("proxmox_ca_invalid", invalid) from err
    except FileNotFoundError as err:
        raise ProxmoxCAError("proxmox_ca_missing", "Copy the CA file to netorbit/certs and check its filename.") from err
    except (OSError, RuntimeError) as err:
        raise ProxmoxCAError("proxmox_ca_unreadable", "Check that Home Assistant can read the CA file and access its directory.") from err
    return context


def proxmox_connection(url: str, token_id: str, token_secret: str, ca_file: str | None = None) -> ProxmoxConnection:
    base = url.strip().rstrip("/")
    origin = urlsplit(base)
    if (
        origin.scheme != "https" or not origin.hostname or origin.username is not None
        or origin.path or origin.query or origin.fragment or "\\" in base
        or not base.isprintable() or any(char.isspace() for char in base)
    ):
        raise ValueError("invalid_proxmox_url")
    if origin.port == 0:
        raise ValueError("invalid_proxmox_url")
    if (
        not token_id.isascii() or not token_id.isprintable() or not _TOKEN_ID.fullmatch(token_id)
        or not token_secret or not token_secret.isascii() or not token_secret.isprintable()
        or any(char.isspace() or char == "=" for char in token_secret)
    ):
        raise ValueError("invalid_proxmox_token")
    if ca_file is not None:
        if not isinstance(ca_file, str) or (ca_file and not ca_file.isprintable()):
            raise ProxmoxCAError("proxmox_ca_path", "Enter the path to the CA file under netorbit/certs.")
        ca_file = ca_file.strip() or None
    return ProxmoxConnection(base, token_id, token_secret, ca_file)


def valid_cluster_key(name: str) -> bool:
    return _KEY.fullmatch(name) is not None


def proxmox_connections(value: Any) -> dict[str, ProxmoxConnection]:
    if not isinstance(value, dict) or len(value) > MAX_CLUSTERS:
        return {}
    connections = {}
    for name, config in value.items():
        if not isinstance(name, str) or not valid_cluster_key(name) or not isinstance(config, dict):
            continue
        url, token_id, token_secret = (config.get(key) for key in ("url", "token_id", "token_secret"))
        if not all(isinstance(part, str) for part in (url, token_id, token_secret)):
            continue
        try:
            connections[name] = proxmox_connection(url, token_id, token_secret, config.get("ca_file"))
        except ValueError:
            continue
    return connections


async def proxmox_get(session: aiohttp.ClientSession, connection: ProxmoxConnection, path: str) -> Any:
    tls = connection.ssl_context if connection.ca_file else True
    if tls is None:
        raise ProxmoxCAError("proxmox_ca_unreadable", "Load the configured Proxmox CA before polling.")
    headers = {"Authorization": f"PVEAPIToken={connection.token_id}={connection.token_secret}"}
    async with session.get(
        f"{connection.url}/api2/json{path}", headers=headers, allow_redirects=False,
        timeout=aiohttp.ClientTimeout(total=5), ssl=tls,
    ) as response:
        if response.status != 200:
            return None
        envelope = await bounded_json(response)
        return envelope.get("data") if isinstance(envelope, dict) else None


@dataclass(frozen=True)
class ProxmoxGuest:
    vmid: int
    kind: str
    host: str
    name: str | None
    status: str | None
    template: bool
    previous_host: str | None = None
    placement_changed_at: str | None = None


@dataclass(frozen=True)
class ProxmoxGuestNetwork:
    host: str
    interfaces: list[dict[str, Any]]


@dataclass
class ProxmoxSnapshot:
    hosts: ObservationSnapshot[dict[str, str | None]] = field(default_factory=ObservationSnapshot)
    guests: ObservationSnapshot[dict[int, ProxmoxGuest]] = field(default_factory=ObservationSnapshot)
    host_networks: dict[str, ObservationSnapshot[list[dict[str, Any]]]] = field(default_factory=dict)
    guest_networks: dict[int, ObservationSnapshot[ProxmoxGuestNetwork]] = field(default_factory=dict)


def _rows(data: Any, maximum: int) -> bool:
    return isinstance(data, list) and len(data) <= maximum and all(isinstance(row, dict) for row in data)


def _string(value: Any) -> str | None:
    return value[:255] if isinstance(value, str) and value else None


def _names(value: Any) -> list[str]:
    return [name for name in value.split()[:MAX_INTERFACES] if _KEY.fullmatch(name)] if isinstance(value, str) else []


def _addresses(*values: Any) -> list[str]:
    out = []
    for value in values:
        if isinstance(value, str) and "/" in value:
            try:
                out.append(str(ip_interface(value)))
            except ValueError:
                continue
    return out


def parse_hosts(data: Any) -> dict[str, str | None] | None:
    if not _rows(data, MAX_HOSTS):
        return None
    hosts = {}
    for row in data:
        name = row.get("node")
        if not isinstance(name, str) or not valid_cluster_key(name) or name in hosts:
            return None
        hosts[name] = _string(row.get("status"))
    return hosts


def parse_guests(data: Any, previous: dict[int, ProxmoxGuest], now: str) -> dict[int, ProxmoxGuest] | None:
    if not _rows(data, MAX_GUESTS):
        return None
    guests = {}
    for row in data:
        vmid, kind, host = row.get("vmid"), row.get("type"), row.get("node")
        if type(vmid) is not int or vmid <= 0 or kind not in ("qemu", "lxc") or vmid in guests:
            return None
        if not isinstance(host, str) or not valid_cluster_key(host):
            return None
        guest = ProxmoxGuest(vmid, kind, host, _string(row.get("name")), _string(row.get("status")), row.get("template") == 1)
        old = previous.get(vmid)
        if old and old.kind == kind:
            if old.host != guest.host:
                guest = replace(guest, previous_host=old.host, placement_changed_at=now)
            else:
                guest = replace(guest, previous_host=old.previous_host, placement_changed_at=old.placement_changed_at)
        guests[vmid] = guest
    return guests


def parse_host_network(data: Any) -> list[dict[str, Any]] | None:
    if not _rows(data, MAX_INTERFACES):
        return None
    interfaces = []
    for row in data:
        name = row.get("iface")
        if not isinstance(name, str) or not valid_cluster_key(name):
            return None
        active = row.get("active")
        interfaces.append({
            "name": name, "interface_type": _string(row.get("type")),
            "active": bool(active) if type(active) in (int, bool) and active in (0, 1) else None,
            "mac": normalize_mac(row.get("hwaddress") or row.get("mac")),
            "addresses": _addresses(row.get("cidr"), row.get("cidr6")),
            "bridge_ports": _names(row.get("bridge_ports") or row.get("ovs_ports")),
            "bond_members": _names(row.get("slaves") or row.get("bond_slaves") or row.get("ovs_bonds")),
            "bond_mode": _string(row.get("bond_mode")),
            "vlan_aware": row.get("bridge_vlan_aware") in (1, "1", True),
            "bridge_vids": _string(row.get("bridge_vids")), "parent_interface": _string(row.get("vlan_raw_device")),
            "vlan_id": _vlan(row.get("vlan_id")),
        })
    return sorted(interfaces, key=lambda row: row["name"])


def _vlan(value: Any) -> int | None:
    if type(value) is int:
        return value if 1 <= value <= 4094 else None
    return _vlan(int(value)) if isinstance(value, str) and re.fullmatch(r"[0-9]{1,4}", value) else None


def parse_guest_network(data: Any, host: str) -> ProxmoxGuestNetwork | None:
    if not isinstance(data, dict):
        return None
    nics = []
    for key in sorted(data):
        if not _NIC.fullmatch(key):
            continue
        value = data[key]
        if not isinstance(value, str) or len(value) > 4096:
            return None
        options = dict(part.split("=", 1) for part in value.split(",") if "=" in part)
        model = next((model for model in _NIC_MODELS if model in options), None)
        mac = normalize_mac(options.get("hwaddr") or options.get("macaddr"))
        if model is not None:
            mac = normalize_mac(options[model]) or mac
        nics.append({
            "name": key, "guest_name": _string(options.get("name")), "model": model or _string(options.get("type")),
            "mac": mac, "bridge": _string(options.get("bridge")), "vlan_id": _vlan(options.get("tag")),
            "trunk_vlans": [tag for item in options.get("trunks", "").split(";") if (tag := _vlan(item)) is not None],
            "link_down": options.get("link_down") == "1", "firewall": options.get("firewall") == "1",
            "addresses": _addresses(options.get("ip"), options.get("ip6")),
        })
    return ProxmoxGuestNetwork(host, nics) if len(nics) <= MAX_INTERFACES else None


async def collect_proxmox(
    get: Callable[[str], Awaitable[Any]], previous: ProxmoxSnapshot, now: str,
) -> ProxmoxSnapshot:
    """Refresh inventory and a bounded batch of the oldest per-guest configuration reads."""
    slots = asyncio.Semaphore(6)

    async def read(path: str) -> Any:
        async with slots:
            try:
                return await get(path)
            except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
                return None

    hosts_raw, guests_raw = await asyncio.gather(read("/nodes"), read("/cluster/resources?type=vm"))
    hosts = previous.hosts.with_result(parse_hosts(hosts_raw), now)
    guests = previous.guests.with_result(parse_guests(guests_raw, previous.guests.data or {}, now), now)
    old_hosts, old_guests = previous.host_networks, previous.guest_networks
    host_networks = {name: old_hosts.get(name, ObservationSnapshot()) for name in hosts.data or ()}
    old_inventory, guest_inventory = previous.guests.data or {}, guests.data or {}
    guest_networks = {
        vmid: state for vmid, state in old_guests.items()
        if vmid in guest_inventory and vmid in old_inventory and guest_inventory[vmid].kind == old_inventory[vmid].kind
    }
    scheduled_hosts = [name for name, status in (hosts.data or {}).items() if status != "offline"]

    def guest_order(guest: ProxmoxGuest) -> tuple[str, int]:
        state = guest_networks.get(guest.vmid)
        return (state.status.last_attempt_at if state and state.status else "", guest.vmid)

    scheduled_guests = sorted(
        (guest for guest in guest_inventory.values() if not guest.template), key=guest_order,
    )[:GUEST_CONFIG_BATCH]

    async def read_host(name: str) -> None:
        network = parse_host_network(await read(f"/nodes/{quote(name, safe='')}/network"))
        host_networks[name] = host_networks[name].with_result(network, now)

    async def read_guest(guest: ProxmoxGuest) -> None:
        host = quote(guest.host, safe="")
        network = parse_guest_network(await read(f"/nodes/{host}/{guest.kind}/{guest.vmid}/config?current=1"), guest.host)
        guest_networks[guest.vmid] = guest_networks[guest.vmid].with_result(network, now)

    for name in host_networks:
        if name not in scheduled_hosts:
            host_networks[name] = host_networks[name].with_result(None, now)
    for guest in scheduled_guests:
        guest_networks.setdefault(guest.vmid, ObservationSnapshot())
    try:
        async with asyncio.timeout(POLL_DEADLINE):
            await asyncio.gather(
                *(read_host(name) for name in scheduled_hosts), *(read_guest(guest) for guest in scheduled_guests),
            )
    except TimeoutError:
        for name in scheduled_hosts:
            state = host_networks[name]
            if not state.status or state.status.last_attempt_at != now:
                host_networks[name] = state.with_result(None, now)
        for guest in scheduled_guests:
            state = guest_networks[guest.vmid]
            if not state.status or state.status.last_attempt_at != now:
                guest_networks[guest.vmid] = state.with_result(None, now)
    return ProxmoxSnapshot(hosts, guests, host_networks, guest_networks)


def proxmox_evidence(
    cluster: str, snapshot: ProxmoxSnapshot, reachability: dict[str, list[dict[str, Any]]],
) -> tuple[list[RelationshipEvidence], dict[str, dict]]:
    """Represent configured virtual connectivity and observed host placement separately."""
    rows = []
    sources = {}
    cluster_id = f"proxmox:{cluster}"
    host_source, guest_source = f"{cluster_id}:hosts", f"{cluster_id}:guests"

    def record(
        source: str, collection_status: CollectionStatus, key: str, relationship_type: str, *,
        interface: str | None = None, remote: str | None = None, remote_interface: str | None = None,
        stale: bool = False, **context: Any,
    ) -> None:
        rows.append(RelationshipEvidence(
            key, interface, None, relationship_type, source, collection_status.last_success_at,
            "stale" if stale or collection_status.status == "failed" else "current", "confirmed",
            remote, remote_interface, {"layer": "virtual", "cluster": cluster, **context},
        ))

    if snapshot.hosts.status:
        sources[host_source] = asdict(snapshot.hosts.status)
        for name, state in sorted((snapshot.hosts.data or {}).items()):
            record(host_source, snapshot.hosts.status, f"{cluster_id}:node:{name}", "virtual_host", name=name, status_value=state)
    if snapshot.guests.status:
        sources[guest_source] = asdict(snapshot.guests.status)
        for vmid, guest in sorted((snapshot.guests.data or {}).items()):
            record(
                guest_source, snapshot.guests.status, f"{cluster_id}:guest:{guest.kind}:{vmid}", "guest_placement",
                remote=f"{cluster_id}:node:{guest.host}", **asdict(guest),
            )

    for host, networks in sorted(snapshot.host_networks.items()):
        if not networks.status:
            continue
        host_id = f"{cluster_id}:node:{host}"
        source = f"{host_id}:network"
        sources[source] = asdict(networks.status)
        for info in networks.data or ():
            record(
                source, networks.status, host_id, "virtual_host_interface", interface=info["name"],
                physical_reachability=reachability.get(info["mac"], []), **info,
            )
    for vmid, networks in sorted(snapshot.guest_networks.items()):
        guest = (snapshot.guests.data or {}).get(vmid)
        if guest is None or not networks.status:
            continue
        guest_id = f"{cluster_id}:guest:{guest.kind}:{vmid}"
        source = f"{guest_id}:network"
        sources[source] = asdict(networks.status)
        if networks.data is None:
            continue
        host = networks.data.host
        for info in networks.data.interfaces:
            record(
                source, networks.status, guest_id, "virtual_interface", interface=info["name"],
                remote=f"{cluster_id}:node:{host}", remote_interface=info["bridge"], stale=host != guest.host,
                configured=True, physical_reachability=reachability.get(info["mac"], []), **info,
            )
    return rows, sources
