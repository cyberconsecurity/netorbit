# CyberCon Network Atlas status

| Milestone | State | Commit and validation |
| --- | --- | --- |
| Phase 1A · Evidence foundation | Complete | `5273fff40e4bdacc119cc309b4f696178b83efd2`. 350 Python passed, 7 skipped, 62 frontend passed. The full Python run isolated the existing mDNS test on loopback. |
| Development controls | Complete | Plan, status and continuous-development rules committed and pushed at `a3cdd57`. |
| Phase 2 · Interface inventory and LLDP | Validated checkpoint | Additive interface inventory, timestamped LLDP adjacency and independent FDB, inventory and LLDP freshness. 81 targeted Python passed, 1 skipped, and 62 frontend passed. |
| Phase 2 · Physical topology completion | Complete | SNMP port utilization, aggregate membership, parallel protocol adjacencies, topology roles and searchable interface and bridge-port details. Full regression: 354 Python passed, 7 skipped, and 62 frontend passed. |
| Phase 3 · Fortinet logical topology | Validated checkpoint | Scoped FortiGate interfaces, zones, VLANs, subnet and route evidence, and FortiSwitch port configuration. Independent snapshot validation includes failed and empty scopes. 45 targeted Python and 62 frontend passed. |
| Phase 3 · Wireless and WAN evidence | Complete for synthetic validation | Local UniFi AP/SSID/VLAN association evidence, signal and link rates, and observed AP changes. Active default routes on configured WAN interfaces identify candidate next hops. Full regression: 357 Python passed, 7 skipped, 62 frontend passed. |
| Phase 4 · Proxmox | Next | Add the optional TLS-verified multi-cluster collector. |
| Phases 5–12 | Pending | Follow [ATLAS_PLAN.md](ATLAS_PLAN.md). |

**Resume here.** Add optional Proxmox inventory with scoped read-only API tokens, verified TLS and host, guest and bridge evidence insulated from physical discovery.

**Fortinet usage.** The optional FortiGate virtual domain field accepts up to four named domains for the logical reads. Legacy physical discovery uses the existing default scope. Oversize, truncated or unreadable tables retain the last good scoped snapshot. Live acceptance must confirm the monitor response shape, permissions, WAN interfaces and default-route next hops on target firmware. [FortiOS API administration](https://docs.fortinet.com/document/fortigate/7.2.6/administration-guide/940602/using-apis) · [FortiOS routing and switch monitors](https://ansible-galaxy-fortios-docs.readthedocs.io/en/latest/fortios_monitor_fact.html)

**Phase 3 live acceptance.** Validate Fortinet counter fields and availability on representative firmware. Counters are recorded where the known monitor payloads supply them. Validate scoped routes and WAN next hops against the routing monitor and the ISP handoff. ISP identity requires evidence from the operator or a supported observation. UniFi association details depend on the local Home Assistant integration's available cache fields. An AP change records two observations and leaves the intervening time unverified. [Home Assistant UniFi integration](https://www.home-assistant.io/integrations/unifi/)

**Phase 2 usage.** Open a hub's port or interface details to search by interface name, description, alias, bridge port or ifIndex. Assign an ISP or other manual role with the existing `Topology role` hub field. An ISP role describes the device's purpose and carries no upstream connectivity claim.

**Known limits.** Last-known evidence resets on restart. Live acceptance requires authorized reads from representative devices and comparison against verified cabling, including switches with missing MIB columns, aggregate members and multiple peers. The SNMP collector supports the original LLDP-MIB tables. Utilization requires consecutive continuous high-capacity counters and a reported interface speed. The mDNS regression used an isolated loopback port. [LLDP-MIB](https://mibs.librenms.org/mib/LLDP-MIB/) · [IF-MIB](https://www.rfc-editor.org/rfc/rfc2863.html) · [Ethernet-Like MIB](https://www.rfc-editor.org/rfc/rfc3635.html) · [IEEE8023-LAG-MIB](https://mibs.librenms.org/mib/IEEE8023-LAG-MIB/)
