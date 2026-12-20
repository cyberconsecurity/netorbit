# CyberCon Network Atlas status

| Milestone | State | Commit and validation |
| --- | --- | --- |
| Phase 1A · Evidence foundation | Complete | `5273fff40e4bdacc119cc309b4f696178b83efd2`. 350 Python passed, 7 skipped, 62 frontend passed. The full Python run isolated the existing mDNS test on loopback. |
| Development controls | Complete | Plan, status and continuous-development rules committed and pushed at `a3cdd57`. |
| Phase 2 · Interface inventory and LLDP | Validated checkpoint | Additive interface inventory, timestamped LLDP adjacency and independent FDB, inventory and LLDP freshness. 81 targeted Python passed, 1 skipped, and 62 frontend passed. |
| Phase 2 · Physical topology completion | Complete | SNMP port utilization, aggregate membership, parallel protocol adjacencies, topology roles and searchable interface and bridge-port details. Full regression: 354 Python passed, 7 skipped, and 62 frontend passed. |
| Phase 3 · Fortinet logical topology | Validated checkpoint | Scoped FortiGate interfaces, zones, VLANs, subnet and route evidence, and FortiSwitch port configuration. Independent snapshot validation includes failed and empty scopes. 45 targeted Python and 62 frontend passed. |
| Phase 3 · Wireless and WAN evidence | Complete for synthetic validation | Local UniFi AP/SSID/VLAN association evidence, signal and link rates, and observed AP changes. Active default routes on configured WAN interfaces identify candidate next hops. Full regression: 357 Python passed, 7 skipped, 62 frontend passed. |
| Phase 4 · Proxmox | Complete for synthetic validation | TLS-verified read-only cluster, host, bridge, bond and guest inventory. VM and LXC configuration, VLAN tags, stable placement, migration observations and scoped stale data. Full regression: 365 Python passed, 7 skipped, 62 frontend passed. |
| Phase 5 · Garland TAP and monitoring | Complete for manual evidence | Separate verified inline and capture paths, model references, directionality, aggregation settings and visibility gaps. Reuses authorized SNMP inventory for matching port names. 24 targeted Python passed. |
| Phase 6 · Zabbix 8.0 | Complete for synthetic validation | Bounded polling, independent status and metadata, host and interface matching, problems and deep links, and reported traffic, utilization, errors, discards and health. Full regression: 371 Python passed, 7 skipped, 62 frontend passed. |
| Phase 7 · Visualization | Complete | Eight Atlas views, interface and device search, VLAN and subnet filters, expandable records, port navigation, and non-tree evidence overlays. 63 frontend tests passed. Chromium verified view selection, search, expanded evidence, port navigation and mobile width. |
| Phase 8 · Lifecycle | Complete | Versioned private storage, restart recovery, configurable retention, bounded change history and reconciliation of partial, failed and successful empty reads. Full regression: 373 Python passed, 7 skipped, 63 frontend passed. |
| Phase 9 · Path tracing | Complete | Admin read action returns bounded alternate paths, scoped route candidates, dependency direction and uncertainty. Synthetic tests cover TAP directionality, VLAN filtering, alternate links and active route prefixes. 20 targeted Python passed. |
| Phase 10 · Diagnostics | Complete | Admin read action reports presence, link and utilization conditions, collector status, VLAN and topology changes, migrations, AP changes and monitoring visibility. 10 targeted Python passed. |
| Phase 11 · Machine-readable and MCP access | Complete | Admin read action and MCP tool return paginated datasets with stable opaque references and field allowlists. 19 targeted Python passed, 1 skipped. Tests cover MCP schema, authorization, redaction and reference stability. |
| Phase 12 · Release candidate | Ready | NetOrbit `2026.12.0rc1` at `30c2e955709b3d4b2c5e6f3a3840c74f7c976768`. 382 Python passed, 7 skipped, 63 frontend passed. Isolated Home Assistant, Chromium, WebKit, rollback and upgrade checks passed. |
| RC2 · Graphical topology remediation | Ready for live acceptance | NetOrbit `2026.12.0rc2`. 385 Python passed, 7 skipped, 64 frontend passed. Isolated Home Assistant 2026.2.3 checks passed in Chromium and WebKit, including path tracing, saved placements and both evidence diagrams in all three layouts. RC1 rollback and RC2 reinstall preserved the existing entity and placement. |
| RC3 · Proxmox private CA | Ready for live acceptance | NetOrbit `2026.12.0rc3`. 35 targeted Python tests passed. Full regression passed with 388 Python tests, 7 skips, and 64 frontend tests. Synthetic TLS handshakes verified CA trust and IP SAN matching, and rejected an unrelated CA and a hostname mismatch. |
| RC4 · Shared HTTPS trust and topology | Ready for live acceptance | NetOrbit `2026.12.0rc4`. 391 Python tests passed with 7 skips and 65 frontend tests passed. Isolated Home Assistant 2026.2.3 passed Chromium and WebKit acceptance. RC3 upgrade and rollback preserved the Proxmox CA configuration, tracked entity, and manual placement. |
| RC4.post1 · DEF-026 | Ready for live acceptance | NetOrbit `2026.12.0rc4.post1`. 19 targeted Python tests passed. Full regression passed with 394 Python tests, 7 skips, and 65 frontend tests. A synthetic Zabbix HTTPS endpoint accepted the exact server certificate and rejected a different certificate with the same name and key. |

