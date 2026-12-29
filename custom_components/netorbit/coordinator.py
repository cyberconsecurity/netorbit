"""Discovery, hub detection, layout inference, ping and status tracking for NetOrbit."""

from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import ipaddress
import logging
import socket
from typing import Any
from urllib.parse import urlsplit

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import manage
from .addresses import AddressSelection, FRESH_FOR, VERIFIED_FIELD, note_address, select_address
from .collector_http import bounded_json
from .collector_tls import CollectorTLS
from .const import (
    CONF_ATLAS_RETENTION,
    CONF_AUTO_HUBS,
    CONF_CHECK_INTERNET,
    CONF_DEVICES,
    CONF_DISCOVERY_INTERVAL,
    CONF_DISMISSED_HUBS,
    CONF_GATEWAY,
    CONF_GROUP_BY_TYPE,
    CONF_HUBS,
    CONF_IGNORE_RANDOM_MAC,
    CONF_IGNORED,
    CONF_MODE,
    CONF_PING_INTERVAL,
    CONF_PROXMOX_CLUSTERS,
    CONF_PREFER_DNS,
    CONF_SNMP_COMMUNITY,
    CONF_SNMP_ENABLED,
    CONF_TAPS,
    CONF_UTMSTACK,
    CONF_ZABBIX,
    CONF_STALE_HOURS,
    CONF_CONTROLLER_PRESENCE,
    CONF_EXTRA_SUBNETS,
    CONF_FGT_HOST,
    CONF_FGT_TOKEN,
    CONF_FGT_VDOMS,
    CONF_FGT_VERIFY,
    CONF_SUBNET,
    DEFAULT_AUTO_HUBS,
    DEFAULT_DISCOVERY_INTERVAL,
    DEFAULT_IGNORE_RANDOM_MAC,
    DEFAULT_MODE,
    DEFAULT_PING_INTERVAL,
    DEFAULT_PREFER_DNS,
    DEFAULT_SNMP_ENABLED,
    DEFAULT_STALE_HOURS,
    DOMAIN,
    EVENT_DEVICE_RECOVERED,
    EVENT_DEVICE_STALE,
    EVENT_INTERNET_DOWN,
    EVENT_INTERNET_UP,
    EVENT_NEW_DEVICE,
    HUB_AP,
    HUB_ICONS,
    HUB_MESH,
    HUB_OTHER,
    HUB_ROUTER,
    HUB_SWITCH,
    INTERNET_DOWN_AFTER,
    INTERNET_KEY,
    INTERNET_TARGETS,
    MODE_AUTO,
    PLACE_CABLE,
    PLACE_CONTROLLER,
    PLACE_MANUAL,
    PLACE_NONE,
    PLACE_FORTI,
    PLACE_SNMP,
    ROOT_HUB_ID,
    SNMP_DEFAULT_COMMUNITY,
    SNMP_PROBE_INTERVAL_S,
    SNMP_SILENT_INTERVAL,
    STATUS_ONLINE,
    STATUS_STALE,
    STORAGE_VERSION,
)
from .detect import NETWORK_VENDORS, Evidence, classify, gaming_endpoint, pretty_vendor, smart_home_switch
from .history import AtlasHistory, AtlasStorageEncoder, DEFAULT_RETENTION_DAYS, HISTORY_VERSION, MAX_RETENTION_DAYS
from .logic import (
    compute_status,
    fallback_name,
    guess_icon,
    guess_icon_from,
    is_random_mac,
    keys_answering,
    normalize_mac,
    parse_proc_arp,
    rollup_status,
    short_hostname,
    subnet_hosts,
)
from .identity import SOURCE as IDENTITY_SOURCE, TopologyEndpoints, canonical_aliases, guest_aliases, host_aliases, parse_interface_map, reconcile_identities
from .paths import cabled_hubs, connectivity, inline_adjacencies, measured_parents, monitored_devices
from .physical import PhysicalEndpoints, controller_interface, fixed_port_number, identity
from .security import detection_evidence, utmstack_detections, virtual_endpoints, zabbix_detections
from .snmp import ForwardingTable, InterfaceInventory, LldpNeighbor, SnmpClient, is_grandstream, parse_mac
from .mdns import mdns_label, mdns_name
from .sources import (
    UNIFI_CLIENT_FRESH,
    UnifiAssociation,
    client_access_points,
    ping_names_by_ip,
    registry_by_mac,
    ssdp_types_by_ip,
    tracker_names_by_mac,
    unifi_client_ips,
    unifi_connected_clients,
    unifi_network,
    unifi_online_macs,
    unifi_entries,
    unifi_ports,
    unifi_wired_clients,
    unifi_wireless,
)
from .fortinet import (
    ARP_PATHS,
    DEVICES_PATH,
    INTERFACES_PATH,
    LLDP_PATH,
    LOGICAL_READS,
    STATUS_PATH,
    SwitchCounterSample,
    fortigate_arp_rows,
    fortigate_interface_metrics,
    fortigate_interface_name,
    fortigate_port_index,
    fortiswitch_interface_id,
    fortiswitch_mac_rows,
    logical_read_path,
    parse_fortigate_logical,
    policy_forwards,
    tunnel_state,
    parse_fortigate_ports,
    parse_fortiswitches,
    parse_vdoms,
    switch_name,
    valid_monitor_response,
)
from .proxmox import (
    ProxmoxSnapshot,
    collect_proxmox,
    proxmox_connections,
    proxmox_evidence,
    proxmox_get,
)
from .tap import capture_paths, parse_taps, tap_evidence
from .topology import (
    CollectionStatus, ObservationSnapshot, RelationshipEvidence, Topology,
    classify_conflicts, infer, macs_close, switch_ports, verified_cabling,
)
from .utmstack import UtmstackReadError, collect_utmstack, utmstack_connection, utmstack_search
from .zabbix import (
    ZabbixReadError,
    ZabbixSnapshot,
    collect_zabbix,
    item_history,
    reported_interfaces,
    zabbix_id,
    zabbix_connection,
    zabbix_evidence,
    zabbix_get,
)

_LOGGER = logging.getLogger(__name__)

PING_COUNT = 2
PING_TIMEOUT = 1.5
SWEEP_TIMEOUT = 1.0
DNS_TIMEOUT = 2.0
DNS_REFRESH = timedelta(hours=12)
# Bump when the way names are looked up changes, so existing installs look again right away.
# 3: the full DNS name is kept as well as the short label.
NAME_LOOKUP_VERSION = 3
AUTO_PLACEMENT_TTL = timedelta(days=7)
# A discovered device nobody saved settings for leaves the map after this long unseen, and returns when it is seen again.
DEPARTED_AFTER = timedelta(days=14)
SNMP_CONCURRENCY = 32

# Sweep phases shown on the summary sensor while a scan runs, with a rough percentage for each.
# "starting" is the moment between setup finishing and the background sweep taking over.
SCAN_PHASES: dict[str, int] = {"starting": 0, "ping": 5, "arp": 40, "names": 50, "snmp": 70, "layout": 90}


@dataclass
class Node:
    """A hub or device shown on the map."""

    key: str
    kind: str  # "hub" or "device"
    name: str
    ip: str | None = None
    mac: str | None = None
    icon: str = "mdi:lan-connect"
    link: str | None = None  # parent hub id
    sleepy: bool = False
    status: str = "recent"
    last_seen: str | None = None
    first_seen: str | None = None
    hostname: str | None = None
    source: str = "discovered"  # discovered | manual | hub
    hub_type: str | None = None
    vendor: str | None = None
    placement: str = PLACE_NONE  # manual | controller | snmp | none
    hub_source: str | None = None  # for hubs: manual | snmp | controller | detected
    ip_changes: int = 0  # how often DHCP has moved it since NetOrbit started tracking
    fqdn: str | None = None  # full reverse DNS name, when the network publishes one
    managed_by: str | None = None  # free text: a URL, or the name of the thing on the map that manages it
    fields: dict[str, str] = field(default_factory=dict)  # more free text, label -> value
    ports: list[dict[str, Any]] | None = None  # switches with a readable MAC table: what each port leads to
    port: int | None = None  # the port on the switch above it that it is plugged into, when known
    port_name: str | None = None  # that port's name as the switch calls it ("Gi1/0/7")
    port_speed: int | None = None  # that port's link speed in Mb/s, when the switch reports it
    relationship_evidence: list[dict[str, Any]] | None = None
    topology_collections: dict[str, Any] | None = None
    snapshot_retention: dict[str, Any] | None = None
    interfaces: list[dict[str, Any]] | None = None
    topology_role: str | None = None
    endpoint_type: str | None = None
    connectivity: str | None = None
    address_selection: AddressSelection | None = None

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("address_selection")
        return data


@dataclass
class NetOrbitData:
    """Everything the entities need after one update."""

    nodes: dict[str, Node] = field(default_factory=dict)
    new_devices: list[dict[str, Any]] = field(default_factory=list)
    suggested_hubs: list[dict[str, Any]] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    last_scan: str | None = None
    last_refresh: str | None = None
    topology_changes: list[dict[str, Any]] = field(default_factory=list)


def options_with_defaults(entry: ConfigEntry) -> dict[str, Any]:
    """Merge options over defaults so older entries keep working."""
    opts = dict(entry.options)
    opts.setdefault(CONF_MODE, DEFAULT_MODE)
    opts.setdefault(CONF_PING_INTERVAL, DEFAULT_PING_INTERVAL)
    opts.setdefault(CONF_DISCOVERY_INTERVAL, DEFAULT_DISCOVERY_INTERVAL)
    opts.setdefault(CONF_STALE_HOURS, DEFAULT_STALE_HOURS)
    retention = opts.get(CONF_ATLAS_RETENTION)
    opts[CONF_ATLAS_RETENTION] = retention if type(retention) is int and 1 <= retention <= MAX_RETENTION_DAYS else DEFAULT_RETENTION_DAYS
    opts.setdefault(CONF_IGNORE_RANDOM_MAC, DEFAULT_IGNORE_RANDOM_MAC)
    opts.setdefault(CONF_AUTO_HUBS, DEFAULT_AUTO_HUBS)
    opts.setdefault(CONF_SNMP_ENABLED, DEFAULT_SNMP_ENABLED)
    opts.setdefault(CONF_SNMP_COMMUNITY, "")
    opts.setdefault(CONF_GROUP_BY_TYPE, True)
    opts.setdefault(CONF_CHECK_INTERNET, True)
    opts.setdefault(CONF_EXTRA_SUBNETS, [])
    opts.setdefault(CONF_CONTROLLER_PRESENCE, True)
    opts.setdefault(CONF_FGT_HOST, "")
    opts.setdefault(CONF_FGT_TOKEN, "")
    opts.setdefault(CONF_FGT_VERIFY, False)
    if not isinstance(opts.get(CONF_PROXMOX_CLUSTERS), dict):
        opts[CONF_PROXMOX_CLUSTERS] = {}
    opts.setdefault(CONF_TAPS, [])
    if not isinstance(opts.get(CONF_ZABBIX), dict):
        opts[CONF_ZABBIX] = {}
    if not isinstance(opts.get(CONF_UTMSTACK), dict):
        opts[CONF_UTMSTACK] = {}
    try:
        opts[CONF_FGT_VDOMS] = parse_vdoms(opts.get(CONF_FGT_VDOMS) or [])
    except ValueError:
        opts[CONF_FGT_VDOMS] = []
    opts.setdefault(CONF_PREFER_DNS, DEFAULT_PREFER_DNS)
    opts.setdefault(CONF_HUBS, [])
    opts.setdefault(CONF_DEVICES, {})
    opts.setdefault(CONF_IGNORED, [])
    opts.setdefault(CONF_DISMISSED_HUBS, [])
    if not any(h.get("id") == ROOT_HUB_ID for h in opts[CONF_HUBS]):
        opts[CONF_HUBS] = [
            {"id": ROOT_HUB_ID, "name": "Router", "host": entry.data[CONF_GATEWAY], "type": HUB_ROUTER, "parent": None, "name_auto": True},
            *opts[CONF_HUBS],
        ]
    return opts


