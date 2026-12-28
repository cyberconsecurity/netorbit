"""Constants for NetOrbit."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "netorbit"
VERSION: Final = "2026.12.0rc29"

# Config entry data
CONF_SUBNET: Final = "subnet"
# More subnets swept onto the same map (VLANs). Options, so they can be changed after setup.
CONF_EXTRA_SUBNETS: Final = "extra_subnets"
MAX_EXTRA_SUBNETS: Final = 4
# Count a device the UniFi controller reports as connected as online, even when it ignores pings.
CONF_CONTROLLER_PRESENCE: Final = "controller_presence"
# A FortiGate whose REST API lists its FortiLink-managed FortiSwitches and their MAC tables (read only).
CONF_FGT_HOST: Final = "fortigate_host"
CONF_FGT_TOKEN: Final = "fortigate_token"
CONF_FGT_VERIFY: Final = "fortigate_verify_ssl"
CONF_FGT_VDOMS: Final = "fortigate_vdoms"
CONF_PROXMOX_CLUSTERS: Final = "proxmox_clusters"
CONF_TAPS: Final = "garland_taps"
CONF_ZABBIX: Final = "zabbix"
CONF_UTMSTACK: Final = "utmstack"
CONF_ATLAS_RETENTION: Final = "atlas_retention_days"
CONF_GATEWAY: Final = "gateway"

# Options
CONF_MODE: Final = "mode"
CONF_PING_INTERVAL: Final = "ping_interval"
CONF_DISCOVERY_INTERVAL: Final = "discovery_interval"
CONF_STALE_HOURS: Final = "stale_hours"
CONF_IGNORE_RANDOM_MAC: Final = "ignore_random_mac"
CONF_HUBS: Final = "hubs"
CONF_DEVICES: Final = "devices"
CONF_IGNORED: Final = "ignored"
CONF_AUTO_HUBS: Final = "auto_hubs"
CONF_DISMISSED_HUBS: Final = "dismissed_hubs"
CONF_SNMP_ENABLED: Final = "snmp_enabled"
CONF_SNMP_COMMUNITY: Final = "snmp_community"
CONF_GROUP_BY_TYPE: Final = "group_by_type"
CONF_CHECK_INTERNET: Final = "check_internet"
CONF_PREFER_DNS: Final = "prefer_dns_names"

MODE_AUTO: Final = "auto"
MODE_MANUAL: Final = "manual"
MODES: Final = [MODE_AUTO, MODE_MANUAL]

DEFAULT_MODE: Final = MODE_AUTO
DEFAULT_PING_INTERVAL: Final = 60
DEFAULT_DISCOVERY_INTERVAL: Final = 300
DEFAULT_STALE_HOURS: Final = 24
DEFAULT_IGNORE_RANDOM_MAC: Final = True
DEFAULT_AUTO_HUBS: Final = True
DEFAULT_SNMP_ENABLED: Final = True
DEFAULT_PREFER_DNS: Final = False
SNMP_DEFAULT_COMMUNITY: Final = "public"

# Free text people attach to a hub or device ("Managed by", extra fields)
MAX_FIELDS: Final = 20
MAX_FIELD_LABEL: Final = 40
MAX_FIELD_VALUE: Final = 500
SNMP_PROBE_INTERVAL_S: Final = 3600
SNMP_SILENT_INTERVAL: Final = timedelta(hours=24)

MIN_PING_INTERVAL: Final = 10
MAX_HOSTS: Final = 1024

# Hub types
HUB_ROUTER: Final = "router"
HUB_SWITCH: Final = "switch"
HUB_AP: Final = "access_point"
HUB_MESH: Final = "mesh_node"
HUB_OTHER: Final = "other"
HUB_TYPES: Final = [HUB_ROUTER, HUB_SWITCH, HUB_AP, HUB_MESH, HUB_OTHER]
HUB_ICONS: Final = {
    HUB_ROUTER: "mdi:router-network",
    HUB_SWITCH: "mdi:switch",
    HUB_AP: "mdi:access-point",
    HUB_MESH: "mdi:access-point-network",
    HUB_OTHER: "mdi:lan",
}
ROOT_HUB_ID: Final = "gateway"

# Where a device's hub placement came from
PLACE_MANUAL: Final = "manual"
PLACE_CONTROLLER: Final = "controller"
PLACE_SNMP: Final = "snmp"
PLACE_FORTI: Final = "fortigate"
PLACE_CABLE: Final = "cable"
PLACE_NONE: Final = "none"

# Status values
STATUS_ONLINE: Final = "online"
STATUS_RECENT: Final = "recent"
STATUS_STALE: Final = "stale"
STATUSES: Final = [STATUS_ONLINE, STATUS_RECENT, STATUS_STALE]

# Events
EVENT_NEW_DEVICE: Final = f"{DOMAIN}_new_device"
EVENT_DEVICE_STALE: Final = f"{DOMAIN}_device_stale"
EVENT_DEVICE_RECOVERED: Final = f"{DOMAIN}_device_recovered"
EVENT_INTERNET_DOWN: Final = f"{DOMAIN}_internet_down"
EVENT_INTERNET_UP: Final = f"{DOMAIN}_internet_up"

# Internet check: big public DNS resolvers that answer pings. Down means none answer for
# INTERNET_DOWN_AFTER ping rounds in a row while the router still answers.
INTERNET_KEY: Final = "internet"
INTERNET_TARGETS: Final = ("1.1.1.1", "8.8.8.8")
INTERNET_DOWN_AFTER: Final = 2

# Services
SERVICE_TRACK: Final = "track_device"
SERVICE_IGNORE: Final = "ignore_device"
SERVICE_SCAN: Final = "scan_now"
SERVICE_ASSIGN: Final = "assign_device"
SERVICE_ADD_HUB: Final = "add_hub"
SERVICE_REMOVE_HUB: Final = "remove_hub"
SERVICE_UPDATE_HUB: Final = "update_hub"
SERVICE_UPDATE_DEVICE: Final = "update_device"
SERVICE_EXPORT: Final = "export_config"
SERVICE_IMPORT: Final = "import_config"
SERVICE_IMPORT_LIST: Final = "import_client_list"
SERVICE_CONFIRM_HUB: Final = "confirm_hub"
SERVICE_DISMISS_HUB: Final = "dismiss_hub"
SERVICE_RESET: Final = "reset_placement"
SERVICE_TRACE_PATH: Final = "trace_path"
SERVICE_DIAGNOSE_TOPOLOGY: Final = "diagnose_topology"
SERVICE_QUERY_ATLAS: Final = "query_atlas"
SERVICE_METRIC_HISTORY: Final = "metric_history"

# Frontend
CARD_URL: Final = f"/{DOMAIN}/netorbit-card.js"
CARD_FILENAME: Final = "netorbit-card.js"

STORAGE_VERSION: Final = 1
