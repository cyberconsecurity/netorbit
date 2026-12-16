# CyberCon Network Atlas development plan

Develop sequentially on `feature/network-atlas` through release candidate readiness under [AGENTS.md](AGENTS.md). Record validated milestones and the next action in [ATLAS_STATUS.md](ATLAS_STATUS.md). Use read-only, documented interfaces and synthetic data when live validation lacks authorization. Commit and push each meaningful milestone after targeted tests. Run full regressions at integration boundaries and release validation.

| Phase | Deliverables |
| --- | --- |
| 1A · Evidence foundation | Completed at `5273fff40e4bdacc119cc309b4f696178b83efd2`. Preserve normalized evidence, distinct adjacency and verified cabling, FDB/VLAN and ARP reachability, conflicts, freshness and legacy port views. |
| 2 · Physical topology | Stable device and interface identities. Port inventory with administrative and operational state, speed, duplex, descriptions and available utilization. Read-only LLDP with both interface identifiers. FDB/VLAN reachability, manual cable verification, unknown and contradictory evidence. Cover ISP, firewall, switch, AP and endpoint roles. Model multiple uplinks, aggregates and redundant links outside the overview tree. Search interface and port details. |
| 3 · Fortinet, logical and wireless | Extend existing FortiGate and FortiSwitch reads for physical and logical interfaces, zones, VLANs, subnets, routes, FortiLink, ISL, trunks, aggregates, downstream switches, counters and real WAN/ISP evidence. Support configured VDOMs where documented. Track independent freshness, partial failures and version limits. Extend UniFi for APs, SSIDs, clients, VLANs, signal, link rates and roaming. Keep wireless associations separate. |
| 4 · Proxmox | Optional multi-host and multi-cluster integration using least-privilege API tokens and verified TLS. Observe NICs, bonds, bridges, VLAN-aware configuration, VM and LXC identity, virtual NICs, bridge membership, VLAN tags, host placement, migrations and status. Correlate switch observations and keep configured virtual connectivity separate from physical evidence. |
| 5 · Garland TAP and monitoring | Configure TAP models, network and monitor ports, verified cabling, directionality, aggregation, visibility gaps, and NetMon and Corelight capture interfaces. Support documented read-only discovery where available and manual verification otherwise. Keep inline forwarding and monitor copies separate. Require evidence for device-specific behavior. |
| 6 · Zabbix 8.0 | Optional read-only API integration with bounded, configurable polling and partial failures. Match hosts and interfaces by stable identifiers, addresses and available MACs. Expose availability, problems, severity, timestamps, interface state, utilization, errors, discards, health metrics and host/problem links. Zabbix writes and map publication require separate authorization. |
| 7 · Visualization | Extend the dark Home Assistant card with Overview, Physical, Logical, Virtual, Wireless, TAP/Monitoring, Performance and Security views. Preserve radial, balloon and tree layouts, counters, editing and navigation. Add search by hostname, address, device and interface, port drill-down, evidence/freshness, link metrics and status, VLAN and subnet filters, expandable relationships, Zabbix problems and monitoring visibility. Support non-tree links and keep default detail bounded. |
| 8 · Lifecycle | Bounded, versioned local storage of last-known topology, source freshness and device, port, link, VLAN, wireless and VM placement history. Configurable retention, deterministic reconciliation, efficient refresh and distinct empty, partial and failed collections. Protect private topology and exclude credentials. |
| 9 · Path tracing | Deterministic candidate paths from device, address or interface. Show physical and logical paths, VLANs, bridges, firewalls, routing, wireless, alternate paths, aggregates, unknowns, conflicts, dependency direction and potential impact. Keep monitor paths separate and label unverified traversal and policy reachability. |
| 10 · Diagnostics | Offline and upstream dependencies, link failures, degradation and anomalies, unexpected topology/VLAN changes, VM migrations, roaming, stale collectors, blind spots, Zabbix correlation, affected systems and likely failure domains. Distinguish observations, inferred causes and unknowns. Infrastructure remediation is outside scope. |
| 11 · Machine-readable and MCP access | Extend existing authorized read-only mechanisms for bounded, filtered access to devices, interfaces, relationships, evidence, freshness, changes, dependencies, paths and diagnostics. Redact private fields and exclude credentials. No new unauthenticated endpoint or external AI requirement. |
| 12 · Release candidate | Full Python and frontend regression, synthetic end-to-end coverage across all topology layers, failure/conflict/restart/migration tests, configuration compatibility and rollback checks, security checks, representative performance, and isolated Home Assistant integration and frontend validation. Produce a candidate package, setup instructions, test checklist, rollback procedure and release notes. Record live acceptance needs and security findings. |

The baseline is NetOrbit v2026.11.7 at `cc0028c`. Preserve existing configuration and behavior. Production release publication, deployment and changes to `main` are outside this authorization.

## Corelight monitoring and follow-up

The Zabbix 8.0 sensor package extends Phase 6 with read-only Corelight Software Sensor 1.26.0 monitoring, a bounded local collector, native Agent 2 filesystem cutover, and Atlas metric mappings. Use synthetic data for development. Production deployment and the following sensor remediation remain separately authorized work.

- GeoIP database, DNS tunnel detector warning, scanner redefinition warning, missing whitelist files, Broker connection errors, and threat intelligence feed.
- Suricata rule maintenance, capture blind spots, local network classification, sensitive payload collection, storage monitoring failures, and unexpected capture interface TX.
- OT protocol decoding validation, sustained performance and capture-loss validation, UTMStack and Humio ingestion validation, and post-upgrade validation.

### Corelight collector maintenance

Track CL-035 through CL-039 under the Corelight maintenance checkpoint in [ATLAS_STATUS.md](ATLAS_STATUS.md#corelight-collector-maintenance). Validate archive discovery and timestamp reconciliation, current gzip handling, bounded diagnostics, delayed telemetry, and the history-preserving upgrade and rollback before an approved live acceptance window.

## RC6 and next step

RC6 covers shared identities, readable diagrams, isolated UniFi entries and threat-centered Security. The next action is live acceptance with the [RC6 guide](docs/ATLAS_RC6.md). Behavioral baselines and the Communications layer are outside RC6.
