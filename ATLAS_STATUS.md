# CyberCon Network Atlas status

| Milestone | State | Commit and validation |
| --- | --- | --- |
| Phase 1A · Evidence foundation | Complete | `5273fff40e4bdacc119cc309b4f696178b83efd2`. 350 Python passed, 7 skipped, 62 frontend passed. The full Python run isolated the existing mDNS test on loopback. |
| Development controls | Complete | Plan, status and continuous-development rules committed and pushed at `a3cdd57`. |
| Phase 2 · Interface inventory and LLDP | Validated checkpoint | Additive interface inventory, timestamped LLDP adjacency and independent FDB, inventory and LLDP freshness. 81 targeted Python passed, 1 skipped, and 62 frontend passed. |
| Phase 2 · Physical topology completion | Complete | SNMP port utilization, aggregate membership, parallel protocol adjacencies, topology roles and searchable interface and bridge-port details. Full regression: 354 Python passed, 7 skipped, and 62 frontend passed. |
| Phase 3 · Fortinet, logical and wireless | Next | Extend the FortiGate and UniFi reads through the existing integration paths. |
| Phases 4–12 | Pending | Follow [ATLAS_PLAN.md](ATLAS_PLAN.md). |

**Resume here.** Start Phase 3 with independent read-only Fortinet configuration and routing snapshots. Preserve the legacy default-VDOM topology and keep configured forwarding evidence separate from observed physical links.

**Phase 2 usage.** Open a hub's port or interface details to search by interface name, description, alias, bridge port or ifIndex. Assign an ISP or other manual role with the existing `Topology role` hub field. An ISP role describes the device's purpose and carries no upstream connectivity claim.

**Known limits.** Last-known evidence resets on restart. Live acceptance requires authorized reads from representative devices and comparison against verified cabling, including switches with missing MIB columns, aggregate members and multiple peers. The SNMP collector supports the original LLDP-MIB tables. Utilization requires consecutive continuous high-capacity counters and a reported interface speed. The mDNS regression used an isolated loopback port. [LLDP-MIB](https://mibs.librenms.org/mib/LLDP-MIB/) · [IF-MIB](https://www.rfc-editor.org/rfc/rfc2863.html) · [Ethernet-Like MIB](https://www.rfc-editor.org/rfc/rfc3635.html) · [IEEE8023-LAG-MIB](https://mibs.librenms.org/mib/IEEE8023-LAG-MIB/)