**Release candidate.** RC4 builds on RC3 at `2fd92370ca38e2f6d588d050454db9a3460db0d8`. The [RC3 installation guide](docs/ATLAS_RC3.md) is the rollback reference. The [RC2 candidate guide](docs/ATLAS_RC.md) records earlier graphical topology validation and live acceptance requirements.

**RC4 shared HTTPS trust.** Proxmox and Zabbix accept a PEM CA bundle or one explicitly trusted self-signed server certificate under `/config/netorbit/certs/`. System trust applies when no custom file is configured. The handshake verifies hostnames or IP addresses, and logs report certificate failures without connection secrets. FortiGate diagnostics identify legacy HTTP and HTTPS without certificate verification. The existing FortiGate connection settings still determine its behavior.

**DEF-026.** Reproduced RC4's certificate-file rejection with a synthetic RSA leaf whose subject and issuer display identically but have different ASN.1 encodings. A synthetic variant also reproduced OpenSSL error 20 and passed partial-chain server purpose and IP verification. RC4.post1 trusts an explicitly configured server certificate by exact match in a dedicated OpenSSL store, with partial-chain verification enabled for the leaf and with no CA anchors in that store. TLS still checks server purpose, validity, and hostname or IP. The live confirmation is to verify fresh Zabbix evidence with the originally reported certificate. The verified package and installation instructions are staged in `/tmp/netorbit-atlas-2026.12.0rc4.post1/` because the sibling release directory is read-only. [OpenSSL certificate verification options](https://docs.openssl.org/master/man1/openssl-verification-options/)

**RC4 findings.** DEF-003 resolves a uniquely identified Garland management device using inventory or local discovery aliases. DEF-006 reconciles FortiGate display names such as `Internal 5` with the reported interface, preserving the original evidence. DEF-010 resolves Proxmox host and interface endpoints using declared names, reported alternate names and unique evidence. Qualified `cluster/host` references disambiguate duplicate short hostnames. DEF-007 and DEF-009 separate overlapping parallel and directional paths where routing space permits. DEF-012 labels unused outputs from the configured port records and displays reported capture link state independently of delivery.