class NetOrbitCoordinator(DataUpdateCoordinator[NetOrbitData]):
    """Pings tracked hosts every interval and sweeps the subnet for new ones."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.opts = options_with_defaults(entry)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=self.opts[CONF_PING_INTERVAL]),
        )
        self.subnet: str = entry.data[CONF_SUBNET]
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._atlas_store: Store[dict[str, Any]] = Store(
            hass, HISTORY_VERSION, f"{DOMAIN}.{entry.entry_id}.atlas", private=True, atomic_writes=True,
            encoder=AtlasStorageEncoder, serialize_in_event_loop=False,
        )
        self._atlas = AtlasHistory()
        self._atlas_checkpoint: datetime | None = None
        self._atlas_snapshot_retention: dict[str, Any] | None = None
        self._seen: dict[str, dict[str, Any]] = {}
        self._legacy_mac_keys: dict[str, str] = {}
        self._initialized = False
        self._last_sweep: datetime | None = None
        self._seen_through: dict[tuple[str, str], str] = {}  # (hub, MAC) heard only on the hub's port to its parent: that parent
        self._presence_checked = False  # every source that can show a device present has been read since the start
        self._last_snmp_probe: datetime | None = None
        self._snmp_silent: dict[str, datetime] = {}
        self._prev_status: dict[str, str] = {}
        self._alive_keys: set[str] = set()  # keys that answered the last ping round
        # Internet check: None until the first answer or INTERNET_DOWN_AFTER misses in a row.
        self._internet_up: bool | None = None
        self._internet_misses = 0
        self._internet_changed: str | None = None  # when it last went up or down
        self._force_sweep = False
        self._force_probe = False
        self._privileged: bool | None = None
        self._sweep_lock = asyncio.Lock()
        self._snmp = SnmpClient(hass)
        self._tables: dict[str, dict[str, int]] = {}
        self._port_info: dict[str, dict[int, Any]] = {}  # switch hub id -> {bridge port: PortInfo}
        self._snmp_fdb: dict[tuple[str, str], ObservationSnapshot[ForwardingTable]] = {}
        self._snmp_interfaces: dict[tuple[str, str], ObservationSnapshot[InterfaceInventory]] = {}
        self._snmp_lldp: dict[tuple[str, str], ObservationSnapshot[list[LldpNeighbor]]] = {}
        self._snmp_evidence_interfaces: dict[tuple[str, str], dict[str, InterfaceInventory]] = {}
        self._forti_reads: dict[str, ObservationSnapshot[Any]] = {}
        self._forti_logical_reads: dict[tuple[str, str | None], ObservationSnapshot[list[dict[str, Any]]]] = {}
        self._proxmox: dict[str, ProxmoxSnapshot] = {}
        self._zabbix = ZabbixSnapshot()
        self._last_zabbix_poll: float | None = None
        self._utmstack: ObservationSnapshot[list[dict[str, Any]]] = ObservationSnapshot()
        self._last_utmstack_poll: float | None = None
        self._history_slot = asyncio.Semaphore(2)
        self._forti: dict[str, Any] = {}  # serial -> FortiSwitch, from the FortiGate's API
        self._forti_counters: dict[str, SwitchCounterSample] = {}
        self._forti_hubs: dict[str, str] = {}  # serial -> hub id
        self._forti_warned = False
        self._fgt_ports: dict[int, dict[str, Any]] = {}  # the FortiGate's own physical ports
        self._fgt_neighbors: list[dict[str, Any]] = []  # LLDP neighbours heard on them
        self._fgt_arp: dict[str, tuple[str, str | None]] = {}  # IP -> (MAC, FortiGate interface)
        self._fgt_arp_present: tuple[datetime | None, set[str]] = (None, set())  # last good read and its MACs
        self._fgt_arp_path: str | None = None  # the ARP endpoint this FortiGate answered on
        self._fgt_arp_warned = False
        self._topology = Topology()
        self._controller_ap: dict[str, str] = {}
        self._controller_ips: dict[str, str] = {}  # network device mac -> IP, from the UniFi integration
        self._unifi_wireless: dict[str, ObservationSnapshot[list[UnifiAssociation]]] = {}
        self._ap_clients: dict[str, str] = {}  # client MAC -> hub id, from the AP's own SNMP client table
        self._suggestions: list[dict[str, Any]] = []
        self._community_asked: set[str] = set()  # IPs already asked with the custom SNMP community
        self._registry: dict[str, Any] = {}
        self._tracker_names: dict[str, str] = {}
        self._ping_names: dict[str, str] = {}
        self.internal_update = False
        # Setup sets this so its first refresh only pings what is already known; the sweep then
        # runs in the background (see async_background_sweep).
        self.defer_sweep = False
        self.scan: dict[str, Any] = {"scanning": False, "phase": None, "progress": 0, "found": 0}
        self._scan_listeners: list[Callable[[], None]] = []

    # ----- lifecycle -------------------------------------------------------

    async def async_load(self) -> None:
        """Load persisted state and work out how we are allowed to ping."""
        data = await self._store.async_load() or {}
        self._seen = data.get("seen", {})
        # Keep legacy keys for registry IDs and placements while using canonical MAC values.
        for key, record in self._seen.items():
            if mac := normalize_mac(record.get("mac") or key):
                record["mac"] = mac
        self._legacy_mac_keys = {
            mac: key for key in (*self._seen, *self.opts[CONF_DEVICES])
            if (mac := normalize_mac(key)) and key != mac and mac not in self._seen and mac not in self.opts[CONF_DEVICES]
        }
        self._initialized = data.get("initialized", False)
        # The hub tree from the last sweep, so the map looks the same after a restart while the
        # first sweep is still running.
        self._topology = Topology(hub_parent=dict(data.get("hub_parent") or {}))
        self._atlas = AtlasHistory.load(await self._atlas_store.async_load())
        if self._atlas.omissions is not None:
            self._atlas_snapshot_retention = self._atlas.retention_report(self._atlas.omissions)
        self._privileged = await self._detect_privileges()

    async def _detect_privileges(self) -> bool | None:
        from icmplib import SocketPermissionError, async_ping  # noqa: PLC0415

        for privileged in (True, False):
            try:
                await async_ping("127.0.0.1", count=0, timeout=0, privileged=privileged)
            except SocketPermissionError:
                continue
            except Exception:  # noqa: BLE001
                return privileged
            return privileged
        _LOGGER.error("NetOrbit cannot open an ICMP socket; ping based presence is unavailable")
        return None

    @callback
    def apply_options(self, entry: ConfigEntry) -> None:
        """Use new options without reloading the entry."""
        old_comm = self.opts.get(CONF_SNMP_COMMUNITY)
        old_fgt_host = self.opts.get(CONF_FGT_HOST)
        old_fgt_vdoms = self.opts[CONF_FGT_VDOMS]
        old_proxmox = self.opts[CONF_PROXMOX_CLUSTERS]
        old_zabbix = self.opts[CONF_ZABBIX]
        old_utmstack = self.opts[CONF_UTMSTACK]
        old_fgt_token = self.opts[CONF_FGT_TOKEN]
        self.opts = options_with_defaults(entry)
        self.update_interval = timedelta(seconds=self.opts[CONF_PING_INTERVAL])
        if self.opts.get(CONF_SNMP_COMMUNITY) != old_comm:
            self._force_probe = True
            self._force_sweep = True
            self._atlas.scopes.pop("snmp", None)
        if old_fgt_host != self.opts[CONF_FGT_HOST] or old_fgt_token != self.opts[CONF_FGT_TOKEN] or not self.opts[CONF_FGT_TOKEN]:
            self._clear_fortigate()
            if self.opts[CONF_FGT_HOST] and self.opts[CONF_FGT_TOKEN]:
                self._force_sweep = True
        elif old_fgt_vdoms != self.opts[CONF_FGT_VDOMS]:
            scopes = self.opts[CONF_FGT_VDOMS] or [None]
            self._forti_logical_reads = {key: snap for key, snap in self._forti_logical_reads.items() if key[1] in scopes}
            self._force_sweep = True
        if old_proxmox != self.opts[CONF_PROXMOX_CLUSTERS]:
            self._proxmox = {
                name: snapshot for name, snapshot in self._proxmox.items()
                if old_proxmox.get(name) == self.opts[CONF_PROXMOX_CLUSTERS].get(name)
            }
            self._force_sweep = True
        if old_zabbix != self.opts[CONF_ZABBIX]:
            self._zabbix = ZabbixSnapshot()
            self._last_zabbix_poll = None
            self._atlas.scopes.pop("zabbix", None)
        if old_utmstack != self.opts[CONF_UTMSTACK]:
            self._utmstack = ObservationSnapshot()
            self._last_utmstack_poll = None
            self._atlas.scopes.pop("utmstack", None)
        if old_fgt_token != self.opts[CONF_FGT_TOKEN]:
            self._atlas.scopes.pop("fortinet", None)
        for name in old_proxmox.keys() | self.opts[CONF_PROXMOX_CLUSTERS].keys():
            if old_proxmox.get(name) != self.opts[CONF_PROXMOX_CLUSTERS].get(name):
                self._atlas.scopes.pop(f"proxmox:{name}", None)

    def request_sweep(self, probe: bool = False) -> None:
        """Run a discovery sweep (and optionally an SNMP probe) on the next update."""
        self._force_sweep = True
        self._force_probe = self._force_probe or probe

    def _save(self) -> None:
        self._store.async_delay_save(self._stored, 10)

    def _stored(self) -> dict[str, Any]:
        return {"seen": self._seen, "initialized": self._initialized, "hub_parent": self._topology.hub_parent}

    async def async_shutdown(self) -> None:
        """Write what NetOrbit knows right away on unload, so a reload starts from it."""
        await super().async_shutdown()
        await self._store.async_save(self._stored())
        await self._atlas_store.async_save(self._atlas.payload())

    # ----- scan progress ---------------------------------------------------------

    @property
    def first_scan_done(self) -> bool:
        """True once a full sweep has finished on this install. Saved, so it survives restarts."""
        return self._initialized

    @property
    def last_scan(self) -> str | None:
        return self._last_sweep.isoformat() if self._last_sweep else None

    @callback
    def async_add_scan_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Call update when the scan progress changes. Returns a function that stops it."""
        self._scan_listeners.append(update)

        def remove() -> None:
            if update in self._scan_listeners:
                self._scan_listeners.remove(update)

        return remove

    @callback
    def set_scan(self, notify: bool = True, **changes: Any) -> None:
        """Update the scan progress. Only the summary sensor listens, and only a few times per sweep."""
        if "phase" in changes and changes["phase"] in SCAN_PHASES:
            changes.setdefault("progress", SCAN_PHASES[changes["phase"]])
        self.scan.update(changes)
        if notify:
            for update in list(self._scan_listeners):
                update()

    async def async_background_sweep(self) -> None:
        """The first sweep after setup. It runs once setup has finished, so Home Assistant's
        startup doesn't wait for it, then refreshes the map with what it found."""
        try:
            await self._sweep(dt_util.utcnow())
        except OSError as err:
            _LOGGER.warning("NetOrbit: network scan failed: %s", err)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("NetOrbit: network scan failed")
        # Draw what was found. If the scan failed, don't try again straight away: the regular
        # update retries it.
        self.defer_sweep = True
        try:
            await self.async_refresh()
        finally:
            self.defer_sweep = False

    # ----- update ------------------------------------------------------------

    async def _async_update_data(self) -> NetOrbitData:
        now = dt_util.utcnow()
        due = self._last_sweep is None or now - self._last_sweep >= timedelta(seconds=self.opts[CONF_DISCOVERY_INTERVAL])
        # A sweep someone asked for always runs (after any sweep in progress). A sweep that is
        # merely due waits while setup is running and while another sweep is still going, so the
        # ping round keeps going in the meantime.
        sweep_due = self._force_sweep or (due and not self.defer_sweep and not self._sweep_lock.locked())
        if self._privileged is None:
            raise UpdateFailed("ICMP sockets are not permitted on this system")
        try:
            if sweep_due:
                await self._sweep(now)
            observations = []
            self._controller_ips = unifi_network(self.hass, now.timestamp(), address_observations=observations)[1]
            for mac, ip, source, stamp in observations:
                key = self._legacy_mac_keys.get(mac, mac)
                if key in self._seen or key in self.opts[CONF_DEVICES]:
                    rec = self._seen.setdefault(key, {"mac": mac, "first_seen": now.isoformat()})
                    note_address(rec, ip, source, datetime.fromtimestamp(stamp, UTC))
            alive = await self._ping_tracked(now)
        except OSError as err:
            raise UpdateFailed(f"Network error: {err}") from err

        self._note_internet(now, [k for k, _ in alive if k.startswith(f"{INTERNET_KEY}:")])
        alive = [(k, ip) for k, ip in alive if not k.startswith(f"{INTERNET_KEY}:")]
        alive = [(k, ip) for k, ip in alive if not self._answered_by_another(k, ip)]
        if self.opts.get(CONF_CONTROLLER_PRESENCE, True):
            alive += self._controller_alive({k for k, _ in alive})
        for key, ip in alive:
            rec = self._seen.setdefault(key, {"first_seen": now.isoformat()})
            rec["last_seen"] = now.isoformat()
            if ip and (key.startswith("hub:") or not rec.get("ip")):
                rec["ip"] = ip
        self._controller_ap = client_access_points(self.hass)
        self._refresh_unifi_wireless(dt_util.utcnow())
        if self.opts[CONF_ZABBIX]:
            await self._read_zabbix()
        if self.opts[CONF_UTMSTACK]:
            await self._read_utmstack()
        self._save()
        self._alive_keys = {k for k, _ in alive}
        data = self._build(now, self._alive_keys)
        data.last_refresh = dt_util.utcnow().isoformat()
        self._fire_transitions(data)
        return data

    @callback
    def async_rebuild(self) -> None:
        """Redraw the map from what NetOrbit already knows, without pinging.

        Used after a settings change (moving a device, adding a hub) so the map updates at once,
        including devices that a new hub's switch port now places under it.
        A full ping round can take a couple of seconds when some devices don't answer.
        """
        if self.data is None:
            return
        now = dt_util.utcnow()
        if self._tables:
            # Hubs may have changed (a device made a hub, a hub removed), so work the layout out
            # again from the switch tables already in memory. No network traffic.
            self._infer_layout(now)
            self._save()
        data = self._build(now, self._alive_keys)
        data.last_refresh = self.data.last_refresh
        self.async_set_updated_data(data)

    async def _sweep(self, now: datetime) -> None:
        """Ping every address, read ARP, then work out hubs and layout."""
        from icmplib import async_multiping  # noqa: PLC0415

        async with self._sweep_lock, self._scanning():
            self._force_sweep = False
            hosts = self._all_hosts()
            results = await async_multiping(
                hosts, count=1, timeout=SWEEP_TIMEOUT, concurrent_tasks=128, privileged=self._privileged
            )
            replied = {h.address for h in results if h.is_alive}
            gateway = self.config_entry.data[CONF_GATEWAY]
            self.set_scan(phase="arp", found=len(replied - {gateway}))
            arp = await self.hass.async_add_executor_job(_read_arp)
            # A machine never has an ARP entry for its own address, so add the host Home
            # Assistant runs on from its own network adapters.
            local = await self._local_addresses()
            arp.update(local)
            ignored = set(self.opts[CONF_IGNORED])
            first_run = not self._initialized
            fresh: list[str] = []
            host_set = self._subnet_set(hosts)
            verified_lan = defaultdict(list)
            for ip, mac in arp.items():
                if ip in host_set and (ip in replied or ip in local):
                    verified_lan[mac].append(ip)
            # Devices on a subnet Home Assistant reaches only through the router never get an ARP entry here. The
            # UniFi controller knows their MACs, so take them from it (only where ARP has nothing).
            for ip, mac in unifi_client_ips(self.hass).items():
                if ip in host_set and ip not in arp:
                    arp[ip] = mac
            # And so does the FortiGate, for every subnet it routes (from its last read).
            for ip, (mac, _intf) in self._fgt_arp.items():
                if ip in host_set and ip not in arp:
                    arp[ip] = mac

            # One IP per MAC. Right after a DHCP change the ARP table can still hold the old
            # address too, so prefer the address that actually answered.
            mac_ip: dict[str, str] = {}
            for ip, mac in sorted(arp.items(), key=lambda kv: _ip_sort(kv[0])):
                if ip not in host_set:
                    continue
                if mac not in mac_ip or (ip in replied and mac_ip[mac] not in replied):
                    mac_ip[mac] = ip

            opts = manage.copy_options(self.opts)
            changed = self._follow_dhcp(opts, mac_ip, arp, now)

            for mac, ip in sorted(mac_ip.items(), key=lambda kv: _ip_sort(kv[1])):
                if self.opts[CONF_IGNORE_RANDOM_MAC] and is_random_mac(mac):
                    continue
                key = self._legacy_mac_keys.get(mac, mac)
                rec = self._seen.get(key)
                if rec is None:
                    rec = self._seen[key] = {"first_seen": now.isoformat(), "discovered": True}
                    if key not in ignored and not self._is_hub_address(mac, ip):
                        fresh.append(key)
                rec["mac"] = mac
                for observed_ip in verified_lan[mac]:
                    note_address(rec, observed_ip, "local_arp", now)
                if ip in local:
                    rec["local"] = True
                if rec.get("ip") and rec["ip"] != ip:
                    rec["ip_changes"] = rec.get("ip_changes", 0) + 1
                    rec["ip_changed_at"] = now.isoformat()
                rec["ip"] = ip
                if ip in replied and self._device_address(key, now).ip == ip:
                    rec["last_seen"] = now.isoformat()
            fresh += self._discover_unifi_clients(set(mac_ip), set(arp), ignored, now)
            if changed:
                self._commit(opts)

            # Everything that answered or that the router has an address for, apart from the router.
            self.set_scan(phase="names", found=len((replied | set(mac_ip.values())) - {gateway}))
            await self._lookup_vendors()
            await self._resolve_names(now)
            self._registry = registry_by_mac(self.hass)
            self._tracker_names = tracker_names_by_mac(self.hass)
            self._ping_names = ping_names_by_ip(self.hass)
            if self.opts[CONF_SNMP_ENABLED]:
                self.set_scan(phase="snmp")
                await self._snmp_probe(now, replied | set(arp))
            await self._detect_hubs()
            if self.opts[CONF_SNMP_ENABLED] and self.opts.get(CONF_SNMP_COMMUNITY):
                # Gear that detection just suggested may only answer to the custom community.
                # Ask it now, then look again, so it doesn't wait for the next sweep.
                before = set(self._community_asked)
                await self._snmp_probe(now, replied | set(arp))
                if self._community_asked != before:
                    await self._detect_hubs()
            # Read tables after detection so switches found in this sweep count straight away.
            self._tables = await self._read_tables()
            await asyncio.gather(self._read_fortigate(), self._read_proxmox())
            self._ap_clients = await self._read_ap_clients() if self.opts[CONF_SNMP_ENABLED] else {}
            self.set_scan(phase="layout")
            self._infer_layout(now)

            self._last_sweep = now
            self._initialized = True
            self._save()

            if not first_run:
                for key in fresh:
                    rec = self._seen[key]
                    self.hass.bus.async_fire(
                        EVENT_NEW_DEVICE,
                        {"mac": rec.get("mac"), "ip": rec.get("ip"), "name": self._discovered_name(key, rec)},
                    )

    def _discover_unifi_clients(self, found: set[str], addresses: set[str], ignored: set[str], now: datetime) -> list[str]:
        """Add clients the UniFi controller lists on a hub of this map that the scan can't see. Returns the new keys.

        A network at another site, or one Home Assistant doesn't scan, is only visible to its controller. A client with no
        address is usually a bridge or capture port of something else, and Proxmox already lists its own interfaces.
        """
        hub_macs = {mac.lower() for mac in self._hub_macs().values()}
        root = self.data.nodes.get(f"hub:{ROOT_HUB_ID}") if self.data else None
        virtual = {
            mac for row in (root.relationship_evidence if root else None) or ()
            if row["relationship_type"] in ("virtual_interface", "virtual_host_interface") and (mac := normalize_mac(row["context"].get("mac")))
        }
        fresh = []
        for client in unifi_connected_clients(self.hass, now.timestamp()):
            mac, key = client["mac"], self._legacy_mac_keys.get(client["mac"], client["mac"])
            rec = self._seen.get(key)
            if rec is not None and client["name"]:
                rec["controller_name"] = client["name"]
            # Two sites can use the same addresses. The device the scan found at one keeps it.
            if mac in found or client["ip"] in addresses or client["through"].lower() not in hub_macs or self._is_hub_address(mac, None):
                continue
            if self.opts[CONF_IGNORE_RANDOM_MAC] and is_random_mac(mac):
                continue
            if rec is None and (not client["ip"] or mac in virtual):
                continue
            if rec is None:
                rec = self._seen[key] = {"first_seen": now.isoformat(), "controller_name": client["name"]}
                if key not in ignored:
                    fresh.append(key)
            rec.update(mac=mac, discovered=True, last_seen=now.isoformat())
            if client["ip"]:
                rec["ip"] = client["ip"]
        return fresh

    async def _local_addresses(self) -> dict[str, str]:
        """{ip: mac} for this machine's own addresses inside the watched subnet.

        Adapters outside the subnet are skipped, so a container on a Docker bridge network
        doesn't add its own bridge address.
        """
        try:
            from homeassistant.components import network  # noqa: PLC0415

            adapters = await network.async_get_adapters(self.hass)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("NetOrbit: can't read network adapters: %s", err)
            return {}
        nets = [ipaddress.ip_network(s, strict=False) for s in self.subnets]
        wanted: dict[str, str] = {}
        for adapter in adapters:
            for addr in adapter.get("ipv4") or []:
                try:
                    if any(ipaddress.ip_address(addr["address"]) in net for net in nets):
                        wanted[addr["address"]] = adapter["name"]
                except (KeyError, ValueError):
                    continue
        if not wanted:
            return {}

        def read() -> dict[str, str]:
            out = {}
            for ip, name in wanted.items():
                mac = normalize_mac(_iface_mac(name))
                if mac:
                    out[ip] = mac
            return out

        return await self.hass.async_add_executor_job(read)

    @asynccontextmanager
    async def _scanning(self) -> AsyncIterator[None]:
        """Show a sweep as running on the summary sensor while it runs."""
        self.set_scan(scanning=True, phase="ping", found=0)
        try:
            yield
        except BaseException:
            self.set_scan(scanning=False, phase=None)
            raise
        # The update that follows every sweep pushes this together with the new map.
        self.set_scan(notify=False, scanning=False, phase=None, progress=100)

    def _follow_dhcp(self, opts: dict[str, Any], mac_ip: dict[str, str], arp: dict[str, str], now: datetime) -> bool:
        """Keep hubs and hand-added devices pointed at the right address when DHCP moves them.

        * A hub with a known MAC follows that MAC to its new IP.
        * A hub without a known MAC learns it from its IP once.
        * A device added by IP ("ip:x") is re-keyed to its MAC as soon as we learn it, so its
          name, icon and placement survive the next DHCP change.
        """
        changed = False
        for hub in opts[CONF_HUBS]:
            seen_key = f"hub:{hub['id']}"
            rec = self._seen.setdefault(seen_key, {"first_seen": now.isoformat()})
            mac = hub.get("mac") or rec.get("mac")
            if mac:
                rec["mac"] = mac
                new_ip = mac_ip.get(mac)
                if new_ip and hub.get("host") and new_ip != hub["host"]:
                    _LOGGER.info("NetOrbit: %s moved from %s to %s", hub.get("name"), hub["host"], new_ip)
                    hub["host"] = new_ip
                    rec["ip_changes"] = rec.get("ip_changes", 0) + 1
                    rec["ip_changed_at"] = now.isoformat()
                    changed = True
                if not hub.get("mac"):
                    hub["mac"] = mac
                    changed = True
            elif hub.get("host") and arp.get(hub["host"]):
                rec["mac"] = arp[hub["host"]]
                hub["mac"] = rec["mac"]
                changed = True

        for key in [k for k in opts[CONF_DEVICES] if k.startswith("ip:")]:
            ip = key[3:]
            mac = arp.get(ip)
            if not mac or (self.opts[CONF_IGNORE_RANDOM_MAC] and is_random_mac(mac)):
                continue
            mac = self._legacy_mac_keys.get(mac, mac)
            cfg = opts[CONF_DEVICES].pop(key)
            cfg.pop("host", None)
            merged = {**cfg, **opts[CONF_DEVICES].get(mac, {})}
            opts[CONF_DEVICES][mac] = merged
            old = self._seen.pop(key, {})
            rec = self._seen.setdefault(mac, {"first_seen": old.get("first_seen") or now.isoformat(), "discovered": True})
            for f in ("last_seen", "first_seen"):
                if old.get(f) and (not rec.get(f) or (f == "last_seen" and old[f] > rec[f])):
                    rec[f] = old[f]
            if key in opts[CONF_IGNORED]:
                opts[CONF_IGNORED].remove(key)
                opts[CONF_IGNORED].append(mac)
            changed = True
        return changed

    def _commit(self, opts: dict[str, Any]) -> None:
        """Save options NetOrbit changed itself, without triggering a second refresh."""
        self.opts = opts
        self.internal_update = True
        self.hass.config_entries.async_update_entry(self.config_entry, options=opts)

    # ----- FortiGate ---------------------------------------------------------------

    async def _fortigate_get(self, path: str) -> Any:
        """GET one FortiGate API path with the read-only token. Raises on any failure."""
        import aiohttp  # noqa: PLC0415
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        host = str(self.opts.get(CONF_FGT_HOST) or "").strip().rstrip("/")
        base = host if host.startswith(("https://", "http://")) else f"https://{host}"
        session = async_get_clientsession(self.hass, verify_ssl=bool(self.opts.get(CONF_FGT_VERIFY)))
        headers = {"Authorization": f"Bearer {self.opts.get(CONF_FGT_TOKEN)}", "Accept": "application/json"}
        async with session.get(
            base + path, headers=headers, timeout=aiohttp.ClientTimeout(total=15), allow_redirects=False,
        ) as resp:
            resp.raise_for_status()
            if resp.status >= 300:
                raise ValueError("FortiGate API returned a redirect")
            return await bounded_json(resp) if "?" in path else await resp.json(content_type=None)

    def _clear_fortigate(self) -> None:
        for hub_id in self._forti_hubs.values():
            self._tables.pop(hub_id, None)
            self._port_info.pop(hub_id, None)
        self._forti, self._forti_hubs = {}, {}
        self._fgt_ports, self._fgt_neighbors, self._fgt_arp = {}, [], {}
        self._fgt_arp_present = (None, set())
        self._forti_reads.clear()
        self._forti_counters.clear()
        self._forti_logical_reads.clear()
        self._fgt_arp_path = None

    async def _read_proxmox(self) -> None:
        connections = proxmox_connections(self.opts[CONF_PROXMOX_CLUSTERS])
        if not connections:
            self._proxmox = {}
            return
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        session = async_get_clientsession(self.hass, verify_ssl=True)
        now = dt_util.utcnow().isoformat()

        async def collect(name, connection):
            tls = CollectorTLS("Proxmox")
            connection = replace(connection, ssl_context=await tls.prepare(self.hass, connection.ca_file))

            async def get(path):
                return await tls.read(proxmox_get, session, connection, path)

            return await collect_proxmox(get, self._proxmox.get(name, ProxmoxSnapshot()), now)

        results = await asyncio.gather(*(collect(name, connection) for name, connection in connections.items()))
        if connections == proxmox_connections(self.opts[CONF_PROXMOX_CLUSTERS]):
            self._proxmox = dict(zip(connections, results, strict=True))

    def _zabbix_connection(self):
        opts = self.opts[CONF_ZABBIX]
        if not opts:
            return None
        try:
            return zabbix_connection(opts.get("url"), opts.get("token"), opts.get("interval"), opts.get("ca_file"))
        except ValueError:
            return None

    async def _read_zabbix(self) -> None:
        connection = self._zabbix_connection()
        if connection is None:
            return
        tick = asyncio.get_running_loop().time()
        if self._last_zabbix_poll is not None and tick - self._last_zabbix_poll < connection.interval:
            return
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        session = async_get_clientsession(self.hass, verify_ssl=True)
        self._last_zabbix_poll = tick
        tls = CollectorTLS("Zabbix")
        connection = replace(connection, ssl_context=await tls.prepare(self.hass, connection.ca_file))

        get = self._zabbix_reader(tls, session, connection)
        snapshot = await collect_zabbix(get, self._zabbix, dt_util.utcnow().isoformat())
        if connection == self._zabbix_connection():
            self._zabbix = snapshot

    @staticmethod
    def _zabbix_reader(tls: CollectorTLS, session, connection):
        async def get(method, params):
            result = await tls.read(zabbix_get, session, connection, method, params)
            if result is None and (tls.reported or tls.unavailable):
                raise ZabbixReadError("tls_verification_failed")
            return result

        return get

    async def async_item_history(self, item_id: str, hours: int) -> dict[str, Any]:
        """History for one item the Atlas already shows. Other item IDs are refused."""
        connection = self._zabbix_connection()
        item = next((row for row in self._zabbix.items.data or () if row["item_id"] == item_id), None)
        if connection is None or item is None or item["value"] is None:
            return {"item_id": item_id, "points": [], "status": "failed", "reason": "item_not_collected"}
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        async with self._history_slot:
            tls = CollectorTLS("Zabbix")
            connection = replace(connection, ssl_context=await tls.prepare(self.hass, connection.ca_file))
            session = async_get_clientsession(self.hass, verify_ssl=True)
            return await item_history(self._zabbix_reader(tls, session, connection), item, hours, dt_util.utcnow())

    def _utmstack_connection(self):
        opts = self.opts[CONF_UTMSTACK]
        if not opts:
            return None
        try:
            return utmstack_connection(opts.get("url"), opts.get("api_key"), opts.get("interval"), opts.get("ca_file"), opts.get("version", "12"))
        except ValueError:
            return None

    async def _read_utmstack(self) -> None:
        connection = self._utmstack_connection()
        if connection is None:
            return
        tick = asyncio.get_running_loop().time()
        if self._last_utmstack_poll is not None and tick - self._last_utmstack_poll < connection.interval:
            return
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415

        self._last_utmstack_poll = tick
        session = async_get_clientsession(self.hass, verify_ssl=True)
        tls = CollectorTLS("UTMStack")
        connection = replace(connection, ssl_context=await tls.prepare(self.hass, connection.ca_file))

        async def search(body):
            result = await tls.read(utmstack_search, session, connection, body)
            if result is None and (tls.reported or tls.unavailable):
                raise UtmstackReadError("tls_verification_failed")
            return result

        snapshot = await collect_utmstack(search, self._utmstack, dt_util.utcnow(), connection.version, api_key=connection.api_key)
        if connection == self._utmstack_connection():
            self._utmstack = snapshot

    async def _read_fortigate_endpoint(self, path: str, result_type: type) -> Any:
        try:
            data = await self._fortigate_get(path)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("NetOrbit: FortiGate endpoint %s failed: %s", path.partition("?")[0], type(err).__name__)
            return None
        return data if valid_monitor_response(data, result_type) else None

    async def _read_fortigate_logical(
        self, host: str, token: str, scopes: tuple[str, ...],
    ) -> dict[tuple[str, str | None], list[dict[str, Any]] | None]:
        requested = [(source, vdom) for vdom in scopes or (None,) for source in LOGICAL_READS]
        results = dict.fromkeys(requested)
        slots = asyncio.Semaphore(4)

        async def read(source: str, vdom: str | None) -> None:
            async with slots:
                if (host, token) != (self.opts[CONF_FGT_HOST], self.opts[CONF_FGT_TOKEN]):
                    return
                payload = await self._read_fortigate_endpoint(logical_read_path(source, vdom), list)
                results[source, vdom] = parse_fortigate_logical(source, payload, vdom)

        try:
            async with asyncio.timeout(15), asyncio.TaskGroup() as group:
                for source, vdom in requested:
                    group.create_task(read(source, vdom))
        except TimeoutError:
            pass
        return results

    async def _read_fortigate(self) -> None:
        """Refresh independent FortiGate snapshots. Each failed read keeps its last complete result."""
        host, token = self.opts[CONF_FGT_HOST], self.opts[CONF_FGT_TOKEN]
        if not host or not token:
            return
        scopes = tuple(self.opts[CONF_FGT_VDOMS])
        endpoints = {INTERFACES_PATH: dict, LLDP_PATH: list, STATUS_PATH: list, DEVICES_PATH: list}
        *results, logical = await asyncio.gather(
            *(self._read_fortigate_endpoint(p, t) for p, t in endpoints.items()),
            self._read_fortigate_logical(host, token, scopes),
        )
        reads = dict(zip(endpoints, results, strict=True))
        arp = None
        arp_paths = dict.fromkeys((self._fgt_arp_path, *ARP_PATHS)) if self._fgt_arp_path else ARP_PATHS
        for path in arp_paths:
            arp = await self._read_fortigate_endpoint(path, list)
            if arp is not None:
                break
        if (host, token) != (self.opts[CONF_FGT_HOST], self.opts[CONF_FGT_TOKEN]):
            return
        self._fgt_arp_path = path if arp is not None else None
        if arp is None and not self._fgt_arp_warned:
            _LOGGER.warning("NetOrbit: couldn't read the FortiGate's ARP table")
            self._fgt_arp_warned = True
        if arp is not None:
            self._fgt_arp_present = (dt_util.utcnow(), {mac.lower() for _, mac, _ in fortigate_arp_rows(arp)})
        now = dt_util.utcnow().isoformat()
        if scopes == tuple(self.opts[CONF_FGT_VDOMS]):
            self._forti_logical_reads = {
                key: self._forti_logical_reads.get(key, ObservationSnapshot()).with_result(rows, now)
                for key, rows in logical.items()
            }
        payloads = {}
        for endpoint, data in {**reads, ARP_PATHS[0]: arp}.items():
            snapshot = self._forti_reads.setdefault(endpoint, ObservationSnapshot())
            snapshot.update(data, now)
            payloads[endpoint] = snapshot.data
        if reads[STATUS_PATH] is None or reads[DEVICES_PATH] is None:
            if not self._forti_warned:
                _LOGGER.warning("NetOrbit: couldn't read FortiSwitches from the FortiGate")
                self._forti_warned = True
        else:
            self._forti_warned = False
        self._fgt_ports, self._fgt_neighbors = parse_fortigate_ports(payloads[INTERFACES_PATH], payloads[LLDP_PATH])
        self._fgt_arp = {
            ip: (mac, self._fgt_ports.get(fortigate_port_index(self._fgt_ports, interface), {}).get("name", interface))
            for ip, mac, interface in fortigate_arp_rows(payloads[ARP_PATHS[0]])
        }
        self._forti = parse_fortiswitches(payloads[STATUS_PATH], payloads[DEVICES_PATH])
        if reads[STATUS_PATH] is None:
            for sample in self._forti_counters.values():
                sample.active = False
                sample.rates.clear()
                sample.transitions.clear()
                sample.interval = None
        else:
            self._forti_counters = {
                key: SwitchCounterSample.update(self._forti_counters.get(key), info, now, switch.connected)
                for switch in self._forti.values()
                for name, info in switch.interfaces.items()
                for key in (fortiswitch_interface_id(switch.serial, name),)
            }
        self._sync_forti_hubs()
        for serial, hub_id in self._forti_hubs.items():
            sw = self._forti.get(serial)
            if sw is None:
                continue
            self._tables[hub_id] = dict(sw.table)
            self._port_info[hub_id] = {p: dict(info) for p, info in sw.ports.items()}

    def _sync_forti_hubs(self) -> None:
        """Make each FortiSwitch a hub (once), under the FortiGate or the switch it hangs off. One removed by hand
        stays removed."""
        opts = manage.copy_options(self.opts)
        dismissed = {value.casefold() for value in opts.get(CONF_DISMISSED_HUBS, [])}
        by_serial = {h["forti_serial"].casefold(): h for h in opts[CONF_HUBS] if h.get("forti_serial")}
        changed = False
        # Parents first, so a switch's parent hub exists before it.
        order = sorted(self._forti.values(), key=lambda s: _forti_depth(self._forti, s.serial))
        ids = Counter(sw.switch_id.casefold() for sw in order if sw.switch_id)
        hubs: dict[str, str] = {}
        firewall = self._fortigate_address()
        firewall_hubs = []
        for hub in opts[CONF_HUBS]:
            record = self._hub_record(hub)
            if firewall and any(identity(firewall) == identity(value) for value in (
                hub.get("host"), record.get("fqdn"), record.get("hostname"),
            ) if value):
                firewall_hubs.append(hub["id"])
        gateway = firewall_hubs[0] if len(firewall_hubs) == 1 else ROOT_HUB_ID
        for sw in order:
            if f"fortiswitch:{sw.serial}".casefold() in dismissed:
                continue
            parent = hubs.get(sw.parent, gateway) if sw.parent else gateway
            hub = by_serial.get(sw.serial.casefold())
            if hub is None and sw.switch_id and ids[sw.switch_id.casefold()] == 1:
                hub = by_serial.get(sw.switch_id.casefold())
                if hub is not None:
                    hub["forti_serial"] = sw.serial
                    changed = True
            if hub is None:
                made = manage.add_hub(opts, sw.name, "switch", parent=parent, source="fortigate")
                hub = manage.hub_by_id(opts, made["hub"])
                hub["forti_serial"] = sw.serial
                hub["fields"] = {k: v for k, v in (("Serial", sw.serial), ("Management IP", sw.ip), ("FortiOS", sw.os_version)) if v}
                changed = True
            if hub.get("source") == "fortigate" and (hub.get("parent") != parent or not hub.get("parent_locked")):
                hub["parent"], hub["parent_locked"] = parent, True
                changed = True
            hubs[sw.serial] = hub["id"]
        reported_ids = set(by_serial) | {sw.serial.casefold() for sw in order}
        reported_ids.update(sw.switch_id.casefold() for sw in order if sw.switch_id)
        for (source, _), snapshot in self._forti_logical_reads.items():
            if source != "fortiswitch_port_config" or snapshot.status.status != "success":
                continue
            for row in snapshot.data or ():
                serial = row["serial"]
                if serial.casefold() in reported_ids or f"fortiswitch:{serial}".casefold() in dismissed:
                    continue
                name = switch_name(serial, None, None)
                made = manage.add_hub(opts, name, HUB_SWITCH, source="fortigate")
                hub = manage.hub_by_id(opts, made["hub"])
                hub["forti_serial"] = serial
                hub["fields"] = {"Serial": serial}
                reported_ids.add(serial.casefold())
                changed = True
        self._forti_hubs = hubs
        if changed:
            self._commit(opts)

    def _answered_by_another(self, key: str, ip: str | None) -> bool:
        """Whether the ping reply came from the device that has this device's old address now, going by the FortiGate's ARP."""
        read_at, _ = self._fgt_arp_present
        mac, owner = normalize_mac((self._seen.get(key) or {}).get("mac")), self._fgt_arp.get(ip or "")
        if key.startswith("hub:") or not mac or owner is None or read_at is None:
            return False
        limit = max(timedelta(minutes=10), 2 * timedelta(seconds=self.opts[CONF_DISCOVERY_INTERVAL]))
        return dt_util.utcnow() - read_at <= limit and normalize_mac(owner[0]) not in (None, mac)

    def _controller_alive(self, pinged: set[str]) -> list[tuple[str, str | None]]:
        """Devices and hubs that didn't answer the ping but the UniFi controller reports as connected, or that the
        FortiGate has in its latest ARP table: it drops a device that stops answering ARP within minutes."""
        online = set(unifi_online_macs(self.hass))
        read_at, macs = self._fgt_arp_present
        limit = max(timedelta(minutes=10), 2 * timedelta(seconds=self.opts[CONF_DISCOVERY_INTERVAL]))
        if read_at is not None and timedelta(0) <= dt_util.utcnow() - read_at <= limit:
            online |= macs
        if not online:
            return []
        out: list[tuple[str, str | None]] = []
        for key, rec in self._seen.items():
            mac = rec.get("mac")
            if key in pinged or not mac or mac.lower() not in online:
                continue
            out.append((key, None))
        for hub_id, mac in self._hub_macs().items():
            key = f"hub:{hub_id}"
            if key not in pinged and mac.lower() in online and not any(k == key for k, _ in out):
                out.append((key, None))
        return out

    @property
    def subnets(self) -> list[str]:
        """The subnet set up first, then any others added in Settings."""
        return [self.subnet] + [s for s in self.opts.get(CONF_EXTRA_SUBNETS) or [] if s != self.subnet]

    def _all_hosts(self) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for net in self.subnets:
            for host in subnet_hosts(net):
                if host not in seen:
                    seen.add(host)
                    out.append(host)
        return out

    def _subnet_set(self, hosts: list[str]) -> set[str]:
        key = tuple(self.subnets)
        cached = getattr(self, "_hosts_cache", None)
        if cached is None or cached[0] != key:
            cached = (key, set(hosts))
            self._hosts_cache = cached
        return cached[1]

    async def _lookup_vendors(self) -> None:
        todo = [rec for rec in self._seen.values() if rec.get("mac") and "vendor" not in rec]
        if not todo:
            return
        try:
            import aiooui  # noqa: PLC0415

            if not aiooui.is_loaded():
                await aiooui.async_load()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Vendor lookup unavailable: %s", err)
            return
        for rec in todo:
            mac = rec["mac"]
            rec["vendor"] = None if is_random_mac(mac) else pretty_vendor(aiooui.get_vendor(mac[:8].upper()))

    async def _resolve_names(self, now: datetime) -> None:
        """Reverse DNS, then Bonjour, for devices we have no recent hostname for."""
        todo = []
        for key, rec in self._seen.items():
            ip = rec.get("ip") if key.startswith("hub:") else self._device_address(key, now).ip
            checked = rec.get("dns_checked")
            if not ip:
                continue
            fresh = rec.get("dns_version") == NAME_LOOKUP_VERSION
            if fresh and checked and rec.get("dns_ip", rec.get("ip")) == ip and now - datetime.fromisoformat(checked) < DNS_REFRESH:
                continue
            todo.append((key, ip))
        sem = asyncio.Semaphore(16)

        async def one(key: str, ip: str) -> None:
            async with sem:
                try:
                    name = await asyncio.wait_for(
                        self.hass.async_add_executor_job(_reverse_dns, ip), DNS_TIMEOUT
                    )
                except (TimeoutError, asyncio.TimeoutError):
                    name = None
                host = short_hostname(name)
                fqdn = name.strip().rstrip(".") if host and name else None
                if not host:
                    # Many routers don't publish local names. Ask the device itself over Bonjour.
                    host = mdns_label(await mdns_name(ip))
                rec = self._seen[key]
                changed_address = rec.get("dns_ip", rec.get("ip")) != ip
                rec["dns_checked"] = now.isoformat()
                rec["dns_version"] = NAME_LOOKUP_VERSION
                rec["dns_ip"] = ip
                if host:
                    rec["hostname"] = host
                elif changed_address:
                    rec.pop("hostname", None)
                if fqdn:
                    rec["fqdn"] = fqdn
                else:
                    rec.pop("fqdn", None)

        await asyncio.gather(*(one(k, ip) for k, ip in todo))

    # ----- SNMP ----------------------------------------------------------------

    def _communities(self) -> list[str]:
        custom = (self.opts.get(CONF_SNMP_COMMUNITY) or "").strip()
        out = [custom] if custom else []
        if SNMP_DEFAULT_COMMUNITY not in out:
            out.append(SNMP_DEFAULT_COMMUNITY)
        return out

    def _community_hosts(self, hub_ips: set[str]) -> set[str]:
        """IPs allowed to receive a custom SNMP community: hubs, suggested hubs, and network-gear makers."""
        out = {ip for ip in hub_ips if ip}
        out |= {s.get("ip") for s in self._suggestions if s.get("ip")}
        for rec in self._seen.values():
            vendor = (rec.get("vendor") or "").lower()
            if rec.get("ip") and any(v in vendor for v in NETWORK_VENDORS):
                out.add(rec["ip"])
        return out

    async def _snmp_probe(self, now: datetime, live_ips: set[str]) -> None:
        """Hourly: ask every live host whether it speaks SNMP and keeps a MAC table."""
        probe_due = (
            self._force_probe
            or self._last_snmp_probe is None
            or now - self._last_snmp_probe >= timedelta(seconds=SNMP_PROBE_INTERVAL_S)
        )
        by_ip = {rec.get("ip"): key for key, rec in self._seen.items() if rec.get("ip")}
        hub_hosts = {h.get("host"): f"hub:{h['id']}" for h in self.opts[CONF_HUBS] if h.get("host")}
        trusted = self._community_hosts(set(hub_hosts))
        # Devices that just became hubs or suggestions are asked with the custom community on the
        # next sweep instead of waiting an hour.
        fresh = (trusted - self._community_asked) & (live_ips | set(hub_hosts)) if self.opts.get(CONF_SNMP_COMMUNITY) else set()
        if probe_due or fresh:
            targets = sorted(live_ips | set(hub_hosts)) if probe_due else sorted(fresh)
            if probe_due and not self._force_probe:
                # A device that didn't answer is asked again once a day. Most never will.
                self._snmp_silent = {who: at for who, at in self._snmp_silent.items() if now - at < SNMP_SILENT_INTERVAL}
                targets = [ip for ip in targets if ip in trusted or by_ip.get(ip, ip) not in self._snmp_silent]
            if probe_due:
                self._force_probe = False
                self._last_snmp_probe = now
            sem = asyncio.Semaphore(SNMP_CONCURRENCY)

            async def probe(ip: str) -> None:
                async with sem:
                    # SNMP v2c sends the community in clear text. Your own community only goes to
                    # hubs and likely network gear; everything else is only asked with the factory default.
                    comms = self._communities() if ip in trusted else [SNMP_DEFAULT_COMMUNITY]
                    for i, comm in enumerate(comms):
                        res = await self._snmp.probe(ip, comm)
                        if res:
                            for key in {by_ip.get(ip), hub_hosts.get(ip)} - {None}:
                                rec = self._seen.setdefault(key, {"first_seen": now.isoformat()})
                                rec["snmp"] = {"descr": res.descr, "name": res.name, "bridge": res.bridge, "object_id": res.object_id, "community": "custom" if (comm != SNMP_DEFAULT_COMMUNITY) else "default"}
                            return
                    if not (self._seen.get(by_ip.get(ip)) or {}).get("snmp"):
                        self._snmp_silent[by_ip.get(ip, ip)] = now
                    for key in {by_ip.get(ip), hub_hosts.get(ip)} - {None}:
                        if key.startswith("hub:") and (key[4:], ip) in self._snmp_fdb:
                            continue  # retry the known bridge with its last working community
                        self._seen.get(key, {}).pop("snmp", None)

            await asyncio.gather(*(probe(ip) for ip in targets))
            self._community_asked |= {ip for ip in targets if ip in trusted}

    async def _read_tables(self) -> dict[str, dict[str, int]]:
        """Read authorized SNMP hubs, keeping each source's last complete result."""
        tables: dict[str, dict[str, int]] = {}
        snapshots: dict[tuple[str, str], ObservationSnapshot[ForwardingTable]] = {}
        port_info: dict[str, dict[int, Any]] = {}
        interfaces: dict[tuple[str, str], ObservationSnapshot[InterfaceInventory]] = {}
        neighbors: dict[tuple[str, str], ObservationSnapshot[list[LldpNeighbor]]] = {}
        evidence_interfaces: dict[tuple[str, str], dict[str, InterfaceInventory]] = {}
        for hub in self.opts[CONF_HUBS] if self.opts[CONF_SNMP_ENABLED] else ():
            host = hub.get("host")
            info = self._snmp_info(hub)
            key = (hub["id"], host)
            snapshot = self._snmp_fdb.get(key)
            if not host or (not info and snapshot is None and key not in self._snmp_interfaces):
                continue
            custom = (info or {}).get("community") == "custom"
            comm = self._communities()[0] if custom else SNMP_DEFAULT_COMMUNITY
            now = dt_util.utcnow().isoformat()
            inventory = self._snmp_interfaces.get(key, ObservationSnapshot())
            lldp = self._snmp_lldp.get(key, ObservationSnapshot())
            inventory_data, lldp_data = await asyncio.gather(
                self._snmp.interface_inventory(host, comm), self._snmp.lldp_neighbors(host, comm),
            )
            if inventory_data is not None:
                inventory_data = inventory_data.with_traffic(inventory.data)
            interfaces[key] = inventory = inventory.with_result(inventory_data, now)
            neighbors[key] = lldp.with_result(lldp_data, now)
            table = None
            if info is None or info.get("bridge"):
                snapshot = snapshot or ObservationSnapshot()
                previous = snapshot.data.qbridge if snapshot.data is not None else None
                table = await self._snmp.forwarding_table(host, comm, previous)
                snapshots[key] = snapshot = snapshot.with_result(table, now)
                ports = inventory.data.legacy_ports() if inventory.data is not None else {}
                if ports or snapshot.data is not None:
                    port_info[hub["id"]] = ports
                if snapshot.data is not None and (legacy := snapshot.data.legacy_table()):
                    tables[hub["id"]] = legacy
            previous_bindings = self._snmp_evidence_interfaces.get(key, {})
            evidence_interfaces[key] = {}
            for source, data in (("snmp_fdb", table), ("snmp_lldp", lldp_data)):
                binding = previous_bindings.get(source) if data is None else inventory_data
                if binding is not None:
                    evidence_interfaces[key][source] = binding
        self._snmp_fdb, self._port_info = snapshots, port_info
        self._snmp_interfaces, self._snmp_lldp = interfaces, neighbors
        self._snmp_evidence_interfaces = evidence_interfaces
        return tables

    async def _read_ap_clients(self) -> dict[str, str]:
        """Read the Wi-Fi client list from every Grandstream access point hub: {client mac: hub id}."""
        asked: list[tuple[str, str, str]] = []
        for hub in self.opts[CONF_HUBS]:
            host = hub.get("host")
            info = self._snmp_info(hub)
            if not host or not info or info.get("bridge") or not is_grandstream(info.get("object_id"), info.get("descr")):
                continue
            comm = self._communities()[0] if info.get("community") == "custom" else SNMP_DEFAULT_COMMUNITY
            asked.append((hub["id"], host, comm))
        # Ask all the access points at once so a slow one does not hold up the others.
        results = await asyncio.gather(*(self._snmp.wireless_clients(host, comm) for _id, host, comm in asked), return_exceptions=True)
        out: dict[str, str] = {}
        for (hub_id, _host, _comm), clients in zip(asked, results):
            for mac in (clients if isinstance(clients, set) else ()):
                out.setdefault(mac, hub_id)
        return out

    def _wired_elsewhere(self, mac: str, ap_hub: str) -> bool:
        """True when a switch sees this MAC on a different port than the access point that lists it.

        A client really on the AP's Wi-Fi shows up on the same switch port as the AP. A device
        on a switch's own port is plugged in, even if the AP still lists it a while after it
        left the Wi-Fi (a laptop that was just docked)."""
        ap_mac = self._hub_macs().get(ap_hub)
        if not ap_mac:
            return False
        for table in self._tables.values():
            dev_port, ap_port = table.get(mac), table.get(ap_mac)
            if dev_port and ap_port and dev_port != ap_port:
                return True
        return False

    def _snmp_info(self, hub: dict[str, Any]) -> dict[str, Any] | None:
        info = (self._seen.get(f"hub:{hub['id']}") or {}).get("snmp")
        if info:
            return info
        mac = hub.get("mac") or (self._seen.get(f"hub:{hub['id']}") or {}).get("mac")
        return (self._seen.get(mac) or {}).get("snmp") if mac else None

    # ----- hub detection ------------------------------------------------------

    def _hub_macs(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for hub in self.opts[CONF_HUBS]:
            mac = normalize_mac(hub.get("mac") or (self._seen.get(f"hub:{hub['id']}") or {}).get("mac"))
            if mac:
                out[hub["id"]] = mac
        return out

    def _is_hub_address(self, mac: str | None, ip: str | None) -> bool:
        hub_macs = set(self._hub_macs().values())
        hub_ips = {h.get("host") for h in self.opts[CONF_HUBS] if h.get("host")}
        return bool((mac and normalize_mac(mac) in hub_macs) or (ip and ip in hub_ips))

    def _hub_for_mac(self, mac: str | None) -> str | None:
        """The hub with this MAC. A near match (a radio MAC a few off the LAN MAC) only counts
        when exactly one hub is that close; access points bought together often have
        consecutive MACs and must not be confused."""
        if not mac:
            return None
        hubs = self._hub_macs()
        for hub_id, hmac in hubs.items():
            if hmac == mac:
                return hub_id
        near = [hub_id for hub_id, hmac in hubs.items() if macs_close(hmac, mac)]
        if len(near) == 1:
            return near[0]
        # The MAC NetOrbit learned for a hub can differ from the one the controller reports (Home Assistant on another
        # VLAN learns the router's MAC for it, or none). The controller also knows each AP's IP: match on that.
        ip = self._controller_ips.get(mac)
        if ip:
            for hub in self.opts[CONF_HUBS]:
                if hub.get("host") == ip:
                    return hub["id"]
        return None

    async def _detect_hubs(self) -> None:
        """Add obvious hubs, and collect less certain ones as suggestions."""
        ssdp = await ssdp_types_by_ip(self.hass)
        dismissed = set(self.opts[CONF_DISMISSED_HUBS])
        ignored = set(self.opts[CONF_IGNORED])
        adds: list[dict[str, Any]] = []
        suggestions: list[dict[str, Any]] = []

        candidates: dict[str, dict[str, Any]] = {}
        for key, rec in self._seen.items():
            if key.startswith("hub:") or not rec.get("mac") or not rec.get("discovered") or rec.get("local"):
                continue
            candidates[rec["mac"]] = rec
        # APs that a controller integration reports clients against are hubs by definition.
        controller_aps = set(client_access_points(self.hass).values())

        for mac, rec in candidates.items():
            if mac in dismissed or mac in ignored or self._is_hub_address(mac, rec.get("ip")):
                continue
            reg = self._registry.get(mac)
            ev = self._device_evidence(rec, mac, ssdp.get(rec.get("ip") or "", []))
            if gaming_endpoint(ev) or smart_home_switch(ev):
                continue
            verdict = classify(ev)
            if mac in controller_aps:
                verdict.score += 3
                verdict.hub_type = verdict.hub_type or HUB_AP
                verdict.reasons.append("clients connect through it")
            if rec.get("ip") == self.config_entry.data[CONF_GATEWAY]:
                continue
            name = self._hub_name(mac, rec, verdict.hub_type)
            if verdict.auto and self.opts[CONF_AUTO_HUBS]:
                source = "snmp" if ev.snmp_bridge else "controller" if reg and reg.domain else "detected"
                adds.append({"name": name, "type": verdict.hub_type, "host": rec.get("ip"), "mac": mac, "source": source})
            elif verdict.suggest or (verdict.auto and not self.opts[CONF_AUTO_HUBS]):
                suggestions.append({
                    "key": mac, "mac": mac.upper(), "ip": rec.get("ip"), "name": name,
                    "type": verdict.hub_type, "reasons": verdict.reasons,
                })
        self._suggestions = suggestions

        if adds:
            opts = manage.copy_options(self.opts)
            added = []
            for a in adds:
                try:
                    manage.add_hub(opts, a["name"], a["type"], None, a["host"], a["mac"], source=a["source"])
                    added.append(a["name"])
                except manage.ManageError:
                    continue
            if added:
                _LOGGER.info("NetOrbit added hubs: %s", ", ".join(added))
                self._commit(opts)

    def _device_evidence(self, rec: dict, mac: str | None, ssdp: list[str] | None = None) -> Evidence:
        reg = self._registry.get(mac)
        snmp = rec.get("snmp") or {}
        return Evidence(
            mac=mac, ip=rec.get("ip"), hostname=rec.get("hostname"), vendor=rec.get("vendor"),
            registry_model=reg.model if reg else None, registry_name=reg.name if reg else None,
            registry_domain=reg.domain if reg else None, registry_manufacturer=reg.manufacturer if reg else None,
            snmp_bridge=bool(snmp.get("bridge")),
            snmp_descr=snmp.get("descr"), ssdp_types=ssdp or [],
            label=self._tracker_names.get(mac) or self._ping_names.get(rec.get("ip") or ""),
        )

    def _hub_name(self, mac: str, rec: dict[str, Any], hub_type: str | None) -> str:
        reg = self._registry.get(mac)
        if reg and reg.name:
            return reg.name
        if self._tracker_names.get(mac):
            return self._tracker_names[mac]
        if rec.get("ip") and self._ping_names.get(rec["ip"]):
            return self._ping_names[rec["ip"]]
        snmp_name = (rec.get("snmp") or {}).get("name")
        if snmp_name:
            return snmp_name
        if rec.get("hostname"):
            return rec["hostname"]
        kind = {HUB_AP: "access point", HUB_SWITCH: "switch", HUB_MESH: "mesh node"}.get(hub_type or "", "hub")
        vendor = rec.get("vendor")
        return f"{vendor} {kind} {mac[-5:].upper()}" if vendor else f"{kind.capitalize()} {mac[-5:].upper()}"

    def _hub_record(self, hub: dict[str, Any]) -> dict[str, Any]:
        """What the sweep knows about the hub's address: its own device record, found by MAC."""
        mac = hub.get("mac") or (self._seen.get(f"hub:{hub['id']}") or {}).get("mac")
        return (self._seen.get(mac) if mac else None) or {}

    def _hub_display_name(self, hub: dict[str, Any], rec: dict[str, Any]) -> str:
        """The stored name, or the network's DNS/Bonjour name when the stored one was made up.

        Hubs from before name_auto existed count as made up when they still carry the name
        NetOrbit would generate today (the root's "Router", a detected hub's vendor + kind + MAC).
        """
        name = hub.get("name") or hub["id"]
        if not self.opts.get(CONF_PREFER_DNS) or not rec.get("hostname"):
            return name
        auto = hub.get("name_auto")
        if auto is None:
            if hub["id"] == ROOT_HUB_ID:
                auto = name == "Router"
            elif hub.get("source", "manual") != "manual" and rec.get("mac"):
                auto = name == self._hub_name(rec["mac"], rec, hub.get("type"))
            else:
                auto = False
        return rec["hostname"] if auto else name

    def _fortigate_address(self) -> str | None:
        host = str(self.opts.get(CONF_FGT_HOST) or "").strip()
        try:
            return urlsplit(host if "://" in host else f"//{host}").hostname
        except ValueError:
            return None

    def _fortigate_is_gateway(self) -> bool:
        host = self._fortigate_address()
        hub = next(h for h in self.opts[CONF_HUBS] if h["id"] == ROOT_HUB_ID)
        own = self._hub_record(hub)
        return bool(host and any(identity(host) == identity(value) for value in (
            hub.get("host"), own.get("hostname"), own.get("fqdn"),
        ) if value))

    def _fortigate_node_key(self, nodes: dict[str, Node]) -> str:
        if self._fortigate_is_gateway():
            return f"hub:{ROOT_HUB_ID}"
        host = self._fortigate_address()
        matches = [
            node.key for node in nodes.values()
            if host and any(identity(host) == identity(value) for value in (node.ip, node.hostname, node.fqdn) if value)
        ]
        return matches[0] if len(matches) == 1 else "fortigate:configured"

    # ----- layout ----------------------------------------------------------------

    def _infer_layout(self, now: datetime) -> None:
        """Turn switch tables into hub parents and device placements, and remember them."""
        hub_macs = self._hub_macs()
        gateway_mac = hub_macs.get(ROOT_HUB_ID)
        device_macs = {k: r["mac"] for k, r in self._seen.items() if r.get("mac") and not k.startswith("hub:")}
        leaf = {h["id"] for h in self.opts[CONF_HUBS] if h.get("type") in (HUB_AP, HUB_MESH, HUB_OTHER) and h["id"] not in self._tables}
        # Parents a person has locked tell infer() which of several hubs sharing a switch port is the uplink.
        locked = {h["id"]: h["parent"] for h in self.opts[CONF_HUBS] if h.get("parent_locked") and h.get("parent") and h["parent"] != h["id"]}
        forti = set(self._forti_hubs.values())
        snmp_tables = {k: v for k, v in self._tables.items() if k not in forti}
        self._topology = infer(snmp_tables, hub_macs, gateway_mac, device_macs, ROOT_HUB_ID, leaf_hubs=leaf, hub_parents=locked)
        stamp = now.isoformat()
        for key, hub_id in self._topology.device_hub.items():
            self._seen[key]["auto"] = {"hub": hub_id, "source": PLACE_SNMP, "at": stamp}
        # The FortiGate says exactly which FortiSwitch port each MAC is on (edge ports only), so that wins.
        if forti:
            by_mac = {mac.lower(): key for key, mac in device_macs.items()}
            for serial, hub_id in self._forti_hubs.items():
                sw = self._forti.get(serial)
                for mac in sw.table if sw else ():
                    key = by_mac.get(mac)
                    if key:
                        # A plain port can lead to the FortiGate too. What is heard there is not behind this switch.
                        place = self._seen_through.get((hub_id, mac.lower()), hub_id)
                        self._topology.device_hub[key] = place
                        self._seen[key]["auto"] = {"hub": place, "source": PLACE_FORTI, "at": stamp}
        # A FortiGate port with its own subnet and one hub on it (a router or AP of its own, say): devices the
        # FortiGate sees on that port and that nothing else placed go under that hub.
        for key, hub_id in self._port_hub_placements(now).items():
            if key not in self._topology.device_hub:
                self._topology.device_hub[key] = hub_id
                self._seen[key]["auto"] = {"hub": hub_id, "source": PLACE_FORTI, "at": stamp}

    def _auto_placement(self, key: str, rec: dict[str, Any], now: datetime) -> tuple[str | None, str]:
        mac = rec.get("mac")
        ap = self._controller_ap.get(mac) if mac else None
        hub = self._hub_for_mac(ap)
        if hub:
            rec["auto"] = {"hub": hub, "source": PLACE_CONTROLLER, "at": now.isoformat()}
            return hub, PLACE_CONTROLLER
        ap_hub = self._ap_clients.get(mac) if mac else None
        if ap_hub and not self._wired_elsewhere(mac, ap_hub):
            rec["auto"] = {"hub": ap_hub, "source": PLACE_SNMP, "at": now.isoformat()}
            return ap_hub, PLACE_SNMP
        auto = rec.get("auto")
        # A device that is gone stays where it was last placed. Only one seen since then, elsewhere, loses the old place.
        seen = min(now, datetime.fromisoformat(rec["last_seen"])) if rec.get("last_seen") else now
        if auto and auto.get("at") and seen - datetime.fromisoformat(auto["at"]) < AUTO_PLACEMENT_TTL:
            return auto.get("hub"), auto.get("source", PLACE_SNMP)
        return None, PLACE_NONE

    # ----- ping ------------------------------------------------------------------

    async def _ping_tracked(self, now: datetime) -> list[tuple[str, str | None]]:
        """Ping hubs and tracked devices. Returns [(key, ip)] that answered."""
        from icmplib import async_multiping  # noqa: PLC0415

        by_ip: dict[str, list[str]] = defaultdict(list)
        for hub in self.opts[CONF_HUBS]:
            if hub.get("host"):
                by_ip[hub["host"]].append(f"hub:{hub['id']}")
        device_macs = {}
        tracked = self._tracked_addresses(now)
        for key, selection in tracked.items():
            device_macs[key] = self._device_mac(key)
            addresses = {selection.ip} if selection.ip else {row.ip for row in selection.observations}
            for ip in addresses:
                by_ip[ip].append(key)
        if self.opts[CONF_CHECK_INTERNET]:
            for ip in INTERNET_TARGETS:
                by_ip[ip].append(f"{INTERNET_KEY}:{ip}")
        if not by_ip:
            return []
        results = await async_multiping(
            list(by_ip), count=PING_COUNT, interval=0.3, timeout=PING_TIMEOUT,
            concurrent_tasks=64, privileged=self._privileged,
        )
        # The pings just refreshed ARP, so it names the MAC behind each reply. A device whose
        # old address now belongs to someone else stays offline instead of borrowing their reply.
        arp = await self.hass.async_add_executor_job(_read_arp)
        hub_macs = self._hub_macs()
        alive: list[tuple[str, str | None]] = []
        for host in results:
            if not host.is_alive:
                continue
            ip, keys = host.address, by_ip[host.address]
            macs = {}
            for key in keys:
                mac = device_macs.get(key) or normalize_mac(hub_macs.get(key.removeprefix("hub:")))
                if not mac:
                    continue
                # A ping alone proves reachability to an address. Local ARP ties its reply to an interface.
                if arp.get(ip) == mac:
                    rec = self._seen.setdefault(key, {"first_seen": now.isoformat(), "mac": mac})
                    rec["arp_ip"] = ip
                    if key in device_macs:
                        note_address(rec, ip, "local_arp", now)
                if (self._seen.get(key) or {}).get("arp_ip") == ip:
                    macs[key] = mac
                if key in tracked and tracked[key].observations:
                    if arp.get(ip) or tracked[key].ip is None:
                        macs[key] = mac
            for key in keys_answering(keys, macs, arp.get(ip)):
                if key in tracked and tracked[key].ip is None and arp.get(ip) != macs.get(key):
                    continue
                alive.append((key, ip))
        return alive

    def _note_internet(self, now: datetime, answered: list[str]) -> None:
        """Track whether the internet answers. One missed round is not enough to call it down."""
        if not self.opts[CONF_CHECK_INTERNET]:
            self._internet_up, self._internet_misses = None, 0
            return
        if answered:
            self._internet_misses = 0
            up = True
        else:
            self._internet_misses += 1
            up = False if self._internet_misses >= INTERNET_DOWN_AFTER else self._internet_up
        if up is not None and up != self._internet_up:
            self._internet_changed = now.isoformat()
        self._internet_up = up

    # ----- model ---------------------------------------------------------------

    def _device_mac(self, key: str) -> str | None:
        return normalize_mac(
            (self._seen.get(key) or {}).get("mac") or self.opts[CONF_DEVICES].get(key, {}).get("mac") or key)

    def _device_address(self, key: str, now: datetime) -> AddressSelection:
        cfg = self.opts[CONF_DEVICES].get(key, {})
        verification = manage.stored_text(cfg)["fields"].get(VERIFIED_FIELD, "") if self._device_mac(key) else ""
        return select_address(self._seen.get(key, {}), cfg.get("host"), verification, now)

    def _departed(self) -> set[str]:
        """Discovered devices that have been gone for DEPARTED_AFTER.

        Measured from the newest sighting of anything, not from now, so time Home Assistant spent off or cut off from
        the network does not count against every device at once.
        """
        if self._last_sweep is None or not self._presence_checked:
            return set()
        seen = {}
        for key, rec in self._seen.items():
            times = [at for field in ("last_seen", "monitored_at") if (at := dt_util.parse_datetime(rec.get(field) or ""))]
            if times:
                seen[key] = max(times)
        newest = max(seen.values(), default=None)
        return {key for key, at in seen.items() if newest - at > DEPARTED_AFTER}

    def _tracked_addresses(self, now: datetime) -> dict[str, AddressSelection]:
        """Resolve each tracked endpoint once using its own MAC and address evidence."""
        keys = {}
        devices = self.opts[CONF_DEVICES]
        ignored = set(self.opts[CONF_IGNORED])
        if self.opts[CONF_MODE] == MODE_AUTO:
            departed = self._departed()
            for key, rec in self._seen.items():
                if rec.get("discovered") and key not in ignored and key not in departed:
                    if self.opts[CONF_IGNORE_RANDOM_MAC] and is_random_mac(rec.get("mac")):
                        continue
                    keys[key] = None
        for key, cfg in devices.items():
            if key in ignored or not cfg.get("tracked", True):
                keys.pop(key, None)
                continue
            keys[key] = None
        # Hubs are drawn as hubs, never as devices too.
        return {key: selection for key in keys if not self._is_hub_address(
            self._device_mac(key), None if (selection := self._device_address(key, now)).observations else selection.ip)}

    def _discovered_name(self, key: str, rec: dict[str, Any]) -> str:
        mac = rec.get("mac")
        if self.opts.get(CONF_PREFER_DNS) and rec.get("hostname"):
            # The network's own name for it beats what other integrations call it.
            return rec["hostname"]
        if mac:
            reg = self._registry.get(mac)
            if reg and reg.name:
                return reg.name
            if self._tracker_names.get(mac):
                return self._tracker_names[mac]
        if rec.get("ip") and self._ping_names.get(rec["ip"]):
            return self._ping_names[rec["ip"]]
        if rec.get("hostname"):
            return rec["hostname"]
        if rec.get("local"):
            return "Home Assistant"
        if rec.get("controller_name"):
            return rec["controller_name"]
        vendor = rec.get("vendor")
        if vendor and mac:
            return f"{vendor} {mac[-5:].upper()}"
        return fallback_name(mac, rec.get("ip"))

    def _build(self, now: datetime, alive_keys: set[str]) -> NetOrbitData:
        stale_after = timedelta(hours=self.opts[CONF_STALE_HOURS])
        hub_ids = {h["id"] for h in self.opts[CONF_HUBS]}
        nodes: dict[str, Node] = {}
        sources: set[str] = set()
        fortigate_is_gateway = self._fortigate_is_gateway()

        for hub in self.opts[CONF_HUBS]:
            key = f"hub:{hub['id']}"
            rec = self._seen.get(key, {})
            if hub["id"] == ROOT_HUB_ID:
                parent = None
            elif hub.get("parent_locked") and hub.get("parent") in hub_ids:
                parent = hub["parent"]
            elif self._topology.hub_parent.get(hub["id"]) in hub_ids:
                parent = self._topology.hub_parent[hub["id"]]
            elif hub.get("parent") in hub_ids:
                parent = hub["parent"]
            else:
                parent = ROOT_HUB_ID
            if parent == hub["id"]:
                parent = ROOT_HUB_ID
            own = self._hub_record(hub)
            mac = normalize_mac(hub.get("mac") or own.get("mac") or rec.get("mac"))
            product = self._device_evidence({**own, "snmp": self._snmp_info(hub)}, mac)
            product.label = product.label or hub.get("name")
            console = gaming_endpoint(product)
            home_switch = smart_home_switch(product)
            text = manage.stored_text(hub)
            role = text["fields"].get("Topology role", "").strip().casefold().replace(" ", "_")
            if role not in {"router", "firewall", "isp", "switch", "access_point", "endpoint", "remote_site", "remote_gateway"}:
                role = {
                    HUB_ROUTER: (
                        ("firewall" if fortigate_is_gateway and self._fgt_ports else "gateway")
                        if hub["id"] == ROOT_HUB_ID else "router"
                    ),
                    HUB_SWITCH: "switch", HUB_AP: "access_point", HUB_MESH: "access_point",
                }.get(hub.get("type"))
                if (hub.get("source") == "detected" and hub.get("type") == HUB_SWITCH
                        and not (own.get("snmp") or {}).get("bridge")
                        and not classify(Evidence(
                            hostname=own.get("hostname"), vendor=own.get("vendor"), label=hub.get("name"),
                        )).auto):
                    role = "endpoint"
            if (console or home_switch) and hub["id"] != ROOT_HUB_ID and not hub.get("forti_serial"):
                role = "endpoint"
            if role in ("remote_site", "remote_gateway") and not hub.get("parent_locked"):
                parent = None
            nodes[key] = Node(
                key=key, kind="hub", name=self._hub_display_name(hub, own), ip=hub.get("host"),
                mac=mac,
                icon=hub.get("icon") or HUB_ICONS.get(hub.get("type", HUB_OTHER), "mdi:lan"),
                link=parent, status=self._status(key in alive_keys, rec, now, stale_after),
                last_seen=rec.get("last_seen"), first_seen=rec.get("first_seen"),
                hostname=own.get("hostname"), fqdn=own.get("fqdn"),
                source="hub", hub_type=hub.get("type", HUB_OTHER), hub_source=hub.get("source", "manual"),
                ip_changes=rec.get("ip_changes", 0),
                vendor=own.get("vendor"),
                topology_role=role, endpoint_type=("gaming" if console else "smart_home_switch" if home_switch else None)
                if role == "endpoint" else None, **text,
            )
        if self._tables or self._ap_clients:
            sources.add(PLACE_SNMP)
        if self._controller_ap:
            sources.add(PLACE_CONTROLLER)

        devices = self.opts[CONF_DEVICES]
        for key, selection in self._tracked_addresses(now).items():
            rec = self._seen.get(key, {})
            cfg = devices.get(key, {})
            identity_record = rec
            if selection.observations and (selection.ip is None or selection.ip != rec.get("dns_ip", rec.get("ip"))):
                identity_record = {**rec, "ip": selection.ip, "hostname": None, "fqdn": None, "ssdp": None}
            name = cfg.get("name") or self._discovered_name(key, identity_record)
            product = self._device_evidence(identity_record, self._device_mac(key))
            product.label = product.label or name
            endpoint_type = "gaming" if gaming_endpoint(product) else "smart_home_switch" if smart_home_switch(product) else None
            text = manage.stored_text(cfg)
            declared = text["fields"].get("Topology role", "").strip().casefold().replace(" ", "_")
            role = declared if not endpoint_type and declared in {"router", "firewall", "switch", "access_point", "remote_gateway"} else "endpoint"
            if cfg.get("hub") in hub_ids:
                hub, placement = cfg["hub"], PLACE_MANUAL
                sources.add(PLACE_MANUAL)
            else:
                hub, placement = self._auto_placement(key, rec, now)
                if hub not in hub_ids:
                    hub, placement = ROOT_HUB_ID, PLACE_NONE
            nodes[key] = Node(
                key=key, kind="device", name=name, ip=selection.ip, mac=self._device_mac(key),
                icon=cfg.get("icon") or ("mdi:home-assistant" if rec.get("local") else None) or guess_icon_from(f"{name} {identity_record.get('hostname') or ''}", rec.get("vendor")),
                link=hub, sleepy=bool(cfg.get("sleepy", False)),
                status=self._status(key in alive_keys, rec, now, stale_after),
                last_seen=rec.get("last_seen"), first_seen=rec.get("first_seen"),
                hostname=identity_record.get("hostname"), fqdn=identity_record.get("fqdn"),
                source="manual" if key in devices else "discovered",
                vendor=rec.get("vendor"), placement=placement, ip_changes=rec.get("ip_changes", 0),
                topology_role=role, endpoint_type=endpoint_type, address_selection=selection, **text,
            )

        self._reconcile_address_owners(nodes, now)

        # A hub with no address (an unmanaged switch, an AP in bridge mode) can't be pinged,
        # so it takes its status from what's behind it instead of going stale after the window.
        addressless = {f"hub:{h['id']}": h["id"] for h in self.opts[CONF_HUBS] if not h.get("host")
                       and nodes[f"hub:{h['id']}"].topology_role not in ("isp", "remote_site", "remote_gateway")}
        if addressless:
            self._rollup_hubs(nodes, addressless)
            self._mark_connected_switches(nodes, addressless, now)
        # Nothing can observe a provider or remote site that has no address, so its state is unknown, not offline.
        for hub in self.opts[CONF_HUBS]:
            node = nodes[f"hub:{hub['id']}"]
            if not hub.get("host") and node.topology_role in ("isp", "remote_site", "remote_gateway") and node.status != STATUS_ONLINE:
                node.status = ""

        self._attach_ports(nodes)
        self._attach_relationship_evidence(nodes, now)

        if self.opts[CONF_CHECK_INTERNET]:
            # Above the router. Red (stale) only when the router answers and the internet doesn't;
            # with the router down too, NetOrbit can't tell, so the status is left unknown.
            router_up = f"hub:{ROOT_HUB_ID}" in alive_keys
            if self._internet_up:
                status = STATUS_ONLINE
            elif self._internet_up is False and router_up:
                status = STATUS_STALE
            else:
                status = ""
            nodes[INTERNET_KEY] = Node(
                key=INTERNET_KEY, kind=INTERNET_KEY, name="Internet", icon="mdi:web", link=None,
                status=status, last_seen=self._internet_changed if self._internet_up else None,
                source=INTERNET_KEY,
            )
        if self._update_atlas_history(nodes, now) and addressless:
            self._rollup_hubs(nodes, addressless)
            self._mark_connected_switches(nodes, addressless, now)

        new_devices = []
        if self.opts[CONF_MODE] != MODE_AUTO:
            ignored = set(self.opts[CONF_IGNORED])
            for key, rec in self._seen.items():
                if not rec.get("discovered") or key in nodes or key in ignored:
                    continue
                if self.opts[CONF_IGNORE_RANDOM_MAC] and is_random_mac(rec.get("mac")):
                    continue
                if self._is_hub_address(rec.get("mac"), rec.get("ip")):
                    continue
                new_devices.append({
                    "key": key, "mac": rec.get("mac"), "ip": self._device_address(key, now).ip,
                    "name": self._discovered_name(key, rec), "first_seen": rec.get("first_seen"),
                    "last_seen": rec.get("last_seen"), "vendor": rec.get("vendor"),
                })
            new_devices.sort(key=lambda d: d.get("first_seen") or "", reverse=True)

        hub_mac_set = set(self._hub_macs().values())
        suggestions = [s for s in self._suggestions if s["key"] not in hub_mac_set and s["key"] not in self.opts[CONF_DISMISSED_HUBS]]

        return NetOrbitData(
            nodes=nodes, new_devices=new_devices, suggested_hubs=suggestions, sources=sorted(sources),
            last_scan=self.last_scan,
            topology_changes=self._atlas.changes[-100:],
        )

    def _update_atlas_history(self, nodes: dict[str, Node], now: datetime) -> bool:
        """Reconcile the evidence. Returns whether monitoring showed a device online that did not answer the ping."""
        def digest(*parts: str) -> str:
            return sha256("\0".join(parts).encode()).hexdigest()

        scopes = {"snmp": "enabled"} if self.opts[CONF_SNMP_ENABLED] else {}
        if self.opts[CONF_FGT_HOST] and self.opts[CONF_FGT_TOKEN]:
            scopes["fortinet"] = digest(self.opts[CONF_FGT_HOST], *self.opts[CONF_FGT_VDOMS])
        for name, connection in proxmox_connections(self.opts[CONF_PROXMOX_CLUSTERS]).items():
            scopes[f"proxmox:{name}"] = digest(connection.url, connection.ca_file) if connection.ca_file else digest(connection.url)
        if zabbix := self._zabbix_connection():
            scopes["zabbix"] = digest(zabbix.url, zabbix.ca_file) if zabbix.ca_file else digest(zabbix.url)
        if utmstack := self._utmstack_connection():
            version = () if utmstack.version == "12" else (str(utmstack.version),)
            scopes["utmstack"] = digest(utmstack.url, utmstack.ca_file or "", *version)
        scopes.update({f"unifi_wireless:{entry_id}": "configured" for entry_id in self._unifi_wireless})
        current = {
            key: {
                "identity": {field: getattr(node, field) for field in (
                    "kind", "name", "ip", "mac", "link", "status", "topology_role",
                )},
                "evidence": node.relationship_evidence, "interfaces": node.interfaces, "collections": node.topology_collections,
            }
            for key, node in nodes.items()
        }
        # Registry names, discovery and hub placement are incomplete until the first sweep finishes.
        record = self._last_sweep is not None
        result = self._atlas.reconcile(
            current, scopes, now, self.opts[CONF_ATLAS_RETENTION], f"hub:{ROOT_HUB_ID}",
            record_changes=record,
        )
        evidence = [row for item in result.values() for row in item["evidence"] or ()]
        endpoints = TopologyEndpoints(result, evidence)
        projected = [endpoints.project(row) for row in evidence]
        connection_states = connectivity({
            endpoints.redirects.get(key, key): {"status": node.status, "role": node.topology_role}
            for key, node in nodes.items() if node.kind in ("hub", "device")
        }, projected)
        supporting = {id(row): list(pair) for pair, rows in inline_adjacencies(projected).items() for row in rows}
        inline_by_row = {id(raw): supporting[id(row)] for raw, row in zip(evidence, projected, strict=True) if id(row) in supporting}
        # A device the monitoring server reaches is online, even where Home Assistant's own ping is blocked or not routed.
        monitored = monitored_devices(projected) if self.opts.get(CONF_CONTROLLER_PRESENCE, True) else set()
        # A device the monitoring server is set to watch stays on the map while it is down, so it never has to be brought back.
        watched = {
            row["local_device"] for row in projected
            if row["relationship_type"] == "monitoring_host" and row["freshness"] == "current" and row["context"].get("monitoring_enabled") is True
        }
        promoted = False
        for key, node in nodes.items():
            if node.kind == "device" and key in self._seen and endpoints.redirects.get(key, key) in watched:
                self._seen[key]["monitored_at"] = now.isoformat()
            if node.kind in ("hub", "device") and node.status != STATUS_ONLINE and endpoints.redirects.get(key, key) in monitored:
                node.status, node.last_seen, promoted = STATUS_ONLINE, now.isoformat(), True
        zabbix_read = self._zabbix.hosts.status
        self._presence_checked |= record and (not self.opts[CONF_ZABBIX] or zabbix_read is not None and zabbix_read.status != "failed")
        # The journal compares the settings placement above. What is drawn follows the evidence.
        promoted = self._place_from_evidence(nodes, projected, endpoints.redirects) or promoted
        for key, item in result.items():
            node = nodes[key]
            node.connectivity = connection_states.get(endpoints.redirects.get(key, key))
            annotated = []
            for row in item["evidence"] or ():
                resolved = endpoints.project(row, annotate=True)
                if pair := inline_by_row.get(id(row)):
                    resolved = {**resolved, "context": {**resolved["context"], "inline_pair": pair}}
                annotated.append(resolved)
            node.relationship_evidence = annotated or None
            node.interfaces = item["interfaces"]
            node.topology_collections = item["collections"]
        if record and (self._atlas_checkpoint is None or (now - self._atlas_checkpoint).total_seconds() >= 60):
            self._atlas_checkpoint = now
            snapshot = self._atlas.payload()
            self._atlas_snapshot_retention = snapshot["snapshot_retention"]
            self._atlas_store.async_delay_save(lambda: snapshot, 10)
        nodes[f"hub:{ROOT_HUB_ID}"].snapshot_retention = self._atlas_snapshot_retention
        # Discovery finds a hub's other interfaces as devices of their own. Once the evidence says whose they are, the hub
        # stands for them. Settings a person saved keep a device on the map.
        for key in [key for key, node in nodes.items() if node.kind == "device" and key not in self.opts[CONF_DEVICES]]:
            hub = nodes.get(endpoints.redirects.get(key, key))
            if hub is not None and hub.kind == "hub":
                del nodes[key]
        return promoted

    def _place_from_evidence(self, nodes: dict[str, Node], evidence: list[dict], redirects: dict[str, str]) -> bool:
        """Draw each hub and device where cables and uplink reports put it. Returns whether anything moved.

        A person's placement stands, except that a cable they recorded corrects the parent they set for a hub.
        """
        hubs = {node.key: node for node in nodes.values() if node.kind == "hub"}
        roles = {key: node.topology_role for key, node in hubs.items() if redirects.get(key, key) == key}
        locked = {f"hub:{h['id']}" for h in self.opts[CONF_HUBS] if h.get("parent_locked")}
        moved = False

        def above(key: str) -> list[str]:
            chain: list[str] = []
            while key in hubs and key not in chain:
                chain.append(key)
                key = f"hub:{hubs[key].link}"
            return chain

        for key, (parent, verified) in measured_parents(roles, evidence, f"hub:{ROOT_HUB_ID}").items():
            node = hubs[key]
            if (key == f"hub:{ROOT_HUB_ID}" or node.link == parent.removeprefix("hub:") or key in locked and not verified
                    or node.topology_role in ("remote_site", "remote_gateway") or key in above(parent)):
                continue
            node.link, moved = parent.removeprefix("hub:"), True

        cabled = cabled_hubs(roles, evidence)
        # Which hub is on the other end of each port that connects two hubs.
        between: dict[tuple[str, str], set[str]] = defaultdict(set)
        occupants: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
        learned: dict[tuple[str, str], set[str]] = defaultdict(set)
        heard: dict[tuple[str, str], set[str]] = defaultdict(set)
        for row in evidence:
            kind, local, remote = row["relationship_type"], row["local_device"], row["remote_device"]
            if row["freshness"] != "current" or not remote:
                continue
            if kind in ("physical_cabling", "protocol_adjacency", "controller_uplink") and local in roles and remote in roles:
                between[local, row["local_interface"]].add(remote)
                between[remote, row["remote_interface"]].add(local)
            elif kind == "controller_client_port" and local in roles:
                occupants[local, row["local_interface"]].add((remote, (row["context"].get("mac") or "").lower()))
            elif kind == "mac_reachability" and local in roles:
                learned[local, row["local_interface"]].add(remote)
                if mac := (row["context"].get("mac") or "").lower():
                    heard[local.removeprefix("hub:"), mac].add(row["local_interface"])
        # By device and interface: a guest or host with two interfaces is one device, and each has its own port.
        ports: dict[tuple[str, str], set[str]] = defaultdict(set)
        alone: set[tuple[str, str]] = set()
        for (switch, port), clients in occupants.items():
            if port is not None and (peers := between.get((switch, port))):
                # The port leads to another hub, so a client named on it is behind that hub, not on this switch.
                for peer in peers:
                    if hubs[peer].link == switch.removeprefix("hub:"):
                        for client in clients:
                            ports[client].add(peer)
                continue
            for client in clients:
                ports[client].add(switch)
            if port is not None and len(clients) == 1:
                alone |= clients
        # A switch hears everything on its uplink. A device it hears nowhere else is on the other side of that link.
        self._seen_through = {
            (hub, mac): hubs[f"hub:{hub}"].link for (hub, mac), on in heard.items()
            if hubs[f"hub:{hub}"].link and all(between.get((f"hub:{hub}", port)) == {f"hub:{hubs[f'hub:{hub}'].link}"} for port in on)
        }
        direct = {(switch, client) for (switch, _port), clients in learned.items() if len(clients) == 1 for client in clients}
        for node in nodes.values():
            if node.kind != "device" or node.placement == PLACE_MANUAL:
                continue
            key = redirects.get(node.key, node.key)
            hub, placement = cabled.get(key), PLACE_CABLE
            client = (key, (node.mac or "").lower())
            if hub is None and len(ports[client]) == 1:
                candidate, here = next(iter(ports[client])), f"hub:{node.link}"
                # Go further down the same branch, or cross to another branch when the client has the port to itself. A
                # Wi-Fi association, and a switch that also sees the client alone on a port, are not overruled.
                if here in above(candidate)[1:] or (
                    client in alone and candidate not in above(here) and node.placement != PLACE_CONTROLLER and (here, key) not in direct
                ):
                    hub, placement = candidate, PLACE_CONTROLLER
            if hub is None and node.placement != PLACE_CONTROLLER and (beyond := self._seen_through.get((node.link, client[1]))):
                hub, placement = f"hub:{beyond}", node.placement
            if hub is not None:
                moved = moved or node.link != hub.removeprefix("hub:")
                node.link, node.placement = hub.removeprefix("hub:"), placement
        return moved

    def _attach_ports(self, nodes: dict[str, Node]) -> None:
        """Keep the port view and the layout's legacy node-to-port associations."""
        try:
            self._attach_fortigate_ports(nodes)
        except Exception as err:  # noqa: BLE001  # an extra: never let it cost the map
            _LOGGER.debug("NetOrbit couldn't attach the FortiGate's ports: %s", err)
        if not self._tables and not self._port_info:
            return
        hub_macs = {k: v.lower() for k, v in self._hub_macs().items() if v}
        children: dict[str, dict[str, tuple[str | None, str]]] = {}
        for node in nodes.values():
            if node.link and node.kind in ("hub", "device"):
                children.setdefault(node.link, {})[node.key] = (node.mac.lower() if node.mac else None, node.kind)
        for hub_id in dict.fromkeys((*self._tables, *self._port_info)):
            table = self._tables.get(hub_id, {})
            node = nodes.get(f"hub:{hub_id}")
            if node is None:
                continue
            info = {int(p): _port_dict(i) for p, i in (self._port_info.get(hub_id) or {}).items()}
            snapshot = self._snmp_fdb.get((hub_id, node.ip)) if self.opts[CONF_SNMP_ENABLED] else None
            if snapshot and snapshot.data:
                for row in snapshot.data.observations:
                    info.setdefault(row.port, {})
            # A FortiSwitch's uplink and the ports to the switches below it come from the FortiGate, not its table.
            serial = next((s for s, h in self._forti_hubs.items() if h == hub_id), None)
            sw = self._forti.get(serial) if serial else None
            pinned = {p: [f"hub:{self._forti_hubs[c]}"] for p, c in sw.down.items() if c in self._forti_hubs} if sw else None
            ports = switch_ports(
                table, hub_macs.get(hub_id), hub_macs.get(node.link) if node.link else None,
                hub_macs.get(ROOT_HUB_ID), children.get(hub_id, {}), info,
                uplink=sw.uplink if sw else None, pinned=pinned,
            )
            node.ports = ports or None
            for entry in ports:
                for key in entry["nodes"]:
                    child = nodes.get(key)
                    if child is not None:
                        child.port, child.port_name, child.port_speed = entry["port"], entry["name"], entry["speed"]

    @staticmethod
    def _reconcile_address_owners(nodes: dict[str, Node], now: datetime) -> None:
        """Do not attribute an address solely to one interface when evidence disagrees."""
        owners = defaultdict(set)
        proven = defaultdict(set)
        current = defaultdict(set)
        for node in nodes.values():
            if node.ip:
                owners[node.ip].add(node.key)
            selection = node.address_selection
            if selection and selection.observations:
                for row in selection.observations:
                    if (node.ip == row.ip or node.ip is None and now - row.last_seen <= FRESH_FOR):
                        owners[row.ip].add(node.key)
                        proven[row.ip].add(node.key)
                        if now - row.last_seen <= FRESH_FOR:
                            current[row.ip].add(node.key)
        for ip, claims in proven.items():
            strong = (current[ip] or claims) | {key for key in owners[ip] if nodes[key].kind == "hub"}
            if len(owners[ip]) > 1:
                for key in owners[ip]:
                    if (len(strong) != 1 or key not in strong) and nodes[key].kind == "device" and nodes[key].ip == ip:
                        nodes[key].ip = None

    def _attach_relationship_evidence(self, nodes: dict[str, Node], now: datetime) -> None:
        """Expose the observations independently of which neighbors the map draws."""
        mac_counts = Counter(mac for n in nodes.values() if (mac := parse_mac(n.mac)))
        by_mac = {mac: n.key for n in nodes.values() if (mac := parse_mac(n.mac)) and mac_counts[mac] == 1}
        serials = {h["id"]: h["forti_serial"] for h in self.opts[CONF_HUBS] if h.get("forti_serial")}
        by_serial = {serial.casefold(): f"hub:{key}" for key, serial in serials.items()}
        gateway_key = f"hub:{ROOT_HUB_ID}"
        fortigate_key = self._fortigate_node_key(nodes) if self._forti_reads else None
        if fortigate_key in nodes and fortigate_key != gateway_key and self._fgt_ports:
            nodes[fortigate_key].topology_role = "firewall"
        orphaned = {}
        switch_inventory = {serial.casefold(): sw for serial, sw in self._forti.items()}
        if self._forti_reads and set(by_serial) - switch_inventory.keys():
            orphaned = {serial.casefold(): rows for serial, rows in
                        fortiswitch_mac_rows(self._forti_reads[DEVICES_PATH].data).items()}
        switch_config = defaultdict(list)
        fortilink_config = []
        for (source, _), snapshot in self._forti_logical_reads.items():
            if snapshot.status.status != "success":
                continue
            for row in snapshot.data or ():
                if source == "fortiswitch_port_config" and row["name"] is not None:
                    switch_config[row["serial"].casefold(), row["name"].casefold()].append(row)
                elif source == "fortigate_interface_config" and row["fortilink"]:
                    fortilink_config.append(row)
        for hub in self.opts[CONF_HUBS]:
            hub_id = hub["id"]
            node = nodes[f"hub:{hub_id}"]
            ports = {p["port"]: p for p in node.ports or []}
            by_name = {p["name"]: n for n, p in ports.items() if p["name"]}
            rows: list[RelationshipEvidence] = []
            collections: dict[str, CollectionStatus] = {}

            def record(source, kind, local, port, peer=None, remote_interface=None, *, classification, local_device=None, **context):
                status = collections[source]
                rows.append(RelationshipEvidence(
                    local_device or node.key, local, port, kind, source, status.last_success_at,
                    "stale" if status.status == "failed" else "current", classification,
                    peer, remote_interface, context,
                ))

            key = (hub_id, node.ip)
            enabled = self.opts[CONF_SNMP_ENABLED]
            fdb = self._snmp_fdb.get(key) if enabled else None
            inventory = self._snmp_interfaces.get(key) if enabled else None
            lldp = self._snmp_lldp.get(key) if enabled else None
            bindings = self._snmp_evidence_interfaces.get(key, {})
            serial = next((key for key, ident in self._forti_hubs.items() if ident == hub_id), serials.get(hub_id))
            uses_snmp_ports = not serial and not (node.key == fortigate_key == gateway_key and self._fgt_ports)
            if inventory and inventory.status:
                collections["snmp_interfaces"] = inventory.status
                if inventory.data is not None:
                    by_index = inventory.data.interfaces
                    interface_ids = inventory.data.interface_ids()
                    bridge_ports: dict[int, list[int]] = {}
                    for port, index in inventory.data.bridge_ports.items():
                        bridge_ports.setdefault(index, []).append(port)
                    node.interfaces = [
                        {
                            **asdict(info), "id": interface_ids[index], "if_index": index,
                            "bridge_ports": bridge_ports.get(index, []), "source": "snmp_interfaces",
                            "legacy_ports": bridge_ports.get(index, []) if uses_snmp_ports else [],
                            "traffic": inventory.data.traffic.get(index),
                            "observed_at": inventory.status.last_success_at,
                            "freshness": "current" if inventory.status.status == "success" else "stale",
                            "counters": {f"{side}_bytes": str(value) for side in ("rx", "tx")
                                         if (value := getattr(info, f"{side}_octets")) is not None},
                        }
                        for index, info in by_index.items()
                    ]
                    for member, aggregate in sorted((inventory.data.aggregates or {}).items()):
                        local = by_index.get(member)
                        remote = by_index.get(aggregate)
                        legacy = [p for p in bridge_ports.get(member, []) if p in ports] if uses_snmp_ports else []
                        record(
                            "snmp_interfaces", "aggregate_membership", local.name if local and local.name else member,
                            legacy[0] if len(legacy) == 1 else None, node.key,
                            remote.name if remote and remote.name else aggregate, classification="confirmed",
                            if_index=member, interface_id=interface_ids.get(member),
                            aggregate_if_index=aggregate, aggregate_interface_id=interface_ids.get(aggregate),
                        )
            if lldp and lldp.status:
                collections["snmp_lldp"] = lldp.status
                # An ifIndex can be reused. Keep the mapping captured with these rows.
                mapping = bindings.get("snmp_lldp")
                bound_ids = mapping.interface_ids() if mapping else {}
                info = self._snmp_info(hub)
                bridge = info.get("bridge") if info else None
                for nb in lldp.data or ():
                    index = _lldp_interface(nb, mapping, bridge)
                    port = nb.local_port_number
                    local_port = (
                        port if uses_snmp_ports and mapping and index is not None
                        and mapping.bridge_ports.get(port) == index and port in ports else None
                    )
                    chassis_mac = parse_mac(nb.chassis_id) if nb.chassis_subtype == 4 else None
                    matched = by_mac.get(chassis_mac) if mac_counts[chassis_mac] == 1 else None
                    peer = matched or chassis_mac or (
                        f"lldp-chassis:{nb.chassis_subtype}:{nb.chassis_id}" if nb.chassis_id else None
                    )
                    name = mapping.interfaces[index].name if index is not None else None
                    if (name and nb.local_id and lldp.status.status == "success" and inventory and inventory.data
                            and bound_ids.get(index) == interface_ids.get(index)):
                        for info in node.interfaces or ():
                            if info.get("if_index") == index:
                                info["altnames"] = sorted({*(info.get("altnames") or ()), nb.local_id} - {name})
                    record(
                        "snmp_lldp", "protocol_adjacency", name or nb.local_id, local_port, peer, nb.remote_id,
                        classification="confirmed" if peer and nb.remote_id else "unknown",
                        protocol="lldp", node_key=matched, if_index=index, interface_id=bound_ids.get(index),
                        lldp_local_port_number=port, lldp_local_id=nb.local_id,
                        lldp_local_subtype=nb.local_subtype, lldp_remote_subtype=nb.remote_subtype,
                        lldp_remote_index=nb.remote_index, lldp_time_mark=nb.time_mark,
                        chassis_id=nb.chassis_id, chassis_subtype=nb.chassis_subtype, system_name=nb.system_name,
                    )
            if fdb and fdb.status:
                collections["snmp_fdb"] = fdb.status
                mapping = bindings.get("snmp_fdb")
                bound_ids = mapping.interface_ids() if mapping else {}
                if fdb.data is not None:
                    for row in fdb.data.observations:
                        if_index = mapping.bridge_ports.get(row.port) if mapping else None
                        info = mapping.interfaces.get(if_index) if if_index is not None else None
                        name = info.name if info else None
                        record(
                            "snmp_fdb", "mac_reachability", name or row.port,
                            row.port if uses_snmp_ports else None,
                            by_mac.get(row.mac, row.mac), classification="inferred", mac=row.mac,
                            bridge_port=row.port, if_index=if_index, fdb_id=row.fdb_id,
                            interface_id=bound_ids.get(if_index),
                            vlan_indices=fdb.data.vlan_indices.get(row.fdb_id, []),
                        )

            if hub_id == ROOT_HUB_ID and self._forti_reads:
                forti_ports = by_name if fortigate_key == node.key else {}
                for source, path in (
                    ("fortigate_interfaces", INTERFACES_PATH), ("fortigate_lldp", LLDP_PATH),
                    ("fortigate_arp", ARP_PATHS[0]),
                ):
                    collections[source] = self._forti_reads[path].status
                if fortigate_key == gateway_key:
                    physical = {row["name"]: row for row in node.interfaces or () if row.get("name")}
                    for info in self._fgt_ports.values():
                        physical[info["name"]] = {**physical.get(info["name"], {}), **info, "physical": True,
                                                 "speed_mbps": info["speed"], "source": "fortigate_interfaces",
                                                 "observed_at": collections["fortigate_interfaces"].last_success_at,
                                                 "freshness": "stale" if collections["fortigate_interfaces"].status == "failed" else "current"}
                    node.interfaces = list(physical.values())
                for info in self._fgt_ports.values() if fortigate_key != gateway_key else ():
                    record(
                        "fortigate_interfaces", "interface_inventory", info["name"], forti_ports.get(info["name"]),
                        classification="confirmed", local_device=fortigate_key, device_role="firewall",
                        device_label="Configured FortiGate", link_up=info["up"], physical=True, mac=info["mac"], alias=info["alias"],
                    )
                for nb in self._fgt_neighbors:
                    matched = self._hub_for_neighbor(nodes, nb, serials, exact_only=True)
                    peer = matched.key if matched else by_mac.get(nb["chassis"] or nb["mac"])
                    peer = peer or nb["chassis"] or nb["chassis_id"] or nb["mac"] or nb["ip"] or nb["system_name"]
                    record(
                        "fortigate_lldp", "protocol_adjacency", nb["port_name"], forti_ports.get(nb["port_name"]),
                        peer, nb["remote_interface"], classification="confirmed" if peer else "unknown",
                        local_device=fortigate_key, protocol="lldp", reported_interface=nb["reported_interface"], mac=nb["mac"], chassis_id=nb["chassis_id"],
                        system_name=nb["system_name"], management_ip=nb["ip"], node_key=peer if peer in nodes else None,
                    )
                for ip, mac, reported in fortigate_arp_rows(self._forti_reads[ARP_PATHS[0]].data):
                    runtime_port = next((p["name"] for p in self._fgt_ports.values()
                                         if reported and fortigate_interface_name(p["name"]) == fortigate_interface_name(reported)), None)
                    interface = runtime_port or reported
                    peer = nodes.get(by_mac.get(mac))
                    superseded = bool(peer and peer.address_selection and peer.address_selection.observations and peer.ip != ip)
                    record(
                        "fortigate_arp", "ip_reachability", interface, forti_ports.get(interface),
                        by_mac.get(mac, mac), classification="conflicting" if superseded else "inferred",
                        local_device=fortigate_key, mac=mac, ip=ip, reported_interface=reported,
                        address_disputed=superseded,
                    )
                for name, counters in fortigate_interface_metrics(self._forti_reads[INTERFACES_PATH].data).items():
                    physical = any(info["name"] == name for info in self._fgt_ports.values())
                    record(
                        "fortigate_interfaces", "interface_counters", name, forti_ports.get(name),
                        classification="confirmed", local_device=fortigate_key, layer="performance", **counters,
                        physical=physical, counters={key: str(value) for key, value in counters.items()},
                    )

            if serial and not self._forti_reads:
                rows.append(RelationshipEvidence(
                    node.key, None, None, "performance_inventory", "fortiswitch_status", None,
                    "unknown", "confirmed", context={"layer": "performance", "category": "performance",
                                                     "device_role": "switch", "measurement_state": "unavailable"},
                ))
            if serial and self._forti_reads:
                collections["fortiswitch_status"] = self._forti_reads[STATUS_PATH].status
                collections["fortiswitch_detected_device"] = self._forti_reads[DEVICES_PATH].status
                sw = switch_inventory.get(serial.casefold())
                status = collections["fortiswitch_status"]
                freshness = "current" if status.status == "success" else "stale"
                inventory = list(node.interfaces or ())
                positions: dict[str, list[int]] = {}
                fixed_positions: dict[int, list[int]] = defaultdict(list)
                for i, row in enumerate(inventory):
                    if row["name"]:
                        positions.setdefault(row["name"].casefold(), []).append(i)
                    if (row.get("physical") is True or row.get("physical") is None and row.get("if_type") in (6, 62, 69, 117)) and (
                            number := fixed_port_number(row["name"])) is not None:
                        fixed_positions[number].append(i)
                if sw and sw.ip:
                    record("fortiswitch_status", "management_address", None, None,
                           classification="confirmed", ip=sw.ip, vdom=sw.vdom)
                root_switch = sw
                while root_switch and root_switch.parent:
                    root_switch = self._forti.get(root_switch.parent)
                fortilink_peers = {row["remote_interface"] for row in root_switch.adjacencies
                                   if row["protocol"] == "fortilink" and row["remote_interface"]} if root_switch else set()
                fortilink = {(row["name"], row["vdom"]) for row in fortilink_config
                             if fortilink_peers.intersection((row["name"], *row["members"]))}
                reported_vdom = sw.vdom if sw else None
                if reported_vdom:
                    fortilink = {(name, scope) for name, scope in fortilink if scope == reported_vdom}
                parent_interface, vdom = next(iter(fortilink)) if len(fortilink) == 1 else (None, reported_vdom)
                rows.append(RelationshipEvidence(
                    node.key, None, None, "performance_inventory", "fortiswitch_status", status.last_success_at,
                    freshness if sw else "unknown", "confirmed", context={
                        "layer": "performance", "category": "performance", "device_role": "switch",
                        "switch_connected": sw.connected if sw and freshness == "current" else None,
                        "vdom": vdom, "measurement_state": "available" if sw and freshness == "current" and
                        sw.connected and any(info["counters"] for info in sw.interfaces.values()) else "unavailable",
                    },
                ))
                for info in (sw.interfaces.values() if sw else ()):
                    name, port = info["name"], info["port"]
                    canonical_id = fortiswitch_interface_id(sw.serial, name)
                    found = positions.get(name.casefold()) or fixed_positions.get(port, [])
                    configured = switch_config[serial.casefold(), name.casefold()]
                    if vdom is not None:
                        configured = [row for row in configured if row["collection_vdom"] == vdom]
                    config = configured[0] if len(configured) == 1 else {}
                    context = {
                        "interface_id": canonical_id, "interface_kind": info["interface_kind"],
                        "fortilink_parent": (by_serial.get(sw.parent.casefold()) if sw.parent else fortigate_key)
                        if root_switch and any(row["protocol"] == "fortilink" for row in root_switch.adjacencies) else None,
                        "fortilink_interface": parent_interface, "vdom": vdom,
                        "admin_status": config.get("admin_status") or info["admin_status"],
                        "operational_up": info["operational_up"],
                        "configured_speed": config.get("configured_speed") or info["configured_speed"],
                        "negotiated_speed_mbps": info["negotiated_speed_mbps"],
                    }
                    physical = {"physical": True, "logical": False}.get(info["interface_kind"])
                    if len(found) <= 1:
                        prior = inventory[found[0]] if found else {}
                        observed = {"id": f"if-name:{name}", "name": name, "up": info["operational_up"],
                                    "speed_mbps": info["negotiated_speed_mbps"], "source": "fortiswitch_status",
                                    "observed_at": status.last_success_at, "freshness": freshness}
                        if prior.get("freshness") == "current" and freshness == "stale":
                            observed = prior
                        interface = {**prior, **observed, **context, "id": prior.get("id") or observed["id"],
                                     "physical": physical, "legacy_ports": [port] if port is not None else []}
                        if prior.get("if_index") is not None:
                            interface["if_index_source"] = prior.get("if_index_source") or prior.get("source")
                        if prior.get("name") and prior["name"].casefold() != name.casefold():
                            interface["altnames"] = sorted({*(prior.get("altnames") or ()), prior["name"]})
                        if prior.get("traffic"):
                            interface["traffic"] = {**prior["traffic"], **{key: prior[key] for key in (
                                "source", "observed_at", "freshness",
                            )}}
                        if found:
                            inventory[found[0]] = interface
                        else:
                            inventory.append(interface)
                    sample = self._forti_counters.get(canonical_id)
                    counters = sample.counters if sample else {}
                    counter_times = sample.counter_times if sample else {}
                    observed_at = max(counter_times.values(), default=None)
                    performance = {
                        **counters, **context, "layer": "performance", "category": "performance",
                        "physical": physical, "switch_connected": sw.connected,
                        "counter_scope": {"physical": "physical_port", "logical": "logical_interface"}.get(info["interface_kind"], "unknown"),
                        "counters": {key: str(value) for key, value in counters.items()},
                        "counter_observed_at": counter_times, "counter_interval_seconds": sample.interval if sample else None,
                        "counter_rates": sample.rates if sample else {}, "counter_transitions": sample.transitions if sample else {},
                    }
                    current = freshness == "current" and sample and observed_at == sample.observed_at
                    rows.append(RelationshipEvidence(
                        node.key, name, port, "interface_counters", "fortiswitch_status", observed_at,
                        "current" if current else "stale" if observed_at else "unknown", "confirmed",
                        context={**performance, "measurement_state": "current" if current else "retained" if observed_at else "unavailable"},
                    ))
                if inventory:
                    node.interfaces = inventory
                for adj in sw.adjacencies if sw else ():
                    peer = adj["peer"]
                    endpoint = fortigate_key if adj["protocol"] == "fortilink" else by_serial.get(peer.casefold(), peer) if peer else None
                    record(
                        "fortiswitch_status", "protocol_adjacency", adj["port_name"], by_name.get(adj["port_name"]),
                        endpoint, adj["remote_interface"],
                        classification="confirmed" if endpoint else "unknown", protocol=adj["protocol"], reported_peer=adj.get("reported_peer", peer),
                    )
                for row in sw.learned if sw else orphaned.get(serial.casefold(), ()):
                    port, name, mac = row["port"], row["port_name"], row["mac"]
                    record(
                        "fortiswitch_detected_device", "mac_reachability", name or port,
                        by_name.get(name) if name else port if port in ports else None,
                        by_mac.get(mac, mac), classification="inferred", mac=mac,
                        port_id=port, vlan_id=row["vlan_id"], reported_age=row["reported_age"],
                    )

            for (source, vdom), snapshot in self._forti_logical_reads.items():
                is_switch = source == "fortiswitch_port_config"
                if (is_switch and not serial) or (not is_switch and hub_id != ROOT_HUB_ID):
                    continue
                scope = f"{source}:{vdom}" if vdom else source
                collections[scope] = snapshot.status
                for row in snapshot.data or ():
                    if is_switch and row["serial"].casefold() != serial.casefold():
                        continue
                    if source in ("fortigate_interface_config", "fortiswitch_port_config"):
                        if row["name"] is None:
                            continue
                        record(
                            scope, "interface_configuration", row["name"], None,
                            classification="confirmed", local_device=None if is_switch else fortigate_key, layer="logical", **row,
                        )
                    elif source == "fortigate_hardware_switches":
                        interfaces = self._forti_logical_reads.get(("fortigate_interface_config", vdom))
                        owners = [info for info in interfaces.data or ()
                                  if info["name"] == row["name"] and info["interface_type"] == "hard-switch"
                                  and info["vdom"] == row["vdom"]] if interfaces and interfaces.status.status == "success" else []
                        for member in row["members"]:
                            record(
                                scope, "hardware_switch_membership", member, None, fortigate_key, row["name"],
                                classification="confirmed", local_device=fortigate_key, layer="logical", configured=True,
                                physical_switch=row["physical_switch"], collection_vdom=row["vdom"],
                                vdom=owners[0]["vdom"] if len(owners) == 1 else None,
                                vrf=owners[0]["vrf"] if len(owners) == 1 else None,
                            )
                    elif source in ("fortigate_virtual_ips", "fortigate_virtual_ip_groups"):
                        continue  # Told with the rules that use them.
                    elif source == "fortigate_policies":
                        vips, groups = (
                            read.data if read and read.status.status == "success" else None
                            for read in (self._forti_logical_reads.get((name, vdom))
                                         for name in ("fortigate_virtual_ips", "fortigate_virtual_ip_groups")))
                        facts = {key: value for key, value in row.items() if key != "destination_objects"}
                        record(scope, "policy_relationship", None, None, classification="confirmed",
                               local_device=fortigate_key, layer="logical", policy_evaluation="unverified",
                               forwards=policy_forwards(row["destination_objects"], vips, groups), **facts)
                    elif source == "fortigate_zones":
                        for member in row["members"]:
                            record(
                                scope, "zone_membership", member, None,
                                classification="confirmed", local_device=fortigate_key, layer="logical", zone=row["name"], vdom=row["vdom"],
                            )
                    elif source == "fortigate_ipsec_status":
                        continue  # Told with the tunnel's configuration.
                    elif source == "fortigate_ipsec_config":
                        live = self._forti_logical_reads.get(("fortigate_ipsec_status", vdom))
                        state = tunnel_state(row, live.data or [], {item["name"] for item in snapshot.data}) \
                            if live and live.status.status == "success" else "unknown"
                        record(scope, "vpn_tunnel", row["name"], None, row["peer_gateway"],
                               classification="confirmed", local_device=fortigate_key, layer="logical", configured=True,
                               operational_state=state, **row)
                    else:
                        configured = source == "fortigate_static_routes"
                        default_route = row["subnet"] in ("0.0.0.0/0", "::/0")
                        record(
                            scope, "route", row["interface"], None, row["gateway"],
                            classification="confirmed", local_device=fortigate_key, layer="logical", configured=configured,
                            default_route=default_route, **row,
                        )
                        if not configured and default_route and row["gateway"] and snapshot.status.status == "success":
                            interface_config = self._forti_logical_reads.get(("fortigate_interface_config", vdom))
                            if interface_config and interface_config.status.status == "success" and any(
                                info["name"] == row["interface"] and info["vdom"] == row["vdom"]
                                and info["role"] == "wan"
                                for info in interface_config.data
                            ):
                                record(
                                    scope, "wan_next_hop", row["interface"], None, row["gateway"],
                                    classification="inferred", local_device=fortigate_key, layer="logical", vdom=row["vdom"], vrf=row["vrf"],
                                    subnet=row["subnet"], gateway=row["gateway"], interface_role="wan",
                                )

            for record_data in verified_cabling(hub.get("verified_cabling")):
                interface = record_data["local_interface"]
                port = by_name.get(interface) if isinstance(interface, str) else interface if interface in ports else None
                peer = record_data["remote_device"]
                rows.append(RelationshipEvidence(
                    node.key, interface, port, "physical_cabling", "manual_cabling", record_data["observed_at"],
                    "current", "confirmed", peer, record_data["remote_interface"],
                    {"node_key": peer} if peer in nodes else {},
                ))
            observed_ports = {row.local_port for row in rows}
            rows.extend(
                RelationshipEvidence(node.key, p["name"] or n, n, "unknown")
                for n, p in ports.items() if n not in observed_ports
            )
            node.relationship_evidence = [asdict(row) for row in classify_conflicts(rows)] if rows or collections else None
            node.topology_collections = {source: asdict(status) for source, status in collections.items()} or None
        for node in nodes.values():
            selection = node.address_selection
            if not selection or not selection.observations or (node.ip and not selection.effective_since):
                continue
            node.relationship_evidence = [asdict(RelationshipEvidence(
                node.key, None, None, "address_observation", row.source, row.last_seen.isoformat(),
                "current" if now - row.last_seen <= FRESH_FOR else "stale",
                "confirmed" if row.ip == node.ip else "conflicting" if node.ip is None else "inferred",
                context={"ip": row.ip, "mac": node.mac, "selected": row.ip == node.ip},
            )) for row in selection.observations]
        self._attach_unifi_wireless(nodes)
        self._attach_unifi_ports(nodes)
        if self._proxmox:
            root = nodes[f"hub:{ROOT_HUB_ID}"]
            reachability: dict[str, list[dict[str, Any]]] = {}
            for node in nodes.values():
                for row in node.relationship_evidence or ():
                    mac = row["context"].get("mac")
                    if row["relationship_type"] == "mac_reachability" and mac:
                        paths = reachability.setdefault(mac, [])
                        if len(paths) < 8:
                            paths.append({key: row[key] for key in (
                                "local_device", "local_interface", "source", "observed_at", "freshness", "classification",
                            )})
            for name, snapshot in self._proxmox.items():
                rows, statuses = proxmox_evidence(name, snapshot, reachability)
                root.relationship_evidence = [*(root.relationship_evidence or []), *(asdict(row) for row in rows)]
                root.topology_collections = {**(root.topology_collections or {}), **statuses}

        self._attach_identities(nodes)
        self._attach_taps(nodes)
        self._attach_sites(nodes)
        self._attach_zabbix(nodes)
        self._attach_capture_paths(nodes)
        self._attach_detections(nodes)

    def _attach_detections(self, nodes: dict[str, Node]) -> None:
        root = nodes[f"hub:{ROOT_HUB_ID}"]
        if self._utmstack_connection() and self._utmstack.status:
            root.topology_collections = {**(root.topology_collections or {}), "utmstack_alerts": asdict(self._utmstack.status)}
        records = zabbix_detections(row for node in nodes.values() for row in node.relationship_evidence or ())
        records += utmstack_detections(self._utmstack.data or ()) if self._utmstack_connection() else []
        if not records:
            return
        endpoints: dict[str, set[str]] = {}
        address_since = {}
        entries, redirects = self._physical_entries(nodes, root)
        redirects.update(canonical_aliases(root.relationship_evidence or ()))
        admin_context: dict[str, dict] = {}
        for key, entry in entries.items():
            canonical = redirects.get(key, key)
            for value in (*entry.get("macs", ()), *entry.get("ips", ())):
                if value:
                    endpoints.setdefault(value, set()).add(canonical)
            if node := nodes.get(key):
                if node.ip and node.address_selection and (since := node.address_selection.effective_since):
                    address_since[(node.ip, canonical)] = since.timestamp()
                for field in ("Device role", "Authorized applications", "Expected protocols", "Administrator-defined scope"):
                    value = node.fields.get(field, "").strip()[:160]
                    if value:
                        admin_context.setdefault(canonical, {}).setdefault(field, set()).add(value)
        for value, keys in virtual_endpoints(root.relationship_evidence or ()).items():
            endpoints.setdefault(value, set()).update(redirects.get(key, key) for key in keys)
        wan_addresses = defaultdict(set)
        for row in root.relationship_evidence or ():
            context = row["context"]
            if (row["relationship_type"] == "interface_configuration" and row["freshness"] == "current"
                    and row["source"].startswith("fortigate_interface_config") and context.get("role") == "wan"):
                for value in (context.get("address"), *(context.get("addresses") or ())):
                    if value:
                        key = row["local_device"]
                        wan_addresses[value.split("/", 1)[0]].add(redirects.get(key, key))
        rows, limited = detection_evidence(records, root.topology_collections or {}, endpoints, {
            key: {field: " / ".join(sorted(values))[:160] for field, values in fields.items()}
            for key, fields in admin_context.items()
        }, {redirects.get(key, key) for key, node in nodes.items() if node.topology_role == "firewall"}
            | ({self._fortigate_node_key(nodes)} if self._forti_reads else set()), wan_addresses, address_since=address_since)
        root.relationship_evidence = [*(root.relationship_evidence or []), *(asdict(row) for row in rows)]
        if limited:
            stamp = dt_util.utcnow().isoformat()
            root.topology_collections = {**(root.topology_collections or {}), "security_detections": asdict(
                CollectionStatus("partial", stamp, stamp, ("detection_limit",)))}

    def _attach_identities(self, nodes: dict[str, Node]) -> None:
        root = nodes[f"hub:{ROOT_HUB_ID}"]
        evidence = [row for node in nodes.values() for row in node.relationship_evidence or ()]
        entries, redirects = self._physical_entries(nodes, root)
        known = {key: {"mac": node.mac, "ip": node.ip, "label": node.name, "names": entries[key]["aliases"],
                       "macs": entries[key]["macs"], "ips": entries[key]["ips"], "managed_ips": entries[key].get("managed_ips", ()),
                       "serial": entries[key]["serial"], "operator_managed": node.hub_source == "manual",
                       "managed": node.kind == "hub" and node.topology_role not in ("endpoint", "remote_site"),
                       "verified_names": entries[key]["verified_names"]}
                 for key, node in nodes.items() if node.kind in ("hub", "device")}
        if self._forti_reads:
            firewall = self._fortigate_node_key(nodes)
            entry = entries[firewall]
            known.setdefault(firewall, {"label": "Configured FortiGate", "managed": True, "names": entry["aliases"],
                                        "macs": entry.get("macs"), "managed_ips": entry.get("managed_ips", ())})
        rows = reconcile_identities(known, evidence, {**guest_aliases(root.relationship_evidence or (), self._endpoint_macs(nodes)), **redirects})
        # Proxmox often reports a host's bridge address without a MAC. That address names the device the switch learned.
        by_address: dict[str, list[str]] = {}
        for key, node in nodes.items():
            if node.kind in ("hub", "device") and node.ip:
                by_address.setdefault(node.ip, []).append(key)
        matched = {row.local_device for row in rows}
        rows.extend(
            RelationshipEvidence(
                key, None, None, "identity_match", IDENTITY_SOURCE, None, "current", "inferred", host, None,
                {"layer": "identity", "basis": "unique Proxmox host address", "address": address, "label": nodes[key].name},
            )
            for key, (host, address) in host_aliases(root.relationship_evidence or (), by_address).items()
            if key not in matched and nodes[key].topology_role == "endpoint"
        )
        if rows:
            root.relationship_evidence = [*(root.relationship_evidence or []), *(asdict(row) for row in rows)]
            stamp = dt_util.utcnow().isoformat()
            root.topology_collections = {**(root.topology_collections or {}),
                                         IDENTITY_SOURCE: asdict(CollectionStatus("success", stamp, stamp))}

    @staticmethod
    def _endpoint_macs(nodes: dict[str, Node]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for key, node in nodes.items():
            if node.topology_role == "endpoint" and (mac := parse_mac(node.mac)):
                out.setdefault(mac, []).append(key)
        return out

    def _attach_sites(self, nodes: dict[str, Node]) -> None:
        """Publish administrator declarations from the existing persisted device fields."""
        root = nodes[f"hub:{ROOT_HUB_ID}"]
        entries, redirects = self._physical_entries(nodes, root)
        redirects.update(canonical_aliases(root.relationship_evidence or ()))
        endpoints = PhysicalEndpoints(entries, redirects)

        def timestamp(value):
            try:
                observed = datetime.fromisoformat(value or "")
            except ValueError:
                return None
            return observed.isoformat() if observed.tzinfo is not None else None

        membership = defaultdict(list)
        for key, node in nodes.items():
            site = node.fields.get("Site", "").strip()
            stamp = timestamp(node.fields.get("Site verified at"))
            if not site or not stamp:
                continue
            canonical = endpoints.redirects.get(key, key)
            membership[canonical].append((key, site.casefold(), stamp))
        sites = {key: records[0][1] for key, records in membership.items()
                 if len({site for _, site, _ in records}) == 1}
        rows = []
        neighbors = defaultdict(set)
        for node in nodes.values():
            for row in node.relationship_evidence or ():
                if (row["relationship_type"] not in {"protocol_adjacency", "controller_uplink", "physical_cabling"}
                        or row["freshness"] != "current" or row["classification"] not in {"confirmed", "inferred"}
                        or row["context"].get("layer") == "monitoring" or not row["observed_at"]):
                    continue
                a, b = (redirects.get(row[field], row[field]) for field in ("local_device", "remote_device"))
                if (a != b and a in nodes and b in nodes and all(
                        nodes[key].kind == "hub" and nodes[key].topology_role not in ("endpoint", "isp", "remote_site")
                        for key in (a, b))):
                    neighbors[a].add((b, row["observed_at"]))
                    neighbors[b].add((a, row["observed_at"]))
        # Walk from each verified boundary. Two reachable sites leave the intermediate
        # infrastructure unassigned, and an explicit boundary stops propagation.
        inferred = defaultdict(dict)
        for anchor, site in sites.items():
            pending, visited = [(anchor, None)], {anchor}
            while pending:
                key, hop_time = pending.pop()
                for peer, observed in sorted(neighbors[key]):
                    if peer in visited or peer in membership:
                        continue
                    stamp = min(hop_time, observed) if hop_time else observed
                    inferred[peer][site] = stamp
                    visited.add(peer)
                    pending.append((peer, stamp))
        for key, claims in inferred.items():
            if len(claims) == 1:
                site, stamp = next(iter(claims.items()))
                rows.append(RelationshipEvidence(
                    key, None, None, "site_membership", "site_adjacency", stamp, "current",
                    "inferred", f"site:{site}", context={"layer": "logical"},
                ))
        for key, records in membership.items():
            for reported, site, stamp in records:
                rows.append(RelationshipEvidence(
                    key, None, None, "site_membership", "manual_site", stamp, "current",
                    "confirmed" if key in sites else "conflicting", f"site:{site}",
                    context={"layer": "logical", "reported_device": reported},
                ))
                fields = nodes[reported].fields
                reference, verified = fields.get("VPN peer"), timestamp(fields.get("VPN verified at"))
                if not reference or not verified:
                    continue
                remote, state = endpoints.device(reference)
                canonical, port_state = endpoints.interface(key, fields.get("VPN interface"))
                resolved = (state == "resolved" and remote in sites and key in sites and sites[key] != sites[remote]
                            and remote in nodes and nodes[remote].topology_role in ("remote_gateway", "gateway", "router", "firewall"))
                operational = fields.get("VPN observed state", "").strip().casefold()
                observed_at = timestamp(fields.get("VPN observed at"))
                observed = resolved and observed_at and operational in {"up", "down"}
                rows.append(RelationshipEvidence(
                    key, canonical, None, "vpn_tunnel", "manual_site", verified, "current",
                    "confirmed" if resolved else "conflicting" if state == "ambiguous" else "unknown",
                    remote if resolved else None, context={
                        "layer": "logical", "configured": True, "operational_state": operational if observed else "unknown",
                        "operational_source": "administrator" if observed else None,
                        "operational_observed_at": observed_at if observed else None,
                        "remote_reference": reference, "local_interface_resolution": port_state,
                    },
                ))
        for key, node in nodes.items():
            if node.topology_role not in {"remote_gateway", "firewall", "gateway", "router"}:
                continue
            source = node.fields.get("SPAN source", "").strip()
            destination = node.fields.get("SPAN destination", "").strip()
            direction = node.fields.get("SPAN direction", "").strip().casefold()
            observed = timestamp(node.fields.get("SPAN verified at"))
            if not source or not destination or direction not in {"rx", "tx", "both"} or not observed:
                continue
            canonical = redirects.get(key, key)
            origin, origin_state = endpoints.interface(canonical, source)
            target, target_state = endpoints.interface(canonical, destination)
            if identity(str(origin)) != identity(str(target)):
                rows.append(RelationshipEvidence(
                    canonical, origin, None, "span_observation", "manual_span", observed, "current",
                    "confirmed", canonical, target, context={
                        "layer": "monitoring", "direction": direction, "verification_status": "administrator",
                        "local_interface_resolution": origin_state, "remote_interface_resolution": target_state,
                        "local_interface_reference": source, "remote_interface_reference": destination,
                    },
                ))
        if rows:
            root.relationship_evidence = [*(root.relationship_evidence or ()), *(asdict(row) for row in rows)]

    def _attach_zabbix(self, nodes: dict[str, Node]) -> None:
        connection = self._zabbix_connection()
        if connection is None or self._zabbix.hosts.status is None:
            return
        root = nodes[f"hub:{ROOT_HUB_ID}"]
        entries, redirects = self._physical_entries(nodes, root)
        identities = {
            node.key: {
                "ip": node.ip, "mac": node.mac, "dns": (node.fqdn, node.hostname, *entries[node.key]["monitoring_names"]),
                "serial": entries[node.key]["serial"],
                "ips": entries[node.key]["ips"], "macs": entries[node.key]["macs"],
                "zabbix_host_id": node.fields.get("Zabbix host ID"),
                "interface_map": parse_interface_map(node.fields.get("Zabbix interfaces")),
                "interfaces": entries[node.key]["interfaces"],
                "sites": {row["remote_device"].removeprefix("site:") for row in root.relationship_evidence or ()
                          if row["relationship_type"] == "site_membership" and row["classification"] in ("confirmed", "inferred")
                          and row["local_device"] == node.key},
                "object_kind": "endpoint" if node.topology_role == "endpoint" else "infrastructure"
                if node.topology_role and node.topology_role != "remote_site" else "unknown",
            }
            for node in nodes.values()
        }
        for key, identity in entries.items():
            if not identity.get("hypervisor"):
                continue
            addr, macs, names = [], [], []
            for alias in identity["aliases"]:
                if isinstance(alias, str):
                    if mac := parse_mac(alias):
                        macs.append(mac)
                    else:
                        addr.append(alias)
                        names.append(alias)
            identities[key] = {"ips": addr, "macs": macs, "dns": names, "interfaces": identity["interfaces"],
                               "object_kind": "infrastructure"}
        for node in nodes.values():
            for row in node.relationship_evidence or ():
                if row["relationship_type"] != "unifi_device" or row["freshness"] != "current":
                    continue
                key, context = row["local_device"], row["context"]
                ident = identities.setdefault(key, {"interfaces": entries[key]["interfaces"],
                                                    "object_kind": "infrastructure"})
                ident["ips"] = (*ident.get("ips", ()), context.get("ip"))
                ident["macs"] = (*ident.get("macs", ()), context.get("mac"))
                ident["dns"] = (*ident.get("dns", ()), context.get("controller_name"))
                source = row["source"]
                label = (root.topology_collections or {}).get(source, {}).get("label")
                ident.setdefault("sites", set()).update(value.casefold() for value in (source.partition(":")[2], label) if value)
        for row in root.relationship_evidence or ():
            if row["relationship_type"] not in ("guest_placement", "virtual_interface"):
                continue
            key, context = row["local_device"], row["context"]
            ident = identities.setdefault(key, {"ips": [], "macs": [], "dns": [], "interfaces": []})
            if row["relationship_type"] == "guest_placement" and context.get("name"):
                ident["dns"].append(context["name"])
            elif row["relationship_type"] == "virtual_interface":
                ident["interfaces"].append({
                    "name": row["local_interface"], "altnames": [context.get("guest_name")],
                })
                if row["freshness"] == "current":
                    if mac := parse_mac(context.get("mac")):
                        ident["macs"].append(mac)
                    ident["ips"].extend(value.split("/", 1)[0] for value in context.get("addresses", ()))
        redirects.update(canonical_aliases(root.relationship_evidence or ()))
        for physical, virtual in redirects.items():
            if physical not in identities or virtual not in identities:
                continue
            data, target = identities.pop(physical), identities[virtual]
            target["zabbix_host_ids"] = (*target.get("zabbix_host_ids", ()), *data.get("zabbix_host_ids", ()),
                                         *str(data.get("zabbix_host_id") or "").split(","))
            target["interface_map"] = {**(data.get("interface_map") or {}), **(target.get("interface_map") or {})}
            target["sites"] = set(target.get("sites", ())) | set(data.get("sites", ()))
            target["interfaces"] = [*target.get("interfaces", ()), *data.get("interfaces", ())]
            target["macs"] = (*target.get("macs", ()), *data.get("macs", ()), data.get("mac"))
            target["ips"] = (*target.get("ips", ()), *data.get("ips", ()), data.get("ip"))
            target["dns"] = (*target.get("dns", ()), *data.get("dns", ()))
        by_node, statuses = zabbix_evidence(connection, self._zabbix, identities, dt_util.utcnow())
        for key, evidence in by_node.items():
            node = nodes.get(key, root)
            node.relationship_evidence = [*(node.relationship_evidence or []), *(asdict(row) for row in evidence)]
        root.topology_collections = {**(root.topology_collections or {}), **statuses}

    def _attach_taps(self, nodes: dict[str, Node]) -> None:
        try:
            taps = parse_taps(self.opts[CONF_TAPS])
        except ValueError:
            taps = []
        root = nodes[f"hub:{ROOT_HUB_ID}"]
        entries, redirects = self._physical_entries(nodes, root)
        redirects.update(canonical_aliases(root.relationship_evidence or ()))
        management = PhysicalEndpoints(entries, redirects)
        bindings = {tap.id: management.device(tap.management_device) for tap in taps if tap.management_device}
        claims = Counter(key for key, state in bindings.values() if state == "resolved")
        for tap in taps:
            entries[f"tap:{tap.id}"] = {
                "aliases": (tap.id,), "interfaces": [{"name": port} for port in (*tap.network_ports, *tap.monitor_ports)],
            }
        endpoints = PhysicalEndpoints(entries, redirects)
        for tap in taps:
            key, state = bindings.get(tap.id, (None, None))
            device = nodes.get(key) if state == "resolved" else None
            if state == "resolved" and (
                key == root.key or (self._forti_reads and key == self._fortigate_node_key(nodes))
                or (device and device.topology_role in ("router", "firewall", "isp"))
                or claims[key] > 1 or entries[key].get("hypervisor")
            ):
                state = "conflicting"
            management_key = key if state == "resolved" else None
            reported = {}
            for port in (*tap.network_ports, *tap.monitor_ports):
                if management_key is None:
                    break
                canonical, match = management.interface(management_key, port)
                if match != "resolved":
                    continue
                interface = management.interface_details(management_key, canonical)
                if interface:
                    reported[port] = [{field: interface.get(field) for field in (
                        "id", "name", "if_index", "admin_status", "oper_status", "up", "speed_mbps",
                        "source", "observed_at", "freshness",
                    )}]
            rows = tap_evidence(
                tap, entries.keys(), reported, endpoints=endpoints,
                management_key=management_key, management_status=state,
            )
            root.relationship_evidence = [*(root.relationship_evidence or []), *(asdict(row) for row in rows)]
            if root.topology_collections is None:
                root.topology_collections = {}
            root.topology_collections[f"tap:{tap.id}"] = asdict(CollectionStatus("success", tap.verified_at, tap.verified_at))
        self._reconcile_verified_cabling(nodes, endpoints)

    @staticmethod
    def _attach_capture_paths(nodes: dict[str, Node]) -> None:
        root = nodes[f"hub:{ROOT_HUB_ID}"]
        if not any(row["relationship_type"] == "tap_port" for row in root.relationship_evidence or ()):
            return
        now = dt_util.utcnow()
        evidence = [row for node in nodes.values() for row in node.relationship_evidence or ()]
        paths, truncated = capture_paths(evidence, now)
        root.relationship_evidence = [*(root.relationship_evidence or []), *(asdict(path) for path in paths)]
        if truncated:
            stamp = now.isoformat()
            root.topology_collections["tap:capture_paths"] = asdict(CollectionStatus(
                "partial", stamp, None, ("capture_path_limit",),
            ))

    def _physical_entries(self, nodes: dict[str, Node], root: Node) -> tuple[dict, dict]:
        entries = {}
        hubs = {f"hub:{hub['id']}": hub for hub in self.opts[CONF_HUBS]}
        mac_claims = {}
        interface_claims = defaultdict(set)
        for key, node in nodes.items():
            interfaces = [dict(row) for row in node.interfaces or ()]
            names = {row["name"] for row in interfaces}
            interfaces.extend({**row, "physical": True} for row in node.ports or () if row["name"] not in names and row["name"])
            hub = hubs.get(key, {})
            record = self._hub_record(hub) if hub else self._seen.get(key, {})
            identity_mac = parse_mac(node.mac)
            if identity_mac:
                mac_claims.setdefault(identity_mac, set()).add(key)
            snmp = (self._snmp_info(hub) if hub else record.get("snmp")) or {}
            verified = tuple(part.strip() for part in node.fields.get("Hostname aliases", "").split(",")[:32] if part.strip())
            macs = tuple(sorted({mac for row in interfaces if row.get("freshness") == "current"
                                 and (mac := parse_mac(row.get("mac")))} | ({identity_mac} if identity_mac else set())))
            if node.kind == "hub" and node.topology_role not in ("endpoint", "remote_site"):
                for mac in macs:
                    interface_claims[mac].add(key)
            serial = next((serial for serial, hub_id in self._forti_hubs.items() if key == f"hub:{hub_id}"), hub.get("forti_serial"))
            switch = next((sw for sw in self._forti.values() if serial and sw.serial.casefold() == serial.casefold()), None)
            switch_status = self._forti_reads.get(STATUS_PATH)
            management_ip = switch.ip if switch and switch_status and switch_status.status.status == "success" else None
            ips = tuple(address for address in (node.ip, management_ip) if address)
            entries[key] = {
                "aliases": (
                    node.name, node.ip, node.mac, node.hostname, node.fqdn, key.removeprefix("hub:"),
                    hub.get("name"), hub.get("forti_serial"), switch.switch_id if switch else None,
                    snmp.get("name"), *verified, *macs, *ips,
                ),
                "interfaces": interfaces, "macs": macs, "ips": ips, "verified_names": verified,
                "managed_ips": (management_ip,) if management_ip else (),
                "serial": serial, "monitoring_names": (*verified, switch.switch_id if switch else None),
            }
        for key, record in self._seen.items():
            mac = parse_mac(record.get("mac"))
            if key in entries or not record.get("discovered") or not mac:
                continue
            # A hub and its raw discovery record can describe the same management MAC.
            owners = mac_claims.get(mac, set()) | interface_claims[mac]
            aliases = (mac, record.get("hostname"), record.get("fqdn"),
                       (record.get("snmp") or {}).get("name"))
            if len(owners) == 1:
                entry = entries[next(iter(owners))]
                entry["aliases"] = (*entry["aliases"], *aliases)
            elif not owners:
                entries[key] = {"aliases": (*aliases, record.get("ip")), "interfaces": []}
        if self._forti_reads:
            key = self._fortigate_node_key(nodes)
            entry = entries.setdefault(key, {"aliases": (), "interfaces": []})
            if address := self._fortigate_address():
                entry["aliases"] = (*entry["aliases"], address)
                try:
                    address = str(ipaddress.ip_address(address))
                except ValueError:
                    pass
                else:
                    entry["ips"] = (*entry.get("ips", ()), address)
            entry["normalize_interface"] = fortigate_interface_name
            names = {row["name"] for row in entry["interfaces"]}
            freshness = "stale" if self._forti_reads[INTERFACES_PATH].status.status == "failed" else "current"
            entry["interfaces"].extend({**row, "freshness": freshness} for row in self._fgt_ports.values()
                                       if row["name"] not in names)
            if freshness == "current":
                macs = tuple(mac for row in self._fgt_ports.values() if (mac := parse_mac(row.get("mac"))))
                entry["macs"] = (*entry.get("macs", ()), *macs)
                entry["aliases"] = (*entry["aliases"], *macs)
        for node in nodes.values():
            for row in node.relationship_evidence or ():
                if row["relationship_type"] not in ("unifi_device", "unifi_port", "interface_configuration"):
                    continue
                key, context = row["local_device"], row["context"]
                entry = entries.setdefault(key, {"aliases": (), "interfaces": []})
                if row["relationship_type"] == "interface_configuration":
                    if row["freshness"] == "current" and row["local_interface"]:
                        entry["interfaces"].append({**context, "name": row["local_interface"], "alias": context.get("description")})
                        addresses = tuple(value.split("/", 1)[0] for value in (
                            context.get("address"), *(context.get("addresses") or ()),
                        ) if value)
                        entry["ips"] = (*entry.get("ips", ()), *addresses)
                        entry["aliases"] = (*entry["aliases"], *addresses)
                        if row["source"].startswith("fortigate_interface_config"):
                            entry["managed_ips"] = (*entry.get("managed_ips", ()), *addresses)
                elif row["relationship_type"] == "unifi_device" and row["freshness"] == "current":
                    entry["aliases"] = (*entry["aliases"], context.get("controller_name"), context.get("mac"), context.get("ip"))
                    if mac := parse_mac(context.get("mac")):
                        entry["macs"] = (*entry.get("macs", ()), mac)
                    if address := context.get("ip"):
                        entry["ips"] = (*entry.get("ips", ()), address)
                elif row["relationship_type"] == "unifi_device":
                    continue
                elif row["local_interface"] not in {item.get("name") for item in entry["interfaces"]}:
                    entry["interfaces"].append({
                        "name": row["local_interface"], "controller_port": context["port"], "up": context.get("up"), "alias": context.get("alias"),
                        "if_index": context.get("if_index"), "mac": context.get("port_mac"),
                        "speed_mbps": context.get("speed_mbps"), "altnames": _port_names(context), "source": row["source"],
                        "observed_at": row["observed_at"], "freshness": row["freshness"],
                    })
                elif row["freshness"] == "current":
                    candidates = [item for item in entry["interfaces"] if item.get("name") == row["local_interface"]]
                    if len(candidates) == 1 and controller_interface(candidates, context) is candidates[0]:
                        item = candidates[0]
                        item["controller_port"] = context["port"]
                        item["altnames"] = sorted({*(item.get("altnames") or ()), *_port_names(context)})
        virtual_claims = {}
        for row in root.relationship_evidence or ():
            kind = row["relationship_type"]
            if kind not in ("virtual_host", "virtual_host_interface"):
                continue
            key, context = row["local_device"], row["context"]
            entry = entries.setdefault(key, {"aliases": (), "interfaces": [], "hypervisor": True})
            host = context.get("host") or context.get("name")
            aliases = (host, f"{context['cluster']}/{host}")
            if kind == "virtual_host":
                if row["freshness"] == "current":
                    aliases = (*aliases, context.get("ip"))
            else:
                entry["interfaces"].append({**context, "freshness": row["freshness"]})
                if row["freshness"] == "current":
                    mac = context.get("mac")
                    aliases = (*aliases, mac, *(value.split("/", 1)[0] for value in context["addresses"]))
                    if mac:
                        virtual_claims.setdefault(mac, set()).add(key)
            entry["aliases"] = (*entry["aliases"], *aliases)
        pairs = {}
        for mac, virtual in virtual_claims.items():
            physical = mac_claims.get(mac, set())
            if len(virtual) == len(physical) == 1:
                key = next(iter(physical))
                if nodes[key].topology_role == "endpoint":
                    pairs.setdefault(key, set()).update(virtual)
        redirects = {key: next(iter(peers)) for key, peers in pairs.items() if len(peers) == 1}
        # A device bound to a Zabbix host by the administrator, with no interface inventory
        # from another collector, uses the interface table it reported to Zabbix.
        bound = defaultdict(set)
        for key, node in nodes.items():
            if host := zabbix_id(node.fields.get("Zabbix host ID", "").strip()):
                bound[host].add(key)
        reported = None
        for host, keys in bound.items():
            key = next(iter(keys))
            if len(keys) == 1 and key in entries and not entries[key]["interfaces"]:
                if reported is None:
                    reported = reported_interfaces(self._zabbix.items, dt_util.utcnow())
                entries[key]["interfaces"] = [dict(row) for row in reported.get(host, ())]
        return entries, redirects

    @staticmethod
    def _reconcile_verified_cabling(nodes: dict[str, Node], endpoints: PhysicalEndpoints) -> None:
        occupied = {}
        capture_ports = {(row["remote_device"], row["remote_interface"]) for node in nodes.values()
                         for row in node.relationship_evidence or () if row["relationship_type"] == "monitor_cabling"
                         and row["remote_interface"] is not None}
        for node in nodes.values():
            for row in node.relationship_evidence or ():
                context = row["context"]
                if row["relationship_type"] in {"protocol_adjacency", "controller_uplink", "controller_client_port", "mac_reachability", "ip_reachability"}:
                    for side in ("local", "remote"):
                        device_field, port_field = f"{side}_device", f"{side}_interface"
                        device, reported = row[device_field], row[port_field]
                        canonical = endpoints.redirects.get(device, endpoints.redirects.get(identity(device), device)) if device else None
                        binding = context.get("interface_id") if side == "local" and row["freshness"] == "current" else None
                        port, state = endpoints.interface(canonical, binding or reported)
                        if binding and state != "resolved":
                            port, state = endpoints.interface(canonical, reported)
                        if state == "resolved":
                            context[f"{side}_interface_resolution"] = state
                        if canonical != device:
                            context[f"{side}_reference"] = device
                            row[device_field] = canonical
                        if state == "resolved" and port != reported:
                            context[f"{side}_interface_reference"] = reported
                            row[port_field] = port
                        if (canonical, port) in capture_ports:
                            context["layer"] = "monitoring"
                            context["passive_capture_observation"] = True
                if row["relationship_type"] not in ("physical_cabling", "monitor_cabling"):
                    continue
                if row["source"] == "manual_cabling":
                    # Verified cable conflicts are recomputed after resolving the endpoints.
                    row["classification"] = "confirmed"
                    original_device, original_port = row["remote_device"], row["remote_interface"]
                    remote, state = endpoints.device(original_device)
                    port, port_state = endpoints.interface(remote, original_port) if state == "resolved" else (
                        original_port, "unresolved",
                    )
                    local, local_state = endpoints.interface(row["local_device"], row["local_interface"])
                    context.update(
                        remote_reference=original_device, remote_interface_reference=original_port,
                        local_interface_reference=row["local_interface"], local_interface_resolution=local_state,
                        remote_device_resolution=state, remote_interface_resolution=port_state,
                        remote_declared=state == "unresolved",
                        node_key=remote if state == "resolved" else None,
                    )
                    row.update(local_interface=local, remote_device=remote, remote_interface=port)
                if row["freshness"] != "current":
                    continue
                a = row["local_device"], row["local_interface"]
                b = row["remote_device"], row["remote_interface"]
                for here, peer in ((a, b), (b, a)):
                    if here[0] is not None and here[1] is not None and peer[0] is not None:
                        occupied.setdefault(here, {}).setdefault(peer, []).append(row)
        for peers in occupied.values():
            if len({device for device, _port in peers}) > 1 or len({port for _device, port in peers} - {None}) > 1:
                for rows in peers.values():
                    for row in rows:
                        row["classification"] = "conflicting"

        evidence = [row for node in nodes.values() for row in node.relationship_evidence or ()]
        inline = {id(row) for reports in inline_adjacencies(evidence).values() for row in reports}
        for row in evidence:
            if (id(row) in inline or row["relationship_type"] not in ("protocol_adjacency", "controller_uplink")
                    or row["context"].get("layer") in ("wireless", "monitoring") or row["freshness"] != "current"):
                continue
            local, remote = row["local_device"], row["remote_device"]
            a = (local, row["local_interface"])
            b = (remote, row["remote_interface"])
            for here, peer in ((a, b), (b, a)):
                claims = occupied.get(here, {})
                if claims and not any(
                    device == peer[0] and (port is None or peer[1] is None or port == peer[1])
                    for device, port in claims
                ):
                    row["classification"] = "conflicting"
                    row["context"]["competes_with_verified_cabling"] = True
                    break
        observations = [row for row in evidence if id(row) not in inline
                        and row["relationship_type"] == "protocol_adjacency"]
        for raw, normalized in zip(observations, classify_conflicts([RelationshipEvidence(**row) for row in observations]), strict=True):
            raw["classification"] = normalized.classification

    def _refresh_unifi_wireless(self, now: datetime) -> None:
        snapshots = {}
        now_epoch = now.timestamp()
        for entry_id, rows in unifi_wireless(self.hass, now_epoch).items():
            previous = self._unifi_wireless.get(entry_id, ObservationSnapshot())
            if rows is not None:
                by_mac = {row.client_mac: row for row in previous.data or ()}
                updated = []
                for row in rows:
                    old = by_mac.get(row.client_mac)
                    if old and old.seen_at is not None and row.seen_at is not None:
                        if old.seen_at > row.seen_at:
                            if now_epoch - old.seen_at <= UNIFI_CLIENT_FRESH:
                                row = old
                        elif old.ap_mac != row.ap_mac and 0 < row.seen_at - old.seen_at <= UNIFI_CLIENT_FRESH:
                            row = replace(
                                row, previous_ap_mac=old.ap_mac, previous_seen_at=old.seen_at,
                                ap_change_observed_at=row.seen_at,
                            )
                        elif (
                            old.ap_mac == row.ap_mac and old.ap_change_observed_at is not None
                            and now_epoch - old.ap_change_observed_at <= UNIFI_CLIENT_FRESH
                        ):
                            row = replace(
                                row, previous_ap_mac=old.previous_ap_mac, previous_seen_at=old.previous_seen_at,
                                ap_change_observed_at=old.ap_change_observed_at,
                            )
                    updated.append(row)
                rows = updated
            snapshots[entry_id] = previous.with_result(rows, now.isoformat())
        self._unifi_wireless = snapshots

    def _attach_unifi_ports(self, nodes: dict[str, Node]) -> None:
        now = dt_util.utcnow()
        root = nodes[f"hub:{ROOT_HUB_ID}"]
        macs: dict[str, list[Node]] = {}
        for node in nodes.values():
            if mac := parse_mac(node.mac):
                macs.setdefault(mac, []).append(node)
        titles = {entry.entry_id: entry.title for entry in unifi_entries(self.hass)}
        reported = unifi_ports(self.hass, now.timestamp())
        managed = {mac for records, _reasons in reported.values() for record in records if (mac := parse_mac(record["mac"]))}
        port_names: dict[tuple[str, str, int], str | int] = {}
        healthy: set[str] = set()

        def key_for(mac: str | None) -> str | None:
            """The map node with this MAC, else the controller's own identity for it, else the bare MAC."""
            mac = parse_mac(mac)
            found = macs.get(mac, ()) if mac else ()
            return found[0].key if len(found) == 1 else f"unifi:{mac}" if mac in managed else mac

        def record_row(device, interface, kind, source, timestamp, freshness, classification, remote, remote_interface, context):
            owner = nodes.get(device) or root
            if owner.relationship_evidence is None:
                owner.relationship_evidence = []
            owner.relationship_evidence.append(asdict(RelationshipEvidence(
                device, interface, None, kind, source, timestamp, freshness, classification, remote, remote_interface, context,
            )))

        for entry_id, (records, reasons) in sorted(reported.items(), key=lambda item: (
            bool(item[1][1] & {"controller_disconnected", "controller_entry_not_loaded"}), item[0],
        )):
            source = f"unifi_ports:{entry_id}"
            stamp = now.isoformat()
            observed = max((record["observed"] for record in records if record["observed"]), default=None)
            status = "partial" if reasons else "success"
            if reasons & {"controller_disconnected", "controller_entry_not_loaded"} or not records and reasons:
                status = "failed"
            if root.topology_collections is None:
                root.topology_collections = {}
            root.topology_collections[source] = {**asdict(CollectionStatus(
                status, stamp, dt_util.utc_from_timestamp(observed).isoformat() if observed else None, tuple(sorted(reasons)),
            )), "label": titles.get(entry_id)}
            links = []
            for record in records:
                mac = parse_mac(record["mac"])
                if not mac:
                    continue
                # A second controller that is down must not repeat or age a device the first one reports.
                if status == "failed" and mac in healthy:
                    continue
                device = key_for(mac)
                owner = nodes.get(device)
                timestamp = dt_util.utc_from_timestamp(record["observed"]).isoformat() if record["observed"] else None
                confidence = "confirmed" if timestamp else "unknown"
                if "neighbor" in record:
                    links.append((record, device, timestamp))
                    continue
                if "port" not in record:
                    remote = key_for(record["uplink_mac"])
                    known = remote if remote in nodes and remote != device else None
                    record_row(
                        device, None, "unifi_device", source, timestamp, record["freshness"], confidence, known, None,
                        {"layer": "physical", **record,
                         "uplink_resolution": "resolved" if known else "unresolved" if record["uplink_mac"] else None},
                    )
                    if remote and remote != device:
                        links.append((record, device, timestamp))
                    continue
                interface = record["name"] or f"Port {record['port']}"
                if owner is not None:
                    inventory = owner.interfaces or []
                    matched = controller_interface(inventory, {**record, "mac": record.get("port_mac")})
                    if matched is not None:
                        interface = matched["name"] or interface
                        if record["freshness"] == "current":
                            matched["altnames"] = sorted(
                                (set(matched.get("altnames") or ()) | set(_port_names(record))) - {interface})
                            matched["controller_port"] = record["port"]
                            matched["physical"] = True
                    elif not any(row.get("id") == f"unifi-port:{record['port']}" and row.get("source") == source
                                 for row in inventory):
                        owner.interfaces = [*inventory, {
                            **record, "name": interface, "mac": record.get("port_mac"),
                            "altnames": _port_names(record), "id": f"unifi-port:{record['port']}",
                            "controller_port": record["port"], "physical": True, "source": source, "observed_at": timestamp,
                            "oper_status": {True: 1, False: 2}.get(record["up"]), "duplex": {True: "full", False: "half"}.get(record["full_duplex"]),
                            "traffic": _controller_traffic(record),
                        }]
                port_names[entry_id, device, record["port"]] = interface
                record_row(device, interface, "unifi_port", source, timestamp, record["freshness"], confidence, None, None,
                           {"layer": "physical", **record})
            for record, device, timestamp in links:
                if neighbor := record.get("neighbor"):
                    remote = key_for(parse_mac(neighbor["chassis_id"])) or neighbor["chassis_id"]
                    if remote == device:
                        continue
                    record_row(
                        device, port_names.get((entry_id, device, neighbor["port"]), f"Port {neighbor['port']}"), "protocol_adjacency", source, timestamp,
                        record["freshness"], "confirmed" if neighbor["remote_port"] else "unknown", remote, neighbor["remote_port"],
                        {"protocol": "lldp", "node_key": remote if remote in nodes else None, "chassis_id": neighbor["chassis_id"],
                         "system_name": neighbor["system_name"], "reported_by": "controller"},
                    )
                    continue
                remote = key_for(record["uplink_mac"])
                local, peer = record["uplink_port"], record["uplink_remote_port"]
                reported_type = (record["uplink_type"] or "").casefold()
                wireless = reported_type in {"wireless", "mesh"}
                wired = reported_type in {"wire", "wired", "ethernet"} or not reported_type and any(
                    (entry_id, owner, number) in port_names for owner, number in ((device, local), (remote, peer))
                )
                record_row(
                    device, port_names.get((entry_id, device, local), f"Port {local}") if wired and local is not None else None, "controller_uplink", source, timestamp,
                    record["freshness"], "inferred" if wired or wireless else "unknown", remote,
                    port_names.get((entry_id, remote, peer), f"Port {peer}") if wired and peer is not None else None,
                    {"layer": "wireless" if wireless else "physical" if wired else "unknown", "node_key": remote if remote in nodes else None,
                     "uplink_type": record["uplink_type"],
                     "reported_local_port": local, "reported_remote_port": peer,
                     "speed_mbps": record["uplink_speed_mbps"]},
                )
            if status != "failed":
                healthy.update(mac for record in records if (mac := parse_mac(record["mac"])))
        for entry_id, rows in unifi_wired_clients(self.hass, now.timestamp()).items():
            for row in rows:
                switch, client = key_for(row["switch_mac"]), key_for(row["client_mac"])
                # One row per client, on the client when it is on the map. The controller learned the address on this
                # port, which is reachability and not proof of a cable.
                owner = nodes.get(client) or nodes.get(switch)
                if owner is None or switch == client:
                    continue
                if owner.relationship_evidence is None:
                    owner.relationship_evidence = []
                owner.relationship_evidence.append(asdict(RelationshipEvidence(
                    switch, port_names.get((entry_id, switch, row["port"]), f"Port {row['port']}"), None, "controller_client_port",
                    f"unifi_ports:{entry_id}", dt_util.utc_from_timestamp(row["seen_at"]).isoformat(), "current", "inferred", client, None,
                    {"layer": "physical", "node_key": client if client in nodes else None, "system_name": row["client_name"],
                     "mac": row["client_mac"], "vlan_id": row["vlan_id"], "network": row["network"], "link_mbps": row["link_mbps"]},
                )))

    def _attach_unifi_wireless(self, nodes: dict[str, Node]) -> None:
        if not self._unifi_wireless:
            return
        by_mac: dict[str, list[Node]] = {}
        for node in nodes.values():
            if mac := parse_mac(node.mac):
                by_mac.setdefault(mac, []).append(node)
        root = nodes[f"hub:{ROOT_HUB_ID}"]
        entries = unifi_entries(self.hass)
        titles = {entry.entry_id: entry.title for entry in entries}
        reasons = {entry.entry_id: entry.reason for entry in entries}
        # Clients a reachable controller reports now. Another controller's last known copy adds nothing.
        current = {
            row.client_mac for snapshot in self._unifi_wireless.values() if snapshot.status.status != "failed" for row in snapshot.data or ()
        }
        for entry_id, snapshot in self._unifi_wireless.items():
            status = snapshot.status
            collection = f"unifi_wireless:{entry_id}"
            if root.topology_collections is None:
                root.topology_collections = {}
            root.topology_collections[collection] = {
                **asdict(status), "label": titles.get(entry_id), "reasons": (reasons[entry_id],) if reasons.get(entry_id) else status.reasons,
            }
            for row in snapshot.data or ():
                if status.status == "failed" and row.client_mac in current:
                    continue
                client_mac, ap_mac = parse_mac(row.client_mac), parse_mac(row.ap_mac)
                clients = by_mac.get(client_mac, ())
                client = clients[0] if len(clients) == 1 else None
                aps = by_mac.get(ap_mac, ())
                ap = aps[0] if len(aps) == 1 else None
                owner = client or ap or root
                if not client_mac or not ap_mac:
                    continue
                if owner.relationship_evidence is None:
                    owner.relationship_evidence = []
                observed = dt_util.utc_from_timestamp(row.seen_at).isoformat() if row.seen_at is not None else None
                freshness = "stale" if status.status == "failed" else "current" if observed else "unknown"
                evidence = RelationshipEvidence(
                    client.key if client else client_mac, None, None, "wireless_association", collection,
                    observed, freshness, "confirmed" if observed else "unknown", ap.key if ap else ap_mac, parse_mac(row.bssid),
                    {"layer": "wireless", **asdict(row)},
                )
                owner.relationship_evidence.append(asdict(evidence))

    def _fgt_port_of(self, ip: str | None, mac: str | None = None) -> str | None:
        """The FortiGate physical port an address sits behind, when it is on a port with a subnet of its own."""
        if not ip or ip not in self._fgt_arp or not self._fortigate_is_gateway():
            return None
        observed_mac, intf = self._fgt_arp[ip]
        if mac and observed_mac != mac:
            return None
        names = {p["name"] for p in self._fgt_ports.values()}
        return intf if intf in names else None

    def _port_hub_placements(self, now: datetime) -> dict[str, str]:
        """{device key: hub id} for devices on a routed FortiGate port that has exactly one hub on it."""
        if not self._fgt_arp or not self._fgt_ports or not self._fortigate_is_gateway():
            return {}
        hubs_on: dict[str, list[str]] = {}
        for hub in self.opts[CONF_HUBS]:
            if hub["id"] == ROOT_HUB_ID:
                continue
            port = self._fgt_port_of(hub.get("host"))
            if port:
                hubs_on.setdefault(port, []).append(hub["id"])
        out: dict[str, str] = {}
        hub_hosts = {h.get("host") for h in self.opts[CONF_HUBS]}
        for key, rec in self._seen.items():
            if key.startswith(("hub:", f"{INTERNET_KEY}:")):
                continue
            ip = self._device_address(key, now).ip
            if ip in hub_hosts:
                continue
            port = self._fgt_port_of(ip, normalize_mac(rec.get("mac")))
            if port and len(hubs_on.get(port, [])) == 1:
                out[key] = hubs_on[port][0]
        return out

    def _attach_fortigate_ports(self, nodes: dict[str, Node]) -> None:
        """When the router is a FortiGate NetOrbit can read: its physical ports as the router's port view, and each
        hub LLDP hears on one of them told which port that is."""
        root = nodes.get(f"hub:{ROOT_HUB_ID}")
        if root is None or not self._fgt_ports or not self._fortigate_is_gateway():
            return
        serials = {h["id"]: h.get("forti_serial") for h in self.opts[CONF_HUBS] if h.get("forti_serial")}
        on_port: dict[int, list[str]] = {}
        for nb in self._fgt_neighbors:
            if nb["port"] is None:
                continue
            hub = self._hub_for_neighbor(nodes, nb, serials)
            if hub is not None and hub.key not in on_port.get(nb["port"], []):
                on_port.setdefault(nb["port"], []).append(hub.key)
        # On a routed port, whatever hangs straight off the router and the FortiGate hears there is on that port.
        number = {p["name"]: n for n, p in self._fgt_ports.items()}
        root_key = f"hub:{ROOT_HUB_ID}"
        for node in nodes.values():
            if node.link != ROOT_HUB_ID or node.key == root_key or node.kind not in ("hub", "device"):
                continue
            port = self._fgt_port_of(node.ip, node.mac)
            if port and node.key not in on_port.get(number[port], []):
                on_port.setdefault(number[port], []).append(node.key)
        ports = []
        for n, info in sorted(self._fgt_ports.items()):
            keys = on_port.get(n, [])
            ports.append({
                "port": n, "name": info["name"], "label": info["label"], "alias": info["alias"], "speed": info["speed"],
                "up": info["up"], "uplink": info["name"].lower().startswith("wan") and bool(info["up"]),
                "nodes": keys, "macs": 0,
            })
            for key in keys:
                child = nodes[key]
                child.port, child.port_name, child.port_speed = n, info["name"], info["speed"]
        root.ports = ports

    def _hub_for_neighbor(
        self, nodes: dict[str, Node], nb: dict[str, Any], serials: dict[str, str], *, exact_only: bool = False,
    ) -> Node | None:
        """The hub an LLDP neighbour is, strongest evidence first: a FortiSwitch's serial, then an exact MAC, the
        management IP, the name, and only then a MAC close to the neighbour's (when just one hub has one)."""
        name = (nb.get("system_name") or "").lower()
        macs = {m for m in (nb.get("mac"), nb.get("chassis")) if m}
        hubs = [n for n in nodes.values() if n.kind == "hub" and n.key != f"hub:{ROOT_HUB_ID}"]
        tests = (
            lambda n: bool(name) and (serials.get(n.key.split(":", 1)[1]) or "").lower() == name,
            lambda n: bool(n.mac) and n.mac.lower() in macs,
            lambda n: bool(nb.get("ip")) and n.ip == nb["ip"],
            lambda n: bool(name) and n.name.lower() == name,
        )
        for test in tests[:3] if exact_only else tests:
            hit = [n for n in hubs if test(n)]
            if len(hit) == 1:
                return hit[0]
        if exact_only:
            return None
        near = [n for n in hubs if n.mac and any(macs_close(n.mac.lower(), m) for m in macs)]
        return near[0] if len(near) == 1 else None

    def _mark_connected_switches(self, nodes: dict[str, Node], addressless: dict[str, str], now: datetime) -> None:
        """A managed FortiSwitch with no address and nothing online behind it is online while the FortiGate reports it connected."""
        read = self._forti_reads.get(STATUS_PATH)
        if read is None or read.status.status != "success":
            return
        for serial, hub_id in self._forti_hubs.items():
            key, switch = f"hub:{hub_id}", self._forti.get(serial)
            if key in addressless and switch is not None and switch.connected and nodes[key].status != STATUS_ONLINE:
                nodes[key].status, nodes[key].last_seen = STATUS_ONLINE, now.isoformat()

    @staticmethod
    def _rollup_hubs(nodes: dict[str, Node], addressless: dict[str, str]) -> None:
        """Set each addressless hub's status and last seen from its children, deepest hubs first."""
        children: dict[str, list[Node]] = {}
        for node in nodes.values():
            if node.link:
                children.setdefault(node.link, []).append(node)
        done: set[str] = set()

        def resolve(key: str) -> None:
            if key in done:
                return
            done.add(key)  # before recursing, so a bad parent loop can't recurse forever
            kids = children.get(addressless[key], [])
            for kid in kids:
                if kid.key in addressless:
                    resolve(kid.key)
            node = nodes[key]
            node.status = rollup_status([(k.status, k.sleepy) for k in kids])
            seen = [k.last_seen for k in kids if k.last_seen and (k.status == STATUS_ONLINE or not k.sleepy)]
            node.last_seen = max(seen, key=datetime.fromisoformat) if seen else None

        for key in addressless:
            resolve(key)

    @staticmethod
    def _status(online: bool, rec: dict[str, Any], now: datetime, stale_after: timedelta) -> str:
        last = rec.get("last_seen")
        first = rec.get("first_seen")
        return compute_status(
            online,
            datetime.fromisoformat(last) if last else None,
            datetime.fromisoformat(first) if first else now,
            now,
            stale_after,
        )

    def _fire_transitions(self, data: NetOrbitData) -> None:
        for key, node in data.nodes.items():
            prev = self._prev_status.get(key)
            if key == INTERNET_KEY:
                if prev == STATUS_ONLINE and node.status == STATUS_STALE:
                    self.hass.bus.async_fire(EVENT_INTERNET_DOWN, {"since": self._internet_changed})
                elif prev == STATUS_STALE and node.status == STATUS_ONLINE:
                    self.hass.bus.async_fire(EVENT_INTERNET_UP, {"since": self._internet_changed})
                self._prev_status[key] = node.status
                continue
            if prev is not None and prev != node.status:
                payload = {"name": node.name, "ip": node.ip, "mac": node.mac, "kind": node.kind, "last_seen": node.last_seen}
                if node.status == STATUS_STALE and not node.sleepy:
                    self.hass.bus.async_fire(EVENT_DEVICE_STALE, payload)
                elif prev == STATUS_STALE and node.status == STATUS_ONLINE:
                    self.hass.bus.async_fire(EVENT_DEVICE_RECOVERED, payload)
            self._prev_status[key] = node.status

    # ----- lookups used by services, the options flow and AI tools ------------

    def known_device(self, key: str) -> dict[str, Any] | None:
        return self._seen.get(key)

    def find_key(self, mac: str | None = None, ip: str | None = None) -> str | None:
        """Find a device key by MAC or IP."""
        mac = normalize_mac(mac)
        if mac:
            if mac in self._seen:
                return mac
            matches = [key for key, rec in self._seen.items()
                       if not key.startswith("hub:") and normalize_mac(rec.get("mac") or key) == mac]
            if len(matches) == 1:
                return matches[0]
        if ip:
            if self.data:
                matches = [key for key, node in self.data.nodes.items() if node.kind == "device" and node.ip == ip]
                if matches:
                    return matches[0] if len(matches) == 1 else None
            now = dt_util.utcnow()
            matches = [key for key in self._seen if not key.startswith("hub:")
                       and (not self.data or key not in self.data.nodes) and self._device_address(key, now).ip == ip]
            if len(matches) == 1:
                return matches[0]
        return mac

    def resolve_device(self, ref: str) -> str | None:
        """Find a device from a MAC, IP, key or name (exact name first, then a unique partial match)."""
        if not ref:
            return None
        ref = str(ref).strip()
        key = self.find_key(mac=ref) if normalize_mac(ref) else None
        if key and key in self._seen:
            return key
        key = self.find_key(ip=ref)
        if key and key in self._seen:
            return key
        if ref in self._seen:
            return ref
        nodes = self.data.nodes if self.data else {}
        low = ref.lower()
        exact = [k for k, n in nodes.items() if n.kind == "device" and n.name.lower() == low]
        if len(exact) == 1:
            return exact[0]
        names = {k: self._discovered_name(k, r).lower() for k, r in self._seen.items() if not k.startswith("hub:")}
        exact = [k for k, n in names.items() if n == low]
        if len(exact) == 1:
            return exact[0]
        partial = [k for k, n in nodes.items() if n.kind == "device" and low in n.name.lower()]
        return partial[0] if len(partial) == 1 else None

    def resolve_hub(self, ref: str) -> str | None:
        """Find a hub from its id, name, IP or MAC."""
        if not ref:
            return None
        ref = str(ref).strip().removeprefix("hub:")
        low = ref.lower()
        mac = normalize_mac(ref)
        # An exact id wins over a name: the card sends ids, and a renamed hub's old id can equal another hub's name.
        for hub in self.opts[CONF_HUBS]:
            if hub["id"] == ref:
                return hub["id"]
        for hub in self.opts[CONF_HUBS]:
            if hub["id"] == ref or (hub.get("name") or "").lower() == low or hub.get("host") == ref:
                return hub["id"]
        if mac:
            # The hub with exactly this MAC first; a near one (a radio MAC a few off the LAN MAC) only
            # when it is the only hub that close, so neighbouring access points are never confused.
            hub_id = self._hub_for_mac(mac)
            if hub_id:
                return hub_id
        partial = [h["id"] for h in self.opts[CONF_HUBS] if low in (h.get("name") or "").lower()]
        return partial[0] if len(partial) == 1 else None

    def match_addresses(self, macs: list[str], ips: list[str]) -> tuple[list[str], list[str]]:
        """Map pasted MACs/IPs to known device keys. Returns (matched keys, unmatched addresses)."""
        matched: list[str] = []
        unmatched: list[str] = []
        for mac in macs:
            key = mac if mac in self._seen else None
            if key is None:
                # A radio MAC in the list might be one byte off the device's real MAC.
                for k, rec in self._seen.items():
                    if not k.startswith("hub:") and macs_close(rec.get("mac"), mac, spread=0):
                        key = k
                        break
            if key and key not in matched and not self._is_hub_address(key, None):
                matched.append(key)
            elif key is None:
                unmatched.append(mac.upper())
        for ip in ips:
            key = self.find_key(ip=ip)
            if key and key in self._seen and key not in matched and not self._is_hub_address(None, ip):
                matched.append(key)
            elif not key:
                unmatched.append(ip)
        return matched, unmatched

    def seed_device(self, mac: str | None, ip: str | None) -> str:
        """Remember a device given by hand (for example from a pasted list) even if no sweep found it yet."""
        mac = normalize_mac(mac)
        key = self._legacy_mac_keys.get(mac, mac) if mac else f"ip:{ip}"
        rec = self._seen.setdefault(key, {"first_seen": dt_util.utcnow().isoformat(), "discovered": bool(mac)})
        if mac:
            rec["mac"] = mac
        if ip:
            rec["ip"] = ip
        return key


def _read_arp() -> dict[str, str]:
    try:
        with open("/proc/net/arp", encoding="ascii") as fh:
            return parse_proc_arp(fh.read())
    except OSError:
        return {}


def _iface_mac(name: str) -> str | None:
    """The MAC of one of this machine's network interfaces, from sysfs."""
    if not name or "/" in name or name.startswith("."):
        return None
    try:
        with open(f"/sys/class/net/{name}/address", encoding="ascii") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def _reverse_dns(ip: str) -> str | None:
    try:
        return socket.gethostbyaddr(ip)[0]
    except (OSError, UnicodeError):
        return None


def _ip_sort(ip: str) -> tuple[int, ...]:
    return tuple(int(p) for p in ip.split("."))


def _lldp_interface(
    neighbor: LldpNeighbor, inventory: InterfaceInventory | None, bridge: bool | None,
) -> int | None:
    if inventory is None:
        return None
    port = neighbor.local_port_number
    index = inventory.bridge_ports.get(port) if bridge else port if bridge is False else None
    field = {1: "alias", 5: "name"}.get(neighbor.local_subtype)
    named = [
        candidate for candidate, info in inventory.interfaces.items()
        if getattr(info, field) == neighbor.local_id
    ] if field and neighbor.local_id else []
    if index in inventory.interfaces:
        return index if not named or index in named else None
    return named[0] if len(named) == 1 else None


def _port_names(record: dict[str, Any]) -> list[str]:
    """Other names people and neighbours use for one numbered controller port."""
    names = {f"Port {record['port']}", f"Port{record['port']}", record.get("alias"), record.get("name")}
    return sorted(name for name in names if name)


def _controller_traffic(record: dict[str, Any]) -> dict[str, Any] | None:
    speed, out = record.get("speed_mbps"), {}
    for side in ("rx", "tx"):
        rate = record.get(f"{side}_bps")
        if rate is not None:
            out[f"{side}_bps"] = rate
            if speed and rate <= speed * 1_000_000:
                out[f"{side}_utilization_pct"] = round(rate / (speed * 10_000), 2)
    return out or None


def _port_dict(info: Any) -> dict[str, Any]:
    """A PortInfo (or a plain dict, as tests pass) as a dict."""
    if isinstance(info, dict):
        return info
    return {key: getattr(info, key, None) for key in ("name", "alias", "speed", "up", "if_index")}


def _forti_depth(switches: dict[str, Any], serial: str) -> int:
    """How many switches lie between this FortiSwitch and the FortiGate."""
    depth, seen = 0, set()
    sw = switches.get(serial)
    while sw is not None and sw.parent and sw.parent not in seen:
        seen.add(sw.parent)
        depth += 1
        sw = switches.get(sw.parent)
    return depth