**RC4 live acceptance.** Recheck DEF-003, DEF-006, DEF-007, DEF-009, DEF-010 and DEF-012 against the installed devices. Verify the Zabbix trust file, physical bridge uplinks, TAP aggregation, and NetMon or Corelight delivery. The Virtual graph displays the MAC, address, speed, link and runtime fields supplied by the existing read-only inventory. Fields absent from the source remain unknown. [Proxmox network API fields](https://raw.githubusercontent.com/proxmox/pve-manager/master/PVE/API2/Network.pm)

**RC4 artifact placement.** The managed workspace denies writes to the requested sibling `local/releases` directory. The verified archive, checksum and installation instructions are staged in `/tmp/netorbit-atlas-2026.12.0rc4/`.

**RC3 artifact placement.** The managed workspace denies writes to the sibling `local/releases` directory. The verified archive, checksum and installation guide are staged in `/tmp/netorbit-atlas-2026.12.0rc3/`.

**Fortinet usage.** The optional FortiGate virtual domain field accepts up to four named domains for the logical reads. Legacy physical discovery uses the existing default scope. Oversize, truncated or unreadable tables retain the last good scoped snapshot. Live acceptance must confirm the monitor response shape, permissions, WAN interfaces and default-route next hops on target firmware. [FortiOS API administration](https://docs.fortinet.com/document/fortigate/7.2.6/administration-guide/940602/using-apis) · [FortiOS routing and switch monitors](https://ansible-galaxy-fortios-docs.readthedocs.io/en/latest/fortios_monitor_fact.html)

**Phase 3 live acceptance.** Validate Fortinet counter fields and availability on representative firmware. Counters are recorded where the known monitor payloads supply them. Validate scoped routes and WAN next hops against the routing monitor and the ISP handoff. ISP identity requires evidence from the operator or a supported observation. UniFi association details depend on the local Home Assistant integration's available cache fields. An AP change records two observations and leaves the intervening time unverified. [Home Assistant UniFi integration](https://www.home-assistant.io/integrations/unifi/)

**Proxmox usage and acceptance.** Configure one trusted HTTPS origin per cluster in NetOrbit options. Save a PEM CA file path under `/config/netorbit/certs/` for each cluster that uses a private CA. Give the separate-privilege API token and backing user only the audit privileges needed to read its nodes and guests. The guest configuration poll rotates through up to 48 guests per discovery sweep. Live acceptance requires a trusted certificate, scoped permissions, representative bonds and VLAN-aware bridges, and a controlled migration checked against the Proxmox UI. Physical MAC correlation requires a matching SNMP or FortiSwitch reachability observation. [Proxmox API permissions](https://github.com/proxmox/pve-access-control) · [Proxmox container network fields](https://github.com/proxmox/pve-docs/blob/master/generated/pct.conf.5-opts.adoc)

**Garland acceptance.** Verify the installed model, mode, cable endpoints, copied directions and NetMon/Corelight capture visibility with the operator. Confirm exact port-name mapping on devices that support SNMP. Garland lists REST guides by model, many behind vendor authentication. Model-specific REST discovery remains pending access to the relevant guide and authorization to validate against the installed equipment. [Garland installation and API guides](https://www.garlandtechnology.com/installation-guides-garland-technology)

**Zabbix acceptance.** Verify scoped token access, monitored host identities, interface indexes, problem links and metric units on the deployed Zabbix 8.0 server. Zabbix collection limits surface as partial reads. Item coverage depends on the selected templates and supported item keys. The configured interval throttles polling at Home Assistant's existing update cadence. [Zabbix 8.0 API](https://www.zabbix.com/documentation/8.0/en/manual/api)

**Phase 2 usage.** Open a hub's port or interface details to search by interface name, description, alias, bridge port or ifIndex. Assign an ISP or other manual role with the existing `Topology role` hub field. An ISP role describes the device's purpose and carries no upstream connectivity claim.

**Lifecycle.** The Atlas uses a separate private Home Assistant store with a four MiB cap. Settings control the retention of cached observations and changes. Restored evidence remains stale until a collector refreshes it. Captured operating rates still need two continuous readings after restart.

**Known limits.** Live acceptance requires authorized reads from representative devices and comparison against verified cabling, including switches with missing MIB columns, aggregate members and multiple peers. The SNMP collector supports the original LLDP-MIB tables. Utilization requires consecutive continuous high-capacity counters and a reported interface speed. The mDNS regression used an isolated loopback port. [LLDP-MIB](https://mibs.librenms.org/mib/LLDP-MIB/) · [IF-MIB](https://www.rfc-editor.org/rfc/rfc2863.html) · [Ethernet-Like MIB](https://www.rfc-editor.org/rfc/rfc3635.html) · [IEEE8023-LAG-MIB](https://mibs.librenms.org/mib/IEEE8023-LAG-MIB/)

## Corelight remediation and live acceptance

The [Corelight Zabbix 8.0 package](monitoring/corelight/README.md) covers sensor-side statistics, native Agent 2 checks, and the filesystem cutover procedure. Raspberry Pi 5 and destination acceptance remain pending an approved change window. Confirm active and rotated log access under the Agent 2 identity, systemd and process identifiers, the capture and management interface roles, Pi telemetry, and preserved filesystem history.

| Outstanding item | Live follow-up |
| --- | --- |
| GeoIP database | Confirm an approved database, supported installation source and update cadence. |
| DNS tunnel detector warning | Resolve the reported warning and confirm the detector runs with the expected inputs. |
| Scanner redefinition warning | Resolve the duplicate policy definition and confirm clean startup. |
| Missing whitelist files | Confirm the intended files, ownership and policy loading. |
| Broker connection errors | Verify the approved peer endpoints and sustained session health. |
| Threat intelligence feed | Confirm an approved feed and validate successful refreshes. |
| Suricata rule maintenance | Verify the source, deployed artifact, reload cadence and rule errors. |
| Capture blind spots | Check TAP copies, directions and coverage against verified test traffic. |
| Local network classification | Confirm local prefixes and expected classification. |
| Sensitive payload collection | Review policy scope, access, retention and permitted payload collection. |
| Storage monitoring failures | Migrate the failing SNMP OIDs and duplicate items using native Agent 2 discovery and verify history on the original item IDs. |
| Unexpected capture interface TX | Correlate TX rates with verified host-originated traffic on the capture interface. |
| OT protocol decoding validation | Confirm representative authorized OT traffic is decoded as expected. |
| Sustained performance and capture-loss validation | Run a representative extended workload and correlate TAP delivery, kernel drops, processing lag and TCP gap estimates. |
| UTMStack and Humio ingestion validation | Verify both destinations receive this sensor's events independently of sensor-side reporter errors. |
| Post-upgrade validation | Recheck collection, rotation permissions, ingestion, filesystem history and rate continuity after upgrading. |

**Corelight package validation.** Six synthetic log streams and the template contract passed 16 tests. NetOrbit regression passed with 395 Python tests and 7 skips after isolating mDNS on a loopback port, plus 65 frontend tests. A disposable Zabbix 8.0.0 stack imported and reimported the template, built its six graphs and two dashboard pages, and received active Agent 2 observations. Native discovery and preprocessed filesystem history supplied storage growth with seeded historical data. The smoke test covered exporter receipt push, TX and temperature thresholds, drop and reporter alerts, installation and rollback. Physical capture, Raspberry Pi firmware, the installed systemd unit, long-duration load and receiver integrations still require live acceptance.

### Corelight collector maintenance

The initial package installed successfully. The operator reported that the collector still selected older flat archives while current statistics were published as gzip files and in dated archives. The original collector opened current files only as plain text and lacked dated archive discovery. The original aggregate limit count could not identify a stream or limit. The maintenance update is validated with synthetic statistics and an in-place upgrade of a disposable Zabbix 8.0.0 installation.

| Tracking ID | Maintenance checkpoint | Remaining acceptance |
| --- | --- | --- |
| CL-035 | Implemented bounded discovery for current gzip files, flat rotation and optional dated archives. Select and deduplicate by the actual event timestamps. | Verify selected event times and sources for all six streams under the installed reader identity. |
| CL-036 | Validated current Suricata gzip, including flushed records in unfinished gzip members, concatenation and padding. Preserve source clock and reset-aware rates. | Check current Suricata publication and event cadence during rotation and sustained traffic. |
| CL-037 | Validated bounded diagnostics for compressed and expanded byte limits, poll budgets, directory caps and incomplete input. The old production limit count remains unclassified. | Check the new diagnostic codes on the reported layout and verify normal resource use on the Pi. |
| CL-038 | Verified delayed snapshots, source time, estimated archive publication delay, missing source state and independent collector execution. Delayed data did not update a live item, and Atlas labels retained live values stale. | Confirm normal archive lag and which streams can meet the existing live freshness cutoffs. |
| CL-039 | Verified checksum-gated in-place upgrade and reimport with the existing item ID and history retained. The upgrade guide includes configuration and template rollback. | Apply only in an approved change window and verify retained item history against the live environment. |

See the [collector upgrade procedure](monitoring/corelight/README.md#upgrade-from-the-initial-package). The outstanding [Corelight remediation and live acceptance register](#corelight-remediation-and-live-acceptance) remains open.

**Maintenance validation.** 26 collector and template contract tests passed. NetOrbit regression passed with 395 Python tests, 7 skips and 65 frontend tests. The disposable Zabbix 8.0.0 stack preserved item identity and history through template reimport, stored delayed daily data separately, received a fresh reading from an unfinished Suricata gzip, and raised distinct stale-source and missing-source problems. Local configuration was preserved. The upgrade script restored the prior files during explicit rollback and after an intentionally failed Agent 2 smoke check.


### Corelight RC5 development checkpoint

The RC5 template keeps the existing storage and exporter item identities. A namespaced Agent 2 filesystem alias feeds five-minute samples, ten-minute smoothing, one-hour growth and a history readiness item. The isolated Zabbix 8.0 server executed the hardcoded-root predecessor and upgraded it in place. The new alias returned the overridden filesystem measurements and the calculated checks executed with seeded history. YARA metadata, current-boot telemetry, NTPsec and receiver probes are documented in the [updated monitoring guide](monitoring/corelight/README.md).

The focused package suite passed 35 tests and 3 subtests. The Raspberry Pi service identity, policy and log formats, receiver search fields and privileges, and sustained resource and capture behavior remain pending production acceptance.

## Network Atlas 2026.12.0rc5

| Area | Resolution and acceptance |
| --- | --- |
| Zabbix collection | Host and item ID sweeps, keyset problem and event pages, rotating numeric history, and visible map summaries. Collection limits, API failures and missing trigger associations have explicit causes. Use matched interface identities and explicit security tags. Confirm role permissions, severity tags, and interface aliases on the installed server. |
| Proxmox and physical identity | Configured bridge, bond and VLAN relationships preserve unresolved interfaces. The Virtual graph supports cluster, host, bridge, and guest expansion, with matched Zabbix interface measurements. Recheck DEF-010 with the installed unnumbered NICs and multiple capture destinations. |
| Garland and capture | Physical cables, inline forwarding, configured copies, configured virtual capture paths, packet observations, and receiver ingestion are separate evidence. DEF-007 and DEF-009 are covered by the directional graph and linked relationship selection. DEF-012 retains separate unused, cabled and replication-configured outputs. Validate the installed copies and directions against authorized packet observations. |
| UniFi | Existing Home Assistant discovery supplies bounded device, port, uplink, speed, PoE, area and freshness evidence when available. Verify controller timestamps and aliases on the installed firmware. |
| Corelight | Added storage readiness, YARA metadata and bounded diagnostics, exporter error and socket telemetry, authenticated receiver freshness, reboot-aware resource measurements and optional NTPsec. Retain CL-035–CL-039 history and acceptance records. Verify effective policy, kernel access, receiver parser fields and timestamps, and repeat across scheduled reboot cycles on the Pi. |

The consolidated regression passed 398 Python tests with 7 skips, 35 Corelight package tests with 3 subtests, and 65 frontend tests. The Python run isolated the existing mDNS test on a loopback port. Isolated Zabbix 8.0.0 imported and reimported the final template, accepted active Agent 2 samples and dependent observations, and ran the original hardcoded-root formula and the RC5 calculation. An independent check matched 100 calculated growth values to the stored history windows. Initial growth stayed unready without the required history. Reimport and rollback retained the original item IDs, measurements and host settings. The isolated HTTPS receiver fixtures exercised fresh and delayed indexed results and authenticated PSK sender delivery to actual Zabbix trapper items. The package install, upgrade, restore and reinstall procedures passed under an isolated Agent 2 identity.

Chromium and WebKit passed the isolated Home Assistant 2026.2.3 browser acceptance for the Virtual, Physical, TAP, Performance and Security interactions, including search, pagination, synchronized relationships and saved placements. Home Assistant upgraded from RC4.post1 to RC5, rolled back, and reinstalled RC5 while retaining the entity identity, manual placement and configured private HTTPS trust. The [RC5 installation guide](docs/ATLAS_RC5.md) describes the packages staged under `/tmp/netorbit-atlas-2026.12.0rc5/`. Production verification remains open for the installed receivers, Pi, switch and TAP data, and deployment approval.

## Network Atlas 2026.12.0rc6

State: candidate for live acceptance. Not accepted for production. Everything below was tested with synthetic data in isolated environments.

| Area | Result in RC6 | Still to confirm live |
| --- | --- | --- |
| DEF-003, DEF-006 | Identities are reconciled once and shared by every view. Ambiguous matches stay unresolved and say why. | Garland management device, FortiGate port names, IoT switch identity. |
| DEF-007, DEF-009, DEF-012 | TAP shows inline pairs, each copied direction, capture cables, multiple destinations, and unused or uncabled outputs. | Copies, directions and outputs against the verified TAP records. |
| DEF-010 | Virtual lanes run from physical NIC to bridge to guest NIC, with explicit membership. | Physical bridge uplinks on the installed hosts. |
| DEF-026 | CA and exact-certificate trust is unchanged, and also covers UTMStack. | The installed certificates. |
| UniFi | Health and cache are kept per config entry. | The healthy entry beside the offline one. |
| Zabbix | Failures name the method. Unmatched hosts can be mapped in the card. | Role changes by a Zabbix administrator. |
| Security | Detections are separate from control health. The UTMStack provider follows the published API contract. | A real UTMStack 12 server. No live response has been read. |
| CL-035 to CL-039 | No collector or template change. No defect was demonstrated. | The earlier acceptance items remain open. |

Validation:

- Python: 412 passed, 7 skipped. Six skips are screenshot helpers that only run on request, and one needs Home Assistant 2026.10 or later.
- Card: 71 passed. Dense synthetic checks of all eight views and the existing Overview interactions passed in Chromium and WebKit.
- Home Assistant 2026.2.3, isolated: setup, all collectors over private HTTPS trust, and the Atlas views passed in Chromium and WebKit with no NetOrbit errors in the log.
- RC5 to RC6 upgrade, rollback to RC5 and reinstall kept entity registry IDs, options, manual placement, dashboard and trust file.
- Disposable Zabbix 8.0.0: a full role read every method. A restricted role failed only the methods it lacked.

The [RC6 guide](docs/ATLAS_RC6.md) has installation, rollback and the live acceptance steps. The Communications layer is reserved for later work.

## Network Atlas 2026.12.0rc7

Development starts from RC6 `37fa77294f4a3dac84b896c4ba1a5b63f1b59328`. The identity and path checkpoint passed 45 targeted tests covering short and qualified firewall names, competing LLDP claims, multi-homed interfaces, subnets, wireless direction, and the existing verified inline TAP cases. Controller port numbers retain their own namespace. Equivalent hops retain their source observations.

| Existing record | RC7 change | Production acceptance |
|---|---|---|
| DEF-003, DEF-006, DEF-010 | Shared identities use corroborated addresses and source-qualified interfaces. Multi-homed and conflicting observations are retained. Logical and Virtual show scoped configuration and guest NIC membership. | Verify installed firewall aliases, AP ports, Garland and IoT switch identities, and bridge uplinks. |
| DEF-007, DEF-009, DEF-012 | Graphs fit and pan on smaller viewports. Candidate traces rank equivalent paths by evidence. TAP preserves inline direction, configured copies, uncabled outputs, delivery and ingestion as distinct observations. | Verify inline cables, copied directions and coverage at each capture interface. |
| DEF-026 | Existing CA and configured-leaf verification are used across collectors. Browser and Home Assistant checks use isolated HTTPS fixtures. | Verify the configured certificates against the installed endpoints. |
| CL-035–CL-039 | Archive schedules are opt-in and independent of freshness. Restart checkpoints distinguish previous boot data. Reporter withholds conflicting totals, and archive budgets remain bounded. Zabbix 8.0.0 executed the existing calculations and retained IDs and history through template rollback and reimport. | Confirm the Pi's cadence, permissions and resource use across reboot cycles, and confirm receiver ingest timestamp fields. |

RC7 validation passed with 420 Python tests and 7 skips, 72 card tests, and 38 Corelight tests with 3 template subtests. Dense synthetic graphs passed desktop and mobile checks in Chromium and WebKit. Isolated Home Assistant 2026.12.2 preserved 10 entity registry IDs, the options, a manual placement, a saved dashboard and private HTTPS trust through RC6 → RC7 → RC6 → RC7. UTMStack analysis covers the most recent 24 hours and at most 200 alerts per poll. Missing FortiGate policy permissions and uncertain forwarding segments are visible in Atlas. Candidate paths have no packet-level firewall evaluation. See the [RC7 guide](docs/ATLAS_RC7.md) for installation and acceptance.

## Network Atlas 2026.12.0rc8

RC8 starts from `274126a04875f21f9277ea14a16ce8be13967921`. The [release notes](CHANGELOG.md#2026120rc8) summarize the acceptance fixes. Production acceptance remains open for the reported duplicate identities and alternate traces, confirmed cabling and TAP directions, installed Proxmox and UniFi inventory, UTMStack 11.4.8 API key access, receiver ingestion, and Corelight overhead and cadence across scheduled reboots.

UTMStack version 11.4.8 uses its tagged upstream Elasticsearch search contract. Version 12 continues to use the documented Log Analyzer API. Select the installed version in NetOrbit options. The 11.4.8 key inherits the owner's v11 authorities. The v12 search requires `loganalyzer.read`. The Atlas fetches up to 200 top-level alerts per 24-hour read. [UTMStack 11.4.8 search source](https://github.com/utmstack/UTMStack/blob/v11.4.8/backend/src/main/java/com/park/utmstack/web/rest/elasticsearch/ElasticsearchResource.java) · [UTMStack 11.4.8 authentication rules](https://github.com/utmstack/UTMStack/blob/v11.4.8/backend/src/main/java/com/park/utmstack/config/SecurityConfiguration.java) · [UTMStack 12 Alerts API](https://docs.utmstack.com/api-documentation/api-documentation/alerts-api)

Synthetic release validation passed with 425 Python tests and 7 skips, 73 frontend tests, and 39 Corelight tests. Chromium and WebKit passed the dense Logical graph and the Overview interaction suite. Home Assistant 2026.12.2 passed both browser engines and preserved 10 entity registry IDs, collector settings, dashboard, placement, and certificate trust through RC7 → RC8 → RC7 → RC8. Zabbix 8.0.0 preserved 223 item IDs, host overrides and seeded calculated storage history. Its active Agent 2 fixture recorded delayed measurements independently of scheduled publication, then raised and cleared a missed-publication warning. The collector installer passed RC7 upgrade, rollback and RC8 reinstall. The six-stream synthetic timing fixture took 34–35 ms on the test host.

Package contents match the source commit and passed redacted secret scanning. Checksummed packages, installation and rollback instructions, and sanitized validation evidence are available at `~/Projects/CyberCon-Network-Atlas/local/releases/2026.12.0rc8/`. The integration ZIP and Corelight archive match the validated source at `6dec301cf0dee869e5b35e7a2ff9197d2dc61fe0`.

## Network Atlas 2026.12.0rc9

The package source is `54d57466a980a4d5fb81d57baad98f036ab56f91`, based on accepted RC8 `113e7ff74cd873321097b44a22ed28e6d3b8166c`. RC9 reconciles infrastructure identities, traces direction-preserving forwarding candidates and FortiGate interface policy matches, and displays observed communications and bounded UTMStack collection coverage. TAP and Corelight show mapped ingress, processing and receiver evidence separately.

Validation passed with 431 Python tests and 7 skips, 75 frontend tests, and 39 Corelight tests with 3 subtests. Chromium and WebKit passed all eight views on isolated Home Assistant 2026.12.2 and the dense synthetic browser suite. RC8 → RC9 → RC8 → RC9 preserved 10 entity registry IDs, the options, saved dashboard, manual placement, private trust and 48 recorder samples and 19 Atlas change records. Redacted secret scans found no leaks, and the integration ZIP and TAR match the source tree. The included Corelight archive is byte-identical to the accepted RC8 archive.

Packages, hashes, installation and rollback instructions, and sanitized results are staged privately at `/tmp/netorbit-rc9-lab/release/`. The managed workspace denies writes to the permanent `../local/releases/` directory. Production acceptance remains open for the installed device identities and VDOMs, traffic paths and firewall decisions, UTMStack pagination and event semantics, TAP and receiver coverage, and Corelight cadence and resource usage.

## Network Atlas 2026.12.0rc10

The package source is `4c0b58aebc7e6dd379a0d5ea206035e6e6662d62`, based on published RC9 `eeacecfbeb26884c6e89e47908fcd3b9936f0fbb`. RC10 shares canonical endpoint references across topology and candidate paths. It preserves verified inline TAPs in bidirectional forwarding candidates, groups dense infrastructure views, shows Wireless mesh and AP associations, and uses the same receiving-interface state in the TAP graph and table. Security distinguishes host-local execution, authentication results, reported traffic disposition and local asset context.

Release regression passed with 439 Python tests and 7 skips, 75 card tests, and 39 Corelight tests with 3 subtests. All eight views passed Chromium and WebKit acceptance in isolated Home Assistant 2026.12.2 and in the populated preview. The dense fixture included approximately 150 endpoints. RC9 → RC10 → RC9 → RC10 retained 10 entity registry IDs, options, dashboard, manual placement, private trust, 48 recorder samples and 19 Atlas history records. Log checks found no NetOrbit startup or runtime errors. The integration archives match the source commit and redacted secret scans found no leaks. The Corelight archive matches RC8 and RC9 byte for byte.

The verified packages, checksum manifest, install and rollback instructions, finding dispositions and synthetic acceptance evidence are staged in `/tmp/netorbit-rc10.PQE1iw/release/`. The managed workspace denies writes to the permanent private release directory. Production remains on RC9. Live acceptance is open for installed device and interface identities, scoped VDOMs, forwarding and firewall decisions, security event semantics and coverage, and TAP, capture and receiver telemetry.

## Network Atlas 2026.12.0rc11

Development is based on `f49faf582238f9d05e82de34107bdcb7a6c241c3`, the child of published RC10 `f0bac8ff8be5ef81564c143c2870ccf3ff084a47`. The permanent RC10 ZIP and TAR were compared byte for byte with the integration at `4c0b58aebc7e6dd379a0d5ea206035e6e6662d62`. A second RC10-labeled build in an isolated recovery checkout came from `ce194be176751f0ce040a2be49866ff66bde00ad`, a direct child of the published RC10 commit. Both archives from that build match its Git tree. RC11 reuses its ten-file reconciliation delta, including the FortiSwitch port and link performance tests.

RC11 publishes interface identities scoped by switch serial, directional FortiSwitch counters and rates, separate logical and physical readings, and reported FortiLink and VDOM context. Configured speed and administrative state are shown separately from the live link state. Decreasing counters and continuity changes invalidate the affected intervals. Disconnected interfaces retain historical samples. Zabbix retains its existing items and history. Atlas displays storage readings by item and does not add capacity across mount points. Control-health problems and administrative replacement dispositions use existing monitoring evidence.

The validated application commit is `a26803636d2afca408571264c1b454a3d484ccaf`. ZIP and TAR contain the same 37 application files as that tree. The packaged version is `2026.12.0rc11`. The Corelight archive matches RC10 byte for byte. Redacted scans found no leaks in the development delta or integration package.

The targeted Python suite passed 39 tests. Full release regression passed 443 Python tests with 7 skips, 77 frontend tests and 39 Corelight tests. Chromium and WebKit passed all eight views in the dense preview and on isolated Home Assistant 2026.12.2. The packaged RC10 → RC11 → RC10 → RC11 cycle retained 10 entity registry IDs, entry and options, dashboard, manual placement, private trust, 48 recorder samples and 19 Atlas history records. The Home Assistant log check found no NetOrbit problems.

Verified packages, checksums, installation instructions and sanitized evidence are staged under `/tmp/netorbit-2026.12.0rc11.DaED3R/release/`. The managed workspace cannot write to `local/releases/`, `local/recovery/` or the canonical `netorbit` checkout. The host handoff script beside the staged release performs verified placement and checks the canonical checkout before retiring it to private recovery. The original checkouts and their uncommitted work are preserved. Private recovery includes the legacy working-tree patch, an updated patch with the checkpoint, the `ce194be` delta and bundle, and the alternate RC10 package evidence. Live acceptance remains open for installed FortiSwitch counter semantics and fields, VDOM ownership, port mappings, and the existing RC10 topology and monitoring checks.

## Network Atlas 2026.12.0rc12

RC12 starts from published RC11 `01fb3ddc096766edd527e4b8479e1ddd3434f9ae`. The published application source is `f0050afaf7bf1ac1f6dfb3b3a0f9965af1d7ec99`. RC12 reconciles controller observations with verified TAP paths, groups learned endpoints, separates address ownership from event attribution, and matches Zabbix objects across sites. Basecamp shows build versions and collector health. Performance separates cumulative counters, rates and chart history. See the [changelog](CHANGELOG.md#2026120rc12) for the release changes.

Validation passed with 446 Python tests and 7 skips, 78 card tests, and 39 Corelight tests with 3 subtests. The dense preview and packaged Home Assistant 2026.12.2 passed in Chromium and WebKit. The RC11 → RC12 → RC11 → RC12 cycle retained 10 registry IDs, options, dashboard, placement, trust, 48 recorder samples and 19 Atlas change records. Zabbix 8.0.0 retained the fixture item ID, metadata and both history samples. Secret scans found no leaks, and both integration archives match all 37 source files.

Verified packages and sanitized evidence are staged in `/tmp/netorbit-2026.12.0rc12.H0zr7w/release/` for host placement under `local/releases/2026.12.0rc12/`. The canonical checkout supplied the source files. The managed sandbox makes its Git metadata read-only, so the development commits were prepared in a temporary bare Git store against that checkout. The host handoff verifies the permanent copy and synchronizes the checkout when its files match the published tree.

Production acceptance remains open for installed identities, port aliases, TAP paths, Wireless and Virtual uplinks, FortiSwitch counter continuity, Zabbix site and object associations, UTMStack event semantics and NAT evidence, and Corelight coverage. Existing read-only sources determine the available internal counters and session attribution.

## Network Atlas 2026.12.0rc13

The application source and published development commit is `a24b8fd3f832e16eb533a8043a0089eb23d9f224`. It corrects RC12 from baseline `a09a471f65d291c3151974cba60b6d46ad2cb48f`. Physical packs infrastructure by tier and keeps learned endpoints collapsed with port evidence. Logical includes scoped Fortinet configuration and FortiLink dependencies. Performance opens on findings and Security opens on incidents with observed communications, reporting sensors and candidate forwarding paths. See the [changelog](CHANGELOG.md#2026120rc13).

Regression passed with 451 Python tests and 7 skips, 78 card tests, and 39 Corelight tests with 3 subtests. The dense 151-endpoint fixture passed the Chromium and WebKit geometry and relationship checks at 1920×1080 and 1366×768. It showed 25 collapsed Physical nodes at 13.5 CSS px, zero node or label overlaps, zero duplicate anchors, and zero forwarding shortcuts around two verified inline TAP pairs. Both sizes supported scrolling at that scale. Overview interaction and placement checks passed. The example-address linter reported the same 43 findings as the RC12 baseline. Redacted Gitleaks scans reported zero leaks in history, the development delta and the unpacked application.

Isolated Home Assistant 2026.12.2 passed in both browsers and preserved 10 registry IDs, options, dashboard, manual placement, certificate trust, 51 recorder samples and 19 Atlas change records through RC12 → RC13 → RC12 → RC13. The Home Assistant logs showed zero NetOrbit problems. The reported slow entity state update did not reproduce. Zabbix 8.0.0 preserved 231 Corelight item IDs and metadata and two seeded unsigned history samples. The ZIP and TAR match all 37 application files from the source commit and the tested application.

The verified packages, checksums, installation and rollback instructions, and measurements are staged under `/tmp/netorbit-rc13.rPHZvo/release/`. Private screenshots are in `/tmp/netorbit-rc13.rPHZvo/measurements/` and `/tmp/netorbit-rc13.rPHZvo/isolated-ha-screenshots/`. The managed workspace makes the canonical Git metadata and permanent release destination read-only. The source was published from a temporary bare Git store against the canonical working tree. The adjacent `host-handoff.sh` verifies placement under `local/releases/2026.12.0rc13/` and synchronizes the canonical checkout if its files match the published branch. The RC13 containers, disposable volumes and obsolete lab builds were removed. Reusable caches and prior recovery material were retained.

Production acceptance remains open for installed device and interface identities, scoped routing and VPN evidence, FortiSwitch counter semantics, controller coverage, Zabbix associations, UTMStack event fields and NAT attribution, and capture, processing and receiver evidence. Active VPN session and peer telemetry are unavailable from the configured reads.
