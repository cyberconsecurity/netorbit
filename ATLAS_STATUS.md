# CyberCon Network Atlas status

## Current state

*Updated 2026-12-24. Historical sections below are unchanged records. Standing instructions: `AGENTS.md`, `CLAUDE.md`, then the private `local/ATLAS_INSTRUCTIONS.md`.*

- **Production:** NetOrbit `2026.12.0rc34` on Home Assistant 2026.12.3, cut over on December 29 at about 18:30 UTC (stamp `20261229T182253Z`). Release `e1126e0`, content `e6709de`. **Operationally accepted by the owner on December 29** (Security view checked, both versions rc34). The cutover kept all 167 entities, the config entry and all dashboards; three discovery cycles passed with no NetOrbit errors, and all 14 FortiGate reads succeeded in each. Verified full backup `eef74c1e`.
- **Previous:** RC33 ran from December 29 at about 16:55 UTC to the RC34 cutover and was operationally accepted by the owner on December 29 (Security view checked).
- **Maps:** all eight maps (Overview, Physical, Logical, Virtual, Wireless, TAP/Monitoring, Performance, Security) are accepted.
- **Last accepted release:** `2026.12.0rc34`, release `e1126e0`, restore point verified full backup `eef74c1e` (kept on HAOS). Before it `2026.12.0rc33`, release `1aa1dad`, restore point `dfe36c85` (kept on HAOS), then `2026.12.0rc32`, release `1232116`, restore point `592ccc59` (archived off HAOS), then `2026.12.0rc31`, release `bb29bd7`, restore point `04e6bc5a` (archived off HAOS), then `2026.12.0rc30`, release `1eddf73`, restore point `00e3c3ff` (archived off HAOS), then `2026.12.0rc29`, release `4619d0b`, restore point `2fcb4305` (archived off HAOS), then `2026.12.0rc28`, release `78defb4`, restore point `0a404741` (archived off HAOS), then `2026.12.0rc26`, release `9258598`, restore point `4ae04106` (archived off HAOS), `2026.12.0rc25`, release `7e71278`, restore point `65fd7e79`, and `2026.12.0rc23`, release `08b5068`, restore point `93559088`.
- **RC21 content:** the owner's sleeping-devices (`5812b0b`), physical-hosts (`6549e66`) and Overview fixes (`a954c4c`) patches.
- **Rollback:**
  - Nine older rollback backups (`b90ee4b8`, `0246deca`, `881d288d`, `e61a4cd5`, `eede9cc5`, `6eb9a45a`, `c348db93`, `c01d15ed`, `98f9af7c`) were moved off the HAOS host on December 27 after their checksums matched. Before any rollback command below that names one of them, copy it back to `/backup/<slug>.tar` and run `ha backups reload`; the private archive manifest in `local/` lists each checksum.
  - RC34 to RC33: full HA backup `5b18c04b`, plus the RC33 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc34-20261229T182253Z/`. Run `HAOS-CUTOVER.sh rollback 20261229T182253Z 5b18c04b <entry>`. RC34's own verified full backup is `eef74c1e`. RC34 is the accepted release (restore point `eef74c1e`); RC33 before it (restore point `dfe36c85`). Receipts are in `local/validation/rc34-cutover-20261229T182253Z/`.
  - RC33 to RC32: full HA backup `a9d7660f`, plus the RC32 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc33-20261229T165013Z/`. Run `HAOS-CUTOVER.sh rollback 20261229T165013Z a9d7660f <entry>`. RC33's own verified full backup is `dfe36c85`. RC33 was accepted (restore point `dfe36c85`); RC32 before it (restore point `592ccc59`). On December 29 `a9d7660f` and `592ccc59` were moved off HAOS after their checksums matched; copy the one you need back to `/backup/` and run `ha backups reload` before using this command. Receipts are in `local/validation/rc33-cutover-20261229T165013Z/`.
  - RC32 to RC31: full HA backup `f577f61c`, plus the RC31 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc32-20261229T144003Z/`. Run `HAOS-CUTOVER.sh rollback 20261229T144003Z f577f61c <entry>`. On December 29 `f577f61c` and RC31's restore point `04e6bc5a` were moved off HAOS; copy the one you need back to `/backup/` and run `ha backups reload` before using this command. RC32's own verified full backup is `592ccc59`. RC31 is the accepted release; its restore point is `04e6bc5a`. Receipts are in `local/validation/rc32-cutover-20261229T144003Z/`.
  - RC31 to RC30: full HA backup `99c6e97e`, plus the RC30 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc31-20261228T205444Z/`. Run `HAOS-CUTOVER.sh rollback 20261228T205444Z 99c6e97e <entry>`. RC31's own verified full backup is `04e6bc5a`. On December 29 `99c6e97e` and `00e3c3ff` were moved off HAOS after their checksums matched; copy the one you need back to `/backup/` and run `ha backups reload` before using this command. Receipts are in `local/validation/rc31-cutover-20261228T205444Z/`.
  - RC30 to RC29: full HA backup `b964a0cb`, plus the RC29 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc30-20261228T190641Z/`. Run `HAOS-CUTOVER.sh rollback 20261228T190641Z b964a0cb <entry>`. RC30's own verified full backup is `00e3c3ff`. RC29's restore point `2fcb4305` was moved off HAOS on December 28; copy it back to `/backup/` and run `ha backups reload` before restoring it. Receipts are in `local/validation/rc30-cutover-20261228T190641Z/`. On December 28 `b964a0cb` was moved off HAOS after its checksum matched; copy it back to `/backup/` and run `ha backups reload` before using this command.
  - RC29 to RC28: full HA backup `7defa401`, plus the RC28 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc29-20261228T165358Z/`. Run `HAOS-CUTOVER.sh rollback 20261228T165358Z 7defa401 <entry>`. RC29's own verified full backup is `2fcb4305`. RC28 is the accepted release; its restore point is `0a404741`. Receipts are in `local/validation/rc29-cutover-20261228T165358Z/`. The rolled-back first attempt's backup `97e53b54` (also RC28) was moved off HAOS on December 28. On December 28 `7defa401` was moved off HAOS after its checksum matched; copy it back to `/backup/` and run `ha backups reload` before using this command.
  - RC28 to RC27: full HA backup `c51563ec`, plus the RC27 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc28-20261228T135844Z/`. Run `HAOS-CUTOVER.sh rollback 20261228T135844Z c51563ec <entry>`. RC28's own verified full backup is `0a404741`. RC27 was not accepted, so a full return to the accepted RC26 restores `4ae04106`. Receipts are in `local/validation/rc28-cutover-20261228T135844Z/`. On December 28 `c51563ec` was moved off HAOS after its checksum matched; copy it back to `/backup/` and run `ha backups reload` before using this command.
  - RC27 to RC26: full HA backup `3fb77c57`, plus the RC26 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc27-20261227T213543Z/`. Run `HAOS-CUTOVER.sh rollback 20261227T213543Z 3fb77c57 <entry>`. RC27's own verified full backup is `6a841c06`. Receipts are in `local/validation/rc27-cutover-20261227T213543Z/`. On December 28 `3fb77c57` and RC27's verified backup `6a841c06` were moved off HAOS after their checksums matched; copy `3fb77c57` back to `/backup/` and run `ha backups reload` before using this command.
  - RC26 to RC25: full HA backup `6bec552c`, plus the RC25 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc26-20261227T152940Z/`. Run `HAOS-CUTOVER.sh rollback 20261227T152940Z 6bec552c <entry>`. RC26's own verified full backup is `4ae04106`. Receipts are in `local/validation/rc26-cutover-20261227T152940Z/`. On December 28 RC26's verified backup `4ae04106` was moved off HAOS after its checksum matched; copy it back to `/backup/` and run `ha backups reload` before restoring it.
  - RC25 to RC24: full HA backup `bd835ae6`, plus the RC24 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc25-20261227T134849Z/`. Run `HAOS-CUTOVER.sh rollback 20261227T134849Z bd835ae6 <entry>`. RC25's own verified full backup is `65fd7e79`. Receipts are in `local/validation/rc25-cutover-20261227T134849Z/`.
  - RC24 to RC23: full HA backup `eb5b28fe`, plus the RC23 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc24-20261227T025107Z/`. Run `HAOS-CUTOVER.sh rollback 20261227T025107Z eb5b28fe <entry>`. RC24's own verified full backup is `0e150811`. Receipts are in `local/validation/rc24-cutover-20261227T025107Z/`.
  - RC23 to RC22: full HA backup `7fec05ca`, plus the RC22 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc23-20261225T223439Z/`. Run `HAOS-CUTOVER.sh rollback 20261225T223439Z 7fec05ca <entry>`. RC23 is the accepted release. Its own verified full backup `93559088` is its restore point. Receipts are in `local/validation/rc23-cutover-20261225T223439Z/`.
  - RC22 to RC21: full HA backup `c01d15ed`, plus the RC21 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc22-20261225T033557Z/`. Run `HAOS-CUTOVER.sh rollback 20261225T033557Z c01d15ed <entry>`. RC22 was the previously accepted release. Its own verified full backup `98f9af7c` is the restore point for RC22. Receipts are in `local/validation/rc22-cutover-20261225T033557Z/`.
  - RC21 to RC20: full HA backup `6eb9a45a`, plus the RC20 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc21-20261224T222258Z/`. Run `HAOS-CUTOVER.sh rollback 20261224T222258Z 6eb9a45a <entry>`. RC21's own verified full backup `c348db93` is the restore point for RC21 and the branch-site placement. Receipts are in `local/validation/rc21-cutover-20261224T222258Z/`.
  - RC20 was the previously accepted release. Its own full backup `e61a4cd5` is the restore point for RC20. Full backup `eede9cc5` was taken just before the RC21 attempt, on RC20. Its receipts, the RC20 application archive and the pre-deploy Atlas checkpoint are in `/backup/network-atlas/rc21-20261224T182742Z/`.
  - RC20 to RC19: full HA backup `881d288d`, plus the RC19 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc20-20261224T145455Z/`. Run `HAOS-CUTOVER.sh rollback 20261224T145455Z 881d288d <entry>`. Receipts are in `local/validation/rc20-cutover-20261224T145455Z/`.
  - The completed branch-site imports and device cleanup can also be undone from `e61a4cd5`, which was taken before both. The device cleanup also has a private undo action.
  - RC19 to RC18: full HA backup `0246deca`, plus the RC18 application archive and pre-deploy Atlas checkpoint in `/backup/network-atlas/rc19-20261224T005642Z/`. Run `HAOS-CUTOVER.sh rollback 20261224T005642Z 0246deca <entry>`. Receipts are in `local/validation/rc19-cutover-20261224T005642Z/`.
  - RC18 and RC19 rollback material is kept, as above.
  - Earlier rollback material is kept unchanged: RC18's backup `b90ee4b8`, RC17's backup `a9d580de`, and the RC16 archives.
- **Phase 112:** closed with the known limits below.
- **Open items:**
  - The HQ firewall performance operations item.
  - The private camera and remote-access plan, awaiting owner approval.
- **Closed operations items:**
  - The UTMStack API key was rotated on December 30; Atlas and the receiver probe use the new key, and the old key is rejected.
  - The RC34 owner view check passed, and RC34 is accepted. All eight maps are accepted.
  - The Corelight sensor's 4-hourly reboot job was removed on December 29 with the owner's approval. The sensor skipped its next reboot slot, its clock stays in sync, and D2 kept every sample.
  - The systemd timer alert on December 29 came from an existing user timer restarted by the owner on the development host. No new persistence was created.
  - The RC26 owner view check passed, and RC26 is accepted. The Physical map is finished; Logical is next.
  - The old Shield-1 entry: the owner hid it by MAC on December 27, and only its one entity went. The private draft that would set its MAC on the Shield-1 hub is marked do not run, because it can't be undone through services. Closed.
  - The RC25 owner view check passed, and RC25 is accepted. RC24 was superseded by RC25 without a separate view check.
  - The UniFi access point restarts on December 27 came from the owner's own network changes. Closed.
  - The RC23 owner view check passed, and RC23 is accepted.
  - The RC22 owner view check passed, and RC22 is accepted.
  - The RC20 owner view check passed, and RC20 is accepted.
  - The branch-site record imports (both drafts) are complete and were checked on December 24.
  - The device cleanup from the private Overview offline audit is complete and was checked on December 24.
  - The branch-site placement (AP-H2H, H2H-Control, H2H-Printer, H2H_Laptop) is in the settings, identical to the draft, and is in the RC21 backup.
  - The Office LAN switch cable: owner confirmed Shield-2 internal4 and ran the cable import, which confirms the switch's Port 1. Physical draws it.
  - The stale Fortinet MAC formerly drawn as "Fortinet access point 9F:48": owner-confirmed on December 25 to be Shield-1 from when it was connected directly to HQ before moving to H2H, not a FortiAP. A private draft hides it by MAC.
  - Four devices are allowed to sleep (owner import, December 24) and show gray when off.
  - The CC-102 temporary-directory alert. The test Python environment has moved out of `/tmp`.
  - The stale UTMStack backend problems.
  - The DMZ host review: the unused review key is removed, and the owner confirmed the management-port deny order.
- **Owner actions:**
  - The branch office camera gives no reply to Home Assistant and no source reports its MAC, so it can't be added as a device yet.
  - Review the camera and VPN plan.
- **Next step:** HAOS has 4.6 GB free after the RC32 verified and RC33 pre-cutover backups were archived. A Codex handback record is at the end of this file; the handoff stays open until the owner says Codex is back.
- **Known limits:**
  - TAP output D1 is uncabled.
  - The branch sensor's cable to the SPAN destination was confirmed by the owner on December 24 and is now imported. It stays out of forwarding paths. LEV-001 stays closed.
  - The SPAN exclusion proof is synthetic.
  - The UniFi controller behind the "Default" entry is down for maintenance.
  - The H2H management selector stays down. The owner accepted this as a residual limit; see LEV-004.
- **Backlog (not blocking):**
  - RC22 places Overview hubs from evidence, but the branch ISP router still appears below Shield-1, because the card only moves a provider attached to the main gateway. The branch office camera is a cable endpoint only, and appears in Physical only.
  - Switch-Flex-Mini-Office-LAN has no uplink evidence and stays under Shield-2. The owner confirmed it is cabled to Shield-2 internal4, and the switch end is Port 1 by elimination, which UniFi also reports as the uplink. A private draft records that cable; running it confirms Port 1.
  - Two cameras behind AP-Hottub alternate in Overview between AP-Hottub and Switch-Flex - HT, because the controller alternates their client port between AP-Hottub Port 3 and the switch port AP-Hottub hangs from. A switch port that is another hub's uplink should not pull a device above that hub.
  - A hub keeps a configured address after the hub has gone. A live device that later gets that address by DHCP is dropped from the map and loses its entity. Seen on December 24 with the "Fortinet access point 9F:48" hub. The rule should only apply while the hub itself is seen at that address.
  - A discovered device is pinged at its last address, but a reply only counts against its MAC when its last ARP address is that same address. RC27 drops such a reply when the FortiGate's ARP names another MAC at that address; addresses the FortiGate doesn't see are not covered.
  - A hub's MAC can't be cleared through services once it is learned, and a hub follows its MAC to any address that MAC appears at.
  - Logical map: every cross-box line loops around the single column of boxes. Shield-2 has no zones, so "Zone membership" is correctly empty. SSIDs are not read. Switched-off networks without an address, and VLANs without an address, are not listed.
  - The post-cutover entity check treats any entity removed by discovery as a failure. It should tell a node removed by discovery apart from a registry loss.
  - One failed gateway read removed and re-added 15 unchanged links. Consider holding recently verified identity through a single failed read.
  - At about 97 entries an hour, the 512-entry journal holds roughly five hours of history. Consider collapsing identical remove/add pairs.
  - LLDP and UniFi can name a switch's own port by its MAC address. RC20's card folds such ports, but the backend's cable reconciliation still counts a verified cable that names the port, such as `Port 1`, as conflicting with those reports. Consider the same rule in the backend.
  - The Atlas store saves a node's state before the monitoring promotion, so it shows the branch gateway as not seen while its entity is online. Save the promoted state too.
  - Overview doesn't place the branch access point, camera or sensor host under the branch site, although Physical does. This is recorded only.
  - Operations: the HQ firewall still holds an old DHCP reservation for the branch printer at the address the office IoT switch now uses. If that printer returns to HQ, the two could conflict over the address. This is recorded only; no change is planned.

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

## RC14 backend acceptance

Development starts at `df0f20f6d89900314620fd847b05a794f7ead8cc`. The backend gate passed with **498 Python tests, 7 skips and 3 Corelight template subtests**. The existing mDNS responder used an isolated loopback port. Validation used synthetic data. The Corelight source will need a new package checksum at the packaging stage.

| Work package | Correction and regression evidence |
| --- | --- |
| Device classification | Product, registry manufacturer, model and bridge evidence determine the endpoint role. Console detection precedes controller promotion. A previously promoted console retains its registry identity and reports a gaming endpoint role. Tests cover Nintendo model and vendor signals and the infrastructure name collision. |
| Manual topology and identity | Garland records now round-trip through configuration backup. Named ports, aliases, MACs and qualified indices resolve when corroborated. Competing claims remain distinct. Verified cables take precedence in path calculation and a known ISP handoff can anchor the WAN path. Tests cover restore, refresh, an addressless ISP, port ambiguity and directed inline forwarding. FDB and ARP remain reachability evidence. |
| Connectivity and sites | Current mesh and wired uplinks contribute to candidate paths and dependencies. Reachable devices with unresolved attachment have their own state. The existing hub and device fields persist `Site` and `Site verified at`. A remote gateway uses `Topology role` set to `remote gateway`. On the local gateway, `VPN peer`, optional `VPN interface` and `VPN verified at` record a configured site-to-site relationship. Verification timestamps use ISO 8601 with a timezone. A declared tunnel leaves operational state unknown and adds no forwarding hop. |
| Fortinet and performance | Scoped interface records retain secondary IPv4, IPv6 and SNMP indices. A scoped, allowlisted Phase 1 read supplies route-based IPsec configuration. Existing zone, VLAN, route and FortiLink evidence retain their collection scope. FortiSwitch CMDB inventory survives missing monitor access. Performance returns inventory with measurement availability and distinguishes logical counters from physical ports. Zabbix can reconcile serials, leaves conflicting name and index evidence unresolved, and preserves exact unsigned RX/TX history. Tests cover scoped reads, denied monitor reads, 38 managed ports, 494 Zabbix metrics and exact counter history. |
| Corelight and monitoring | An archive must supply a valid observation to establish publication. Empty active gzip, flushed rows in unfinished members, read-time truncation, rotation, reboot and exhausted read budgets have distinct evidence. Capture replication, cable verification, link, ingress, historical directional delivery, application processing, sensor health and receiver ingestion are independent. Missing loss values remain absent and optional export errors retain their event time. Tests cover these states, including aging across reboot. |

The Fortinet poll adds one field-filtered GET per configured VDOM under the existing four-slot, 15-second limit. Corelight checks file metadata after each bounded read. Its byte limits, execution deadline and freshness thresholds remain in effect. A cross-poll gzip cache would need bounded state keyed by boot epoch, file identity and a verified stream boundary, plus replay on truncation or replacement. The collector runs in separate Agent 2 processes, and ordinary gzip members lack random-access resume points. Persistent caching was deferred until Pi measurements or a supported telemetry source establish the benefit. The Zabbix template, item IDs, configuration and rollback scripts are retained.

### Outstanding live checks

| Target | Minimal read-only check and decision |
| --- | --- |
| Home Assistant and controller | Call `netorbit.query_atlas` for the affected devices and relationships. Compare model/manufacturer, canonical IDs, interface names and indices, mesh parent and verified cable direction against the existing controller inventory and operator records. Resolve the installed console, handoff, TAP and multi-site bindings. |
| FortiGate and Zabbix | Repeat the existing field-filtered GETs for each authorized VDOM. Compare interface name, VDOM, VRF, address families, FortiLink member, switch ID and port, and separate RX/TX totals. The authenticated FortiGate operator can run `get vpn ipsec tunnel summary` in the relevant VDOM to compare configured tunnel names and peers with active selectors. Keep operational VPN state unknown in Atlas until a supported read supplies it. Compare existing Zabbix `host.get`, `item.get` and `history.get` responses for serial, site, interface label, index, item ID, timestamp and unsigned values. [Fortinet IPsec configuration](https://docs.fortinet.com/document/fortigate/7.6.1/administration-guide/790613/phase-1-configuration) · [Fortinet CLI commands](https://docs.fortinet.com/document/fortigate/7.6.0/cli-troubleshooting-cheat-sheet/420966/cli-troubleshooting-cheat-sheet) |
| Corelight Pi and receivers | Run `stat -c '%i %s %Y %Z' -- "$ACTIVE_LOG" "$LATEST_ARCHIVE"` for the selected statistics and Reporter streams across an hourly rollover and an already scheduled reboot. Query `corelight.stats` and `corelight.operations` with `zabbix_agent2 -t` under the existing Agent 2 identity. Compare source event time, archive age, inspection status, execution time and process health. If the installed API is already available, use `corelight-client --device "$SENSOR" --user monitor --ssl-ca-cert "$CA" --help` to identify advertised read-only telemetry and compare any reported loss fields and timestamps. The product API and upstream Zeek flushing controls do not establish a supported flush operation for the installed sensor. Compare `ip -s link show dev "$CAPTURE_IF"` twice with existing directional verification and receiver item timestamps to distinguish NIC ingress, application processing and indexed receipt. [Corelight Software Sensor](https://corelight.com/hubfs/resources/product-data-sheets/corelight-software-sensor-ds.pdf) · [Corelight Sensor API client](https://github.com/corelight/corelight-client) · [Zeek logging controls](https://docs.zeek.org/en/current/scripts/base/init-bare.zeek.html#id-Log::flush_interval) |

The managed workspace protects the canonical Git metadata. The development commit is created against the canonical working tree using a temporary bare Git store.

### Phase 103.14 · RC14 backend acceptance and targeted remediation

This checkpoint starts at `14b5914dfc9e3d0f52ad92eecc77f8cc0508f867`. The isolated backend suite passed **502 tests, 7 skips and 3 subtests**. All eight files covered by the two saved validation manifests passed SHA-256 verification. The separate Garland inventory had no checksum manifest.

| Area | Acceptance and remediation |
| --- | --- |
| Topology and site identity | Synthetic Home Assistant acceptance exercised canonical aliases, Nintendo and AmpliFi classification, verified ISP handoffs, mesh parents, reachable unresolved attachments, scoped port aliases, site separation, and Garland inline forwarding and monitor replication. Product evidence excludes smart-home switches from infrastructure classification while preserving existing registry identities. Installed identity, attachment, cable and replication bindings still require confirmation. |
| Fortinet | Read-only hardware-switch membership now correlates with the scoped interface inventory. Candidate paths retain VDOM and VRF constraints. Isolated tests covered hardware membership, FortiLink hierarchy, routing and configured VPN evidence. Installed switch membership, live routes, FortiLink hierarchy and operational VPN state remain unverified. |
| Zabbix and FortiSwitch | The saved inventory contains all requested monitoring objects and the complete FortiSwitch interface metric set. Replay distinguished RX and TX rates, cumulative discards and errors, and administrative and operational state. The historical RX discard rate is a direct observation. Atlas derives no packet-loss percentage from it. Synthetic counters above the JavaScript safe integer range retained their exact values. Installed Home Assistant associations and Zabbix history reads remain unverified. The compatible item inventory fits just under the existing 2,048-row detail limit. Overflow reads prioritize sensor, interface and reachability metrics and expose partial collection while the bounded inventory sweep proceeds. |
| Corelight | One saved monitoring object has application items for archive publication and inspection. Neither saved sensor record established receiver receipt. The backend keeps sensor identity, source event time, inspection, archive publication and receiver ingestion independent. Missing measurements stay unknown. The other sensor's installed capabilities, current sensor measurements and receiver ingestion remain unverified. |

This phase used the saved evidence and the existing isolated acceptance tests. Configuration schemas, entity IDs, recorder history and rollback procedures were retained. The managed workspace protects the canonical Git metadata, so publication uses a temporary bare Git store against the canonical working tree.

### Phase 104 · RC14 dashboard integration and isolated acceptance

The integration starts at `3230c516efc37a2c22d1f425bed2df74ae36b28a`. Both Phase 103 manifests passed SHA-256 verification. Acceptance used the isolated Home Assistant fixture and the expanded synthetic preview.

| Dashboard | Accepted behavior |
| --- | --- |
| Overview and Physical | Classified devices retain their Home Assistant identities. Search and details show canonical identities, verified sites and gateway roles. Physical retains the ISP handoff, Garland inline pairs, FortiSwitch hierarchy, controller uplinks, canonical port anchors and the distinction between verified cabling, learned reachability and unresolved attachment. |
| Logical and Virtual | Hardware-switch membership, scoped interfaces and routes, FortiLink, VLANs and configured VPN peers are visible. Operational VPN state follows the supplied evidence. The Proxmox host, physical NIC, bridge and VM/LXC flow retains canonical NIC anchors. |
| Wireless and TAP | Wired and mesh paths use canonical port labels and keep verified sites separate. Garland replication, cable and link state, directional delivery, NIC ingress, processing, archive publication, inspection and receiver ingestion use independent evidence. Corelight capabilities are shown per sensor. The configured reads supply no FortiGate SPAN observations. |
| Performance and Security | Both managed FortiSwitches appear with directional rates, exact cumulative counters, active discard rates, administrative and operational state, and partial coverage. Detections retain endpoint attribution, candidate paths and explicit NAT uncertainty. Unattributed gateway addresses do not join unrelated detections. |

All eight dashboards passed in Chromium and WebKit at 1920×1080 and 1366×768 in isolated Home Assistant 2026.12.2 and the preview. The dense Physical graph showed 26 collapsed nodes at 13.5 CSS px, with zero overlapping boxes or labels, duplicate anchors or bypasses around the verified inline pairs. Fit, actual size, scrolling, navigation, keyboard controls and Basecamp interactions passed. Full regression passed with **502 Python tests, 7 skips, 3 subtests and 78 frontend tests**. Home Assistant logs contained zero NetOrbit problems, and the redacted change scan found zero credential leaks.

Installed identities and cabling, site and uplink bindings, FortiGate SPAN and operational VPN behavior, installed FortiSwitch and Zabbix sample reconciliation, sensor capabilities and receiver ingestion, and event-specific NAT attribution still require live acceptance. Synthetic measurements, screenshots and logs are retained at `/tmp/netorbit-phase104.0WkG5g/evidence/`. Publication uses a temporary bare Git store because the canonical metadata is read-only.

### Phase 105 · RC14 packaging and upgrade acceptance

NetOrbit `2026.12.0rc14` is packaged from development source `cc5631efe790a31b7cd1e0d663ebb5498f47a9c6` on accepted baseline `088520883f5e7d5f858c2c55b5ae0787484b1f3d`. The ZIP and uncompressed USTAR each match all 37 tracked application files. Archive structure, versions, permissions and checksums passed, and redacted scans found zero leaks. The focused compatibility suite passed 55 tests and 3 subtests. Phase 103 and 104 evidence covers the accepted functionality and dashboards.

Isolated Home Assistant 2026.12.2 passed RC13 → RC14 ZIP → RC13 TAR → RC14 TAR. Every transition preserved 10 entity registry IDs, the entry and options, the saved dashboard, one manual placement, the manual TAP records, private certificate trust and 46 prior Atlas changes. The three transitions preserved all 88, 106 and 124 preceding recorder rows respectively. Logs contained zero NetOrbit problems.

The bundle updates the Corelight collector. The Zabbix template matches the retained monitoring package byte for byte. The saved item inventory matched 225 distinct Corelight IDs by key and value type. RC13's isolated evidence covers item and history retention. Confirm installed collector fingerprints and history during live acceptance. Keep administrator-confirmed SPAN in the protected operator record with its own provenance. The configured FortiGate API evidence contains no SPAN observations, and its collection scope is unchanged.

The managed workspace protects the permanent release destination and canonical Git metadata. Verified artifacts and sanitized results are staged under `/tmp/netorbit-phase105.i6TR9B/release/`. The adjacent `host-handoff.sh` verifies placement under `local/releases/2026.12.0rc14/` and synchronizes the checkout when its files match the published branch. The isolated validation containers, runtime configurations and disposable builds were retired. Private evidence, recovery files and accepted releases were retained. Production acceptance remains open for LIVE-001 through LIVE-010 in the bundled installation guide.

## Network Atlas 2026.12.0rc15

The archive source is `0d4bec3e808c587bbc8619a2c676c554f19dae5d` on accepted RC14 checkpoint `f9371d77be994650045a7e5bea51d55b95b93dab`. The release reuses the saved UniFi and Zabbix inventories and the RC14 acceptance evidence. Production details remain in the protected records.

| Area | Resolution and remaining acceptance |
| --- | --- |
| Endpoint classification | Consumer product and registry evidence now projects legacy promoted endpoints as devices while retaining their entities and configuration actions. Supply an explicit endpoint role when the installed product signal is unavailable. |
| ISP, Garland and aliases | A verified addressless ISP cable can traverse the directional inline pair to the designated WAN interface. Use exact node keys for ambiguous labels and source-qualified index references where needed. Compatible controller and LLDP observations support the verified chain. Genuine conflicts and missing socket names remain visible. |
| FortiSwitch hierarchy and monitoring | Normalize status flags and reconcile fixed-slot port names on the same managed switch. The fixture retains 28 and 10 physical ports and all 494 directional monitoring items. Accept a single valid address on an IP-only monitoring interface. Use explicit `Zabbix host ID` bindings if installed identity remains ambiguous. |
| Site, VPN and SPAN | Verified site anchors can inform downstream membership when current observations support a unique site. The Logical graph shows the configured intersite VPN and any timestamped operator observation. The Monitoring view displays administrator-confirmed SPAN separately from API evidence. Record missing site anchors, session observations and SPAN values in the existing device fields. |
| Wired, wireless and unresolved attachments | Wired, mesh, client and learned evidence keep their respective roles. Mesh radio positions stay outside physical port inventory. Monitoring can report reachability for an established identity with unresolved attachment. Confirm the installed controller's available fields and any missing bindings. |

Targeted validation passed 116 tests. Full regression passed 511 Python tests, 7 skips and 3 subtests, plus 80 frontend tests. Isolated Home Assistant 2026.12.3 passed all eight dashboards in Chromium and WebKit at 1920×1080 and 1366×768. RC14 → RC15 → RC14 → RC15 preserved 13 registry IDs, options, the saved dashboard, manual relationships, private trust, all preceding recorder rows and Atlas changes at each transition. Logs reported zero NetOrbit problems.

The ZIP and uncompressed TAR match all 37 tested source files. Checksums, [installation and binding guidance](docs/ATLAS_RC15.md), and sanitized acceptance evidence are staged under `/tmp/netorbit-rc15.CjuKKQ/release/`. The permanent sibling release directory and canonical Git metadata are read-only in the managed workspace. The adjacent host handoff script verifies permanent placement and synchronizes the matching checkout. FortiGate collection scope, Corelight and the Zabbix template carry forward from RC14. Production bindings and live acceptance are pending.

## Network Atlas 2026.12.0rc15.post1

Archive source `8edf397d2e69299bd95527e3298809321e783d61` follows accepted RC15 checkpoint `4442daa0ef4ac1ac05007f729afbfaa954f7a0d8`. RC15 production acceptance recorded 13 passes and one failure, including all eight dashboard passes and verified receiver receipt. This maintenance release addresses the remaining address attribution defect. Cached learned addresses and ping presence previously outranked a verified configured address. NetOrbit now records administrative and MAC-correlated address observations with their timestamps, keeps current conflicts unresolved, and accepts corroborated later leases. Use the existing MAC-keyed device's `Verified address` field to pair its configured IPv4 address with the original observation time. A bare configured address remains a fallback.

Focused tests passed 65 cases. Full regression passed 516 Python tests, with 7 skips and 3 passing subtests, plus all 80 frontend tests. The isolated Home Assistant 2026.12.3 cycle reproduced RC15's stale address, corrected it on upgrade, restored RC15 behavior on rollback, and corrected it on reinstall. Each transition retained all 11 entity registry IDs, options, manual placements and relationships, the saved dashboard, certificate trust, 144 baseline recorder rows, and 70 baseline Atlas changes. Monitoring history remained available and the logs contained zero NetOrbit problems.

The verified ZIP and uncompressed USTAR, checksums, installation and rollback instructions, and sanitized validation results are in the permanent private release directory. Production validation confirmed the WLAN address correction and restored RC15 after restart-time journal churn displaced earlier topology records. The backup and rollback checkpoints were retained.

## Network Atlas 2026.12.0rc15.post2

Archive source `4871c48c9a860151f453a09fdaab4ac4125169c6` follows published post1 checkpoint `9b559889dd34422a2028cdf85c1e246ad44d1906`. The post1 production rollout verified the WLAN correction and rolled back after monitoring page turnover displaced earlier Atlas changes. The same journal behavior was present in RC15. Post2 keeps event and problem observations available to Monitoring and Security while excluding them from topology changes. The stored evidence limit favors other observations when those pages would use the remaining slots. The existing age, entry and byte limits apply.

Focused tests passed 53 cases. Full regression passed 518 Python tests, with 7 skips and 3 passing subtests, plus all 80 frontend tests. Isolated Home Assistant 2026.12.3 passed RC15 → post2 → RC15 → post2. The cycle preserved 11 entity IDs, saved configuration, manual placements and relationships, the dashboard, certificate trust, collector access, recorder rows and prior Atlas records. Post2 resolved the verified WLAN address on both installs. The churn run displayed 384 events and 202 problems, preserved all 55 preceding Atlas changes and recorded a later device change.

The production rollout verified WLAN reconciliation and stopped Zabbix event turnover from generating topology entries. Restart-time turnover of other observations still displaced earlier topology records, so production returned to RC15. The verified backup and pre-deployment checkpoint retain the earlier Atlas journal for offline review or an isolated restore.

The verified ZIP, uncompressed USTAR, checksums and sanitized validation records are in the permanent private release directory.

## Network Atlas 2026.12.0rc15.post3

Archive source `0c579df3c3e47ca3fc82890f6dd494fba70ebb80` includes Claude's review checkpoint `d9e7efcfd825b4404cfcd6d652a506181fe51410` on published post2 `faa05903802bd25725eeb14650f081564f61aa2a`. The post2 production rollout corrected the WLAN address and eliminated Zabbix event churn from the journal. It rolled back after restart-time evidence turnover displaced earlier topology entries.

Post3 journals source-qualified confirmed observations independently of the display snapshot. Case-only device label differences and presence transitions stay outside the topology journal. Unreported, stale and partial evidence cannot confirm a removal. If an owner's baseline exceeds the storage budget, it is re-established as its sources report, including relationships that reference that owner. The journal still accepts genuine identity changes and complete-source removals. Storage keeps at most 512 changes, a 1 MiB baseline and a 4 MiB payload. Older versions ignore the optional baseline, so the next upgrade can seed it again.

The existing 512-entry replay now covers 107 case and presence differences, a cold discovery render, collector outages, partial pages and oversized baselines. A comparison against post2 reproduced evidence turnover. Claude's checkpoint displaced 107 entries in the identity replay. Post3 retained all 512 and recorded genuine changes. Focused tests passed 75 cases. Full regression passed 524 Python tests, with 7 skips and 3 passing subtests, plus all 80 frontend tests.

Isolated HA 2026.12.3 passed the RC15 → post3 → RC15 → post3 cycle. The candidate retained 11 entity IDs, options, manual placements, the dashboard, certificate trust, monitoring and recorder evidence, and the corrected WLAN address. The live journal retained earlier records and recorded a real rename while ignoring a case-only update.

Production accepted post3 on HA 2026.12.3 after three complete scheduled discovery cycles. The baseline persisted 1,194 facts with zero pending owners. Atlas retained 41 of 41 pre-deployment topology records and 503 of 512 pre-deployment journal records. Nine observed placement, wireless and learned reachability changes displaced the nine oldest entries at the cap. Age expiry, journal changes from monitoring event turnover and unexplained history loss were all zero.

WLAN reconciliation, the existing monitoring binding and all 163 NetOrbit entities plus the summary sensor passed continuity checks. Settings, the saved dashboard, sampled recorder history, and the affected topology, path tracing and Security views passed. The full forwarding path for the corrected endpoint remains unconfirmed, and a previously unavailable controller remains offline.

The verified ZIP, uncompressed TAR, checksums and sanitized development validation are in the permanent private release directory. The verified full backup, preceding backups, previous integration rollback archive and exact pre-deployment Atlas journal remain in the private recovery records.

## Phase 111 · Capture Monitoring and Telemetry Assurance

RC15-012 through RC15-014 build on production acceptance checkpoint `3552552`. TAP/Monitoring groups each Garland output into expandable evidence for replication, cables, receiving interfaces, configured Proxmox paths, directional delivery, NIC ingress, application processing and receiver receipt. Corelight shows measurement time, archive cadence, inspection completeness and collector availability separately. A missing measurement stays unknown. A measured zero applies only to its sampled interval.

Capture paths recognize the distinct Linux Agent 2 and SNMP operational-state values. Zeek processing and Suricata kernel capture are identified separately. The branch SPAN view reports unverified forwarding attachments, receiving cables and delivery. A verified SPAN destination with a resolved interface is excluded from forwarding traces.

Focused validation passed 128 Python tests, 3 subtests, 81 frontend tests and the 420-pixel Chromium Atlas preview. The saved production evidence verifies configuration and some capture links. Directional delivery, complete branch forwarding and current receiver receipt still require their own observations. The previous manual receiver acceptance remains historical.

## Network Atlas 2026.12.0rc16

Application source `2da069dcbba7dbfbab9b69cb4f466f7af6b90363` follows `34f83f6`. Forwarding candidates exclude verified SPAN destinations in routed and physical traces. Corelight receiver receipt appears once per sensor and receiver, and current measurement and publication indicators require supported, confirmed samples.

Full regression passed 527 Python tests, 3 subtests and 83 frontend tests, with 7 Python skips. The isolated HA 2026.12.3 upgrade, rollback and reinstall retained 16 entity IDs, 49 journal records, 76 confirmed facts, the verified WLAN address, monitoring bindings, options, placements, dashboard and certificate trust. Recorder continuity and all eight dashboards passed, including monitoring expansion and collapse at 420 px. The HA log check found zero NetOrbit problems.

The verified ZIP, uncompressed USTAR, checksums and release records are in the permanent private release directory. Production accepted published checkpoint `a86801b` on Home Assistant 2026.12.3. All 164 entity IDs, settings, monitoring bindings, WLAN reconciliation, the saved dashboard and sampled recorder history were preserved.

Three scheduled discovery cycles confirmed 1,202 persisted baseline facts with zero pending owners. Atlas retained 511 of 512 cutover journal entries and all 64 topology records. One link reassignment accounted for one capacity eviction, with zero unexplained loss. All eight views passed in browser replay of live production state with the verified served card, including expandable Monitoring panels at 420 px. The unsupported loss figure remained unavailable while archive cadence independently reported on schedule.

The verified full backup, post3 rollback archive, exact cutover journal and acceptance receipt remain in private recovery. The live SPAN destination is still unresolved, and physical and routed checks returned no candidate. Directional TAP delivery, current receiver receipt and complete H2H forwarding remain unverified.

## Phase 112 · Live evidence reconciliation

Read-only verification against RC16 checkpoint `0f7efcc` on December 22 local time. The installed release remained RC16. The review used existing acceptance and inventory records, current persisted Atlas telemetry and a scoped firewall CLI read.

| Check | Evidence and remaining action |
| --- | --- |
| LEV-001 · Branch SPAN | Administrator evidence confirms bidirectional mirroring between the named ports. Atlas still lacks a corroborated destination interface identity. The branch firewall rejected the existing SSH key, and the saved physical and routed checks ended at an unresolved endpoint. Obtain the canonical interface ID and receiving cable from an authorized branch read, then check forwarding exclusion in both layers with the resolved port. |
| LEV-002 · Garland directional delivery | Existing evidence confirms ten configured copy records, three verified monitor cables and four configured Proxmox capture path segments. Receiving link and aggregate ingress were observed during RC16 acceptance. Per-direction delivery remains unavailable. Correlate a direction-isolated output with its verified receiving interface using existing passive telemetry, where available. |
| LEV-003 · Corelight and UTMStack | The collector reported a fresh execution. The latest persisted Zeek processing and Suricata kernel ingress samples remained pre-reboot. Zeek was awaiting its first publication and Suricata inspection was incomplete. Historical manual UTMStack receipt remains valid for its observation window. A current sensor-and-stream receipt was unavailable. Match a supported post-boot processing window to an independently indexed receiver timestamp for the same sensor and stream. |
| LEV-004 · Branch forwarding | The HQ firewall selected a route to the branch through the VPN and reported 2/2 selectors up. Earlier branch evidence reported 2 of 3 selectors up. The monitored branch controller's Ethernet and WLAN identity remains corroborated and its monitoring binding still matches. The branch return route, physical uplink and current selector state remain unresolved. Verify the branch route and the specific uplink with existing authorized evidence. |
| LEV-005 · Blind spots | The first snapshot contained four unsupported Corelight items. The follow-up snapshot also reported YARA file rate as unsupported. RC16 acceptance recorded one unavailable UniFi port scope. Current receiving-interface measurements could not be matched to the accepted Proxmox capture ports. Keep unsupported or uncorrelated measurements unknown and retain the independent cadence, inspection and collector states. Reuse existing per-port evidence to close these gaps as it becomes available. |

No new RC16 application defect was reproduced. No application, configuration, packaging or monitoring changes were made.

## ATLAS-DEF-017 · Atlas snapshot retention

Status is **Operationally Accepted** in RC17. Production persisted all eight capture measurements within the 4 MiB limit with accurate omission reporting and zero unexplained journal or confirmed topology loss.

The LEV-005 follow-up confirmed eight enabled and supported capture items on one monitored Proxmox host. All eight passed the installed collector filters and matched two verified NICs and their bridges. Atlas associated them with the correct virtual interfaces and published them through the gateway entity. The persistence budget skipped the oversized gateway record as a whole.

Atlas now retains node identities, collection status, essential topology and capture evidence, including the associated source measurements, before lower-priority telemetry. Selection is deterministic and the serialized snapshot stays within 4 MiB. Monitoring reports omitted records separately from live collector availability. The existing entities and live evidence ownership are preserved, and the confirmed-facts baseline and bounded journal remain independent of snapshot selection.

The synthetic eight-item case reproduced the gateway omission on RC16 and passed with the fix. Focused validation passed 33 Python tests. Consolidated regression passed 488 Python tests with 7 skips, 41 Corelight checks and 84 frontend tests. Chromium smoke-tested all eight views with synthetic data and verified the expandable retention panel at 420 px. The 512-entry journal survived restart and monitoring turnover, and a real topology change caused only the expected evictions. The change is ready for review. Production remains on accepted RC16.

### Independent review corrections

The Atlas store now writes compact JSON with the RC16 journal budget and remains within 4 MiB including the Home Assistant envelope. Each priority gives devices turns, including virtual devices whose evidence is stored by the shared gateway. Essential topology and capture are retained ahead of learned MAC and IP reachability, which is retained ahead of bulk telemetry. Evidence is normalized before sorting. Current omissions and prior checkpoint omissions that limited restart carry-forward are reported separately.

| VLANs per entry in a 512-entry test journal | RC16 retained | `630b8e6` retained | Corrected after restart | Corrected snapshot bytes |
| --- | ---: | ---: | ---: | ---: |
| 32 | 512 | 512 | 512 | 4,193,809 |
| 64 | 446 | 349 | 446 | 4,193,603 |
| 100 | 358 | 252 | 358 | 4,193,525 |

Across nine local runs with 1,500 or 4,000 bulk gateway rows, median synchronous snapshot packing fell from 39.8 to 8.1 ms and from 81.0 to 10.3 ms, respectively. Reconciliation measured 62.4 to 59.8 ms and 143.8 to 142.8 ms. Home Assistant now encodes and writes the prepared snapshot in its storage executor. Synthetic pressure probes verified exact omission counts with ASCII, accented and astral text. They retained all 200 learned reachability records, compared with six at `630b8e6`.

Focused validation passed 42 Python tests and two frontend checks. Consolidated regression passed 497 Python tests with 7 skips, 41 Corelight tests with 3 passing subtests, and 84 frontend tests.

### REV-017.6a · Restart omission reporting

The first recorded reconcile now uses the loaded checkpoint's omission counts, including an empty count from a complete checkpoint. The two-restart regression and review probe confirm that prior omissions clear after a complete checkpoint and stay cleared across repeated saves. Focused validation passed 23 history tests and the retention-panel check.

The accepted stress observation remains about 0.3 seconds of synchronous reconciliation for 4,096 metrics and 2,048 nodes. The local probe measured 0.32 seconds at `1554920` and 0.31 seconds with this correction. Snapshot packing took 0.04 seconds and executor encoding took 0.02 seconds in both runs.

## Network Atlas 2026.12.0rc17

Release source `cb17dbd4ef2aec0ad4b2d586b2afa353ac2f0dba` adds RC17 metadata to the independently accepted `239ed902866043ca82da88ffdd27b1be0131e783` checkpoint. Consolidated regression passed 497 Python tests with 7 skips, 41 Corelight tests with 3 passing subtests, and 84 frontend tests.

Isolated Home Assistant 2026.12.3 passed RC16 → RC17 → RC16 → RC17. All 16 entity IDs, 70 journal entries, 95 confirmed facts, settings, saved dashboard, manual placements, certificate, WLAN identity and monitoring bindings were preserved. The three transitions retained 164, 192 and 220 preceding recorder rows respectively. The eight capture items and their source-linked evidence persisted on RC17. The installed candidate retained 512 journal entries in a 4,193,872-byte stress snapshot, including the Home Assistant envelope. Owner fairness, genuine topology changes, omission reporting across two restarts and the RC16 VLAN journal retention limits passed.

Chromium verified all eight views, the served RC17 card and keyboard expansion of snapshot retention at 420 px using an installed-build pressure report. The HA log check reported zero NetOrbit problems. ZIP and uncompressed USTAR verification matched all 38 tested application files. The HAOS handoff passed synthetic cutover, rollback and failed-start recovery checks. RC16 remains the production baseline. The private release target is `local/releases/2026.12.0rc17` and the guarded host handoff verifies placement and checkout synchronization.

| Artifact | SHA-256 |
| --- | --- |
| `netorbit.zip` | `3ad1574040a60d5753718113c4f1ef830ee49977e6efda8a80212c9a9595b7cb` |
| `netorbit-2026.12.0rc17.tar` | `322240979dad3580b1fc040f4f77ed89f7b3093f9220e46a3ce800a9c35eb919` |
| `SHA256SUMS.txt` | `5f03f92b9b2d2a8c27f2e0183f015eb90b1288daf4c52bbb12165504b49101ea` |

### Phase 113.4 · RC17 production acceptance

Production accepted `2026.12.0rc17` on Home Assistant 2026.12.3 from published checkpoint `56421bf` on December 23. All 164 entity IDs, settings, the saved dashboard, manual evidence, WLAN reconciliation, monitoring bindings and sampled recorder history passed continuity checks. All eight views passed replay using the verified served card and live state. Monitoring expansion and the retention panel passed at 420 px.

Three scheduled discovery cycles persisted all eight correctly identified Proxmox capture measurements and their capture-stage links. The final checkpoint contains 1,238 confirmed facts with zero pending owners and all 150 pre-cutover confirmed topology facts. The complete store finished at 4,193,107 bytes and peaked at 4,193,267 bytes during the final acceptance window. The final report identifies 3,362 omitted lower-priority evidence rows and zero prior omissions. Scheduled scans took 26.6–30.5 seconds. Core logs showed zero new NetOrbit errors or blocking updates.

The final cutover retained 502 of 512 journal entries with ten justified capacity evictions. Across the complete deployment window, 485 of the original 512 entries remained after 27 justified evictions. There was zero unexplained displacement or confirmed topology loss. Completed controller snapshots corroborated the transient wireless associations that produced matching add/remove records.

Full HA backup `a9d580de`, the verified RC16 rollback archives, exact cutover journals and private acceptance receipts remain protected. Three earlier automatic rollbacks restored RC16 and passed continuity checks. The acceptance runner was corrected to wait for an RC17 checkpoint, use the installed browser runtime, and corroborate transient wireless events. The final RC17 cutover was accepted without rollback. One existing UniFi port scope and one existing wireless scope remained unavailable. The live H2H SPAN destination, directional delivery, current receiver receipt and complete H2H forwarding remain unverified.

### Phase 113.5 · Operationally Accepted

Verified the running RC17 application files on HA 2026.12.3 against the release manifest, the permanent RC17 package checksums and the sealed records for the accepted cutover and all three guarded rollbacks. Retained backup `a9d580de`, the verified RC16 rollback material, the exact cutover journal, the complete private RC17 recovery directory and prior accepted recovery releases. The active rollback tree, its verification extract and the shared deployment bundle remain available for the guarded rollback procedure.

Targeted cleanup reclaimed 16,176 KiB on HAOS and 141,496 KiB on the release host. Removed redundant failed-attempt application copies and rollback extracts, duplicate release staging and evidence, and verified disposable checkouts. Unique validation records, runtime-owned bytecode in the isolated test directory and the closure publication checkout were retained.

Home Assistant revoked the temporary administrator credential, and certificate-validated HTTPS returned HTTP 401. The release-host handoff covers deletion of the revoked local file and guarded synchronization of the canonical checkout, both on read-only mounts in the execution workspace.

Phase 112 evidence gaps remain open. RC17 resolved persistence of the eight LEV-005 capture measurements. Directional TAP delivery, current receiver receipt, the live H2H SPAN destination and its forwarding exclusion, complete H2H forwarding, and the remaining collector coverage gaps still require independent evidence.

## Phase 112.1 · Live evidence continuation

Read-only continuation on December 23 against accepted RC17. No application, configuration, monitoring or device changes were made. Private evidence is retained under `local/validation/phase112-directional-20261223-115948/` with checksums.

| Check | Result and remaining action |
| --- | --- |
| LEV-002 · Garland directional delivery | **Closed for all cabled outputs.** D2 is verified for all four copied directions. The three hourly Zeek connection archives from 08:00 to 11:00 local time on the sensor attribute packets to each tapped link by source L2 address. FortiGate interface inventory identifies both gateway ports. Gateway ARP identifies the ISP handoff, and the switch FDB learns the gateway's internal port on the cabled switch port. Among the 20 busiest address pairs, link 1 carried 2.79 million gateway-to-ISP and 6.28 million ISP-to-gateway packets, with 30,268 TCP handshakes observed in both directions. Link 2 carried 0.97 million gateway-to-switch and 0.38 million switch-to-gateway packets, with 6,707 bidirectional handshakes. Zeek capture loss stayed between 0 and 3.7 percent per 15-minute interval, except for one 41 percent interval from 09:46 to 10:01 local time. Atlas does not yet derive this evidence automatically. Read-only header captures on the hypervisor at 20:31 UTC show that output C1 delivers both directions of link 1 and nothing else: 3,691 provider-to-gateway and 1,309 gateway-to-provider frames out of 5,000. Output C2 delivers both directions of link 2: 3,425 switch-to-gateway and 1,484 gateway-to-switch frames, plus 32 spanning-tree and LLDP frames from the switch on the same link, out of 4,941. Both hypervisor ports are receive-only. D1 has no receiving cable. Evidence: `local/validation/phase112-directional-20261223-115948/`, `local/validation/phase112-tap-c-outputs-20261223-2031/`. |
| LEV-001 · H2H SPAN identity and forwarding exclusion | **Closed: resolved in production, exclusion proved offline with synthetic rows.** Owner-supplied firewall CLI output confirms that the internal hardware switch mirrors `internal1` to `internal2` (FortiOS default direction, not printed). The branch Corelight sensor captures on the SPAN destination, deduced from 519 bidirectional third-party TCP handshakes, not cable-verified. RC18 resolves both SPAN ports in production. The proof replayed `trace_path` from RC18 source `f2224c9` against a copy of the production Atlas store saved at 21:06 UTC. That store has no live row other than the SPAN record touching the SPAN destination, and it omits 5,033 bounded evidence rows. With live rows only, there was no candidate to the sensor in either run. Two synthetic rows were then added in memory: an LLDP adjacency from `internal2` to the sensor, and a host route out of `internal2` to the sensor's capture address. Without the SPAN record, each produced one candidate through `internal2`. That held on the physical and combined layers for the adjacency, and on the combined layer for the route, because routed hops are never physical. With the SPAN record present, both produced none. A synthetic adjacency on the forwarding port `internal1` gave the same candidate in both runs. The live HQ-to-branch tunnel gave no physical or combined candidate in either run, because the bounded store lacks its supporting rows. Evidence: `local/inventory/h2h/`, `local/validation/rc18-cutover-*/`, `local/validation/rc18-acceptance-20261223T210634Z/`. |
| LEV-003 · Current receiver receipt | **Closed and live.** The installed UTMStack 11 has no Log Analyzer SQL API, so a `utmstack-v11` probe adapter was added. Read-only runs then found the sensor's current `http` events indexed within 1 to 3 seconds. The owner enabled the UTMStack trapper items, restricted senders and added a host PSK. The probe now sends every five minutes from the development host. The Atlas production store shows a current, confirmed `receiver_ingestion` record for TAP output D2 at the sensor's capture interface, with receiver confirmation. One transient UTMStack search error was observed in 52 requests, so the probe retries a failed receiver read once. LogScale receipt is out of scope because that receiver is being removed. Evidence and rollback: `local/validation/phase112-receiver-20261223-123950/`. |
| LEV-004 · H2H forwarding | **Closed. Forwarding is established, and the owner accepted the down third selector as a residual limit on December 23. The selector test was not run.** *Routes:* the branch routes the HQ LAN through its tunnel, with its default route via `wan1` (owner CLI, 17:09 UTC). HQ statically routes the branch LAN and the tunnel-address range through `H2H-Tunnel` (NetOrbit FortiGate read, 22:01 UTC, after the HQ reboot). *Uplink:* the branch `wan1` is up at 1 Gb/s with a default route to its upstream NAT router (owner CLI, 17:09 UTC). The tunnel was still up in the owner's summaries at 22:13 UTC. *Two-way traffic:* the owner's summaries by 22:13 UTC show rx +2,048 and tx +9,432 packets. The earlier counter reset is consistent with renegotiation after the HQ reboot. *Third selector:* it covers only the two tunnel endpoint addresses. The branch has no route to the HQ tunnel address through the tunnel and no `remote-ip`, so that traffic follows the default route out `wan1` and never matches the selector. HQ routes the tunnel-address range into its tunnel. HQ's phase-2 selectors are not in saved evidence, so the two ends of this selector cannot be compared. The owner's earlier ping used public addresses and does not test this selector. The source-address test commands are in private evidence. Bringing the selector up would need a branch routing change, which only the owner can approve. Evidence: `local/inventory/h2h/`. |
| LEV-005 · Collector coverage | **Accepted.** The owner reports that the UniFi controller behind the offline "Default" entry is down for maintenance. Its connection errors are expected until it returns. Humio/LogScale receipt is out of scope because that receiver is being removed. |

The revoked Home Assistant credential file has been removed. The local credentials directory is empty, a scan of `local/` found no token-shaped strings, and the canonical checkout matched `origin/feature/network-atlas` at `b0963f3` when checked. Later Phase 112.1 and RC18 commits were held locally and published at the RC18 checkpoint below.

## Network Atlas 2026.12.0rc18

Release source `f2224c9` resolves the interfaces of a device bound to one Zabbix host by `Zabbix host ID`, when no other collector inventories it. The interface table comes from the ifIndex and port name in its Zabbix SNMP interface items, and inconsistent indexes or names are left out. The owner approved the release for the branch firewall (LEV-001). The source and its Phase 112.1 evidence commits were published to `origin/feature/network-atlas` at `40a2280`. A redacted gitleaks 8.28.0 scan of `b0963f3..40a2280` found no leaks.

**Regression.** Independent regression of the RC18 tree at `40a2280`: 499 Python tests passed with 7 skips, 43 Corelight tests passed with 3 subtests, and 84 card tests passed. The new end-to-end test fails without the change, with both SPAN ports reported unresolved.

**Package.** The package is in `local/releases/2026.12.0rc18/` and is staged on HAOS at `/config/.netorbit-rc18-20261223T201252Z/release/`. It contains the 38 tracked application files. The cutover helper is the RC17 helper with versions shifted by one release.

| Artifact | SHA-256 |
| --- | --- |
| `netorbit.zip` | `e3c06218072f1da87546ad0d9a2a1cddf39feef9a3afe21e9c4f33120f103aff` |
| `netorbit-2026.12.0rc18.tar` | `05f513a1cea9a7f9e29b485e68c45393ce5f79ec6e72c64265550f5454cc7cb2` |
| `RC18-FILES.sha256` | `e6d875814d1f85d62e43be699396cd5ca150f750a807e2e1a98ba58b47e0e040` |
| `HAOS-CUTOVER.sh` | `7823c9249ba95a5bdf702e22540aa818ed01a57c28b79c0c755db2514299a355` |
| `SHA256SUMS.txt` | `817b14a5d595f44f375d8cfa6b7a334c1ff1c90e88afb6ebae83320d6bacf9f0` |

**Cutover.** On December 23 at 20:13 UTC, Home Assistant 2026.12.3 moved from verified RC17 files to `2026.12.0rc18`. The helper verified the release, the full backup and the RC17 baseline, captured the Atlas checkpoint, verified the rollback archive, and started Core. Before and after the cutover there were 164 NetOrbit entities, 17 configured hubs, 163 Atlas nodes, 512 journal entries and 1,245 baseline facts. The branch SPAN record changed from unresolved to resolved on both ports.

**Discovery cycle.** A read-only check at 20:56 UTC, 43 minutes after cutover, found the following. Core was healthy, with zero NetOrbit errors since its most recent start. That start was the administrator restart at 20:36 UTC, found later. The store was saved at 20:55 at 4,193,444 bytes, within its 4 MiB budget. The rolling 512-entry journal had recorded a new change at 20:52. Counts were unchanged, the SPAN record was current and resolved, and the receiver receipt was current and confirmed. Evidence: `local/validation/rc18-cutover-20261223T201252Z/`.

**Rollback material.** Full HA backup `b90ee4b8` (full type, recorder included, 638,709,760 bytes, SHA-256 `4b06d0a8f313edae314400f2fea8063a07f1c8ba21730dff87dbcc663df7cfe3`). Also retained in `/backup/network-atlas/rc18-20261223T201252Z/`:
- The RC17 application archive `netorbit-rc17-rollback.tar`, SHA-256 `438f49e29adb92a0430c80644a5a5b094f00e33deb41fb688d7ef1cc5ac2917a`.
- The pre-deploy Atlas checkpoint, SHA-256 `d12b37c66f030649e34eb8b2afe782469c9bc3498207c679b04822260d5bcd95`.

Roll back with `HAOS-CUTOVER.sh rollback 20261223T201252Z b90ee4b8 <entry>`.

### RC18 acceptance gaps (read-only, 21:06 to 21:20 UTC)

Home Assistant restarted at 20:36 UTC through a `homeassistant.restart` service call. The owner confirmed it was expected: an app update. Closed. Evidence: `local/validation/rc18-acceptance-20261223T210634Z/`.

| Gap | Result |
| --- | --- |
| LEV-001 exclusion proof | **Pass, synthetic.** See the LEV-001 row in Phase 112.1. The proof used the RC18 source against the production store, with synthetic rows on the SPAN destination because the store has no live row there. |
| Continuity | **Pass.** Compared against backup `b90ee4b8` one by one. All 164 pre-cutover NetOrbit entity registry IDs kept their `entity_id` and `unique_id`, with no field removed. The config entry, including all options, is identical. All 14 Lovelace files are identical, including the saved NetOrbit dashboard. There are two differences. First, one entity was added at 21:14 UTC, when discovery found a new device. Second, 106 node sensors changed only `modified_at`, to 20:37 UTC, one minute after the 20:36 restart. In the RC17 registry the same 106 sensors carry a stamp three minutes after RC17's final start, so every Core start updates them with no stored value changing. That predates RC18, and the mechanism is not identified. |
| Discovery cycles | **Pass. The cause was the owner's HQ firewall reboot at 21:07 UTC, made because of performance issues.** Three consecutive scheduled cycles were recorded, at 21:08:27, 21:13:56 and 21:19:11 UTC. Saves were within the 4 MiB budget, with 1,244, 1,266 and 1,268 facts, 0 pending owners and 0 NetOrbit errors. Each journal update was a strict append-and-trim: the 20, 35 and 2 oldest entries were evicted for capacity. 413 of the 512 pre-cutover entries remain. The churn followed the reboot. Hypervisor uplinks lost link and the switch reported its gateway uplink down. The FortiGate read failed at 21:08:44. Inferred site membership and Zabbix bindings that depend on current gateway and hypervisor data were removed, then restored unchanged by 21:14. No NetOrbit defect was found. The code path is unchanged from RC17. Evidence: `rc18-acceptance-20261223T210634Z/churn/`. |
| Served card and views | **Pass, owner check.** The served card matches the RC18 release byte for byte, and all 38 installed files match the release manifest. The owner confirmed all eight views, plus TAP and Monitoring at phone width, with the backend and the card both at `2026.12.0rc18`. Earlier screenshots came from a stale `rc15.post3` card cached in the browser and do not count. No second NetOrbit card is registered in Lovelace resources, `/config/www` or HACS. |

**RC18 is operationally accepted.** All four acceptance checks pass and the owner confirmed the views. Phase 112 is closed with its known limits; see Current state.

LEV-004 remains open until the down selector is observed.

### RC18 capture checks (read-only, 22:19 UTC)

- **C1 cable record:** correct as recorded. Atlas records C1 to PM1 `eno4`, and the 20:31 UTC header capture of link 1 ran on PM1 `eno4`. The handoff's mention of PM2 is wrong. The owner confirmed the record on December 23.
- **Capture bridges:** both are Linux bridges with ageing time 0 and STP off, with no MACs learned on either physical port, so they flood like hubs. In 60 seconds, 244,402 frames arrived on the C1 port and 244,463 left on the monitoring VM's tap; the 61-frame difference comes from reading the two counters a moment apart. On the C2 port, 134,242 arrived and 134,238 left; the 4 missing frames were dropped at the NIC. MAC learning does not block unicast, and no change is proposed.

## Operations · HQ firewall performance

The owner rebooted the HQ firewall at 21:07 UTC on December 23 because of performance issues. This item does not block RC18.

- **Metrics:** not available. The Atlas store retains no HQ firewall CPU, memory, session or throughput history, because those rows are bounded out. Charting the 24 hours before and after the reboot needs Zabbix history, which needs Zabbix API access or an owner export. That access is not available read-only. What was high, and when, is not determined.
- **Monitoring load:** can't be determined without CPU history. The request volume is modest. Zabbix polls the firewall with about 7 HTTP API requests and about 29 SNMP, ping or script checks a minute. NetOrbit makes about 15 REST reads per discovery cycle, roughly every 5.5 minutes. RC18 changed no FortiGate polling. The cutover at 20:13 and the Home Assistant restart at 20:36 each caused one full NetOrbit read at startup. Tunnel traffic in the owner's summaries was small.
- **Next slowdown, before any reboot:** run the read-only commands `get system performance status`, `diagnose sys top 2 20 1`, `diagnose sys session stat`, `diagnose hardware sysinfo conserve` and `diagnose debug crashlog read`, and keep the output.

## Network Atlas 2026.12.0rc19

Content commit `6f78afe` applies the owner's Atlas view fixes:
- MAC-named ports are drawn once, whatever their spelling.
- Wireless follows wired switch links to the gateway.
- Physical draws mesh uplinks, names a guest's Proxmox host and marks remote-site devices.
- A switch's `local Port 9` matches `0/9`.

The patch's five new tests fail on the RC18 source and pass with the patch. The version is prepared at `dbcc776`.

**Validation.**
- **Tests:** full pytest passed 500 with 7 skipped. Card tests passed 88. Corelight passed 43 with 3 subtests. The address check is unchanged at 43 pre-existing hits.
- **Browsers:** Playwright 1.63.0 ran `interact.js` and `atlas-check.js` at 1920×1080 and 1366×768, passing in Chromium and WebKit.
- **Isolated cycle:** a throwaway Home Assistant 2026.12.3 on an internal-only container network, with a made-up documentation subnet. The RC18 end-to-end harness passed in both engines. Then RC18 → RC19 → RC18 → RC19 from the release archives kept every entity ID, the config entry's options and data, the Lovelace files and the Atlas store. The installed manifest, served card and compiled backend matched each version. The log check found 0 NetOrbit problems.

**Cable record replay.** The owner's three verified cables were added in memory and replayed from the saved production Atlas store through the RC19 reconcile step and card:
- The alien access point and Switch-Flex-HT reach the HQ gateway.
- The H2H switch and its access point join the branch firewall in Physical.
- No new conflicting links appear in Physical, Wireless or Logical, and two existing port 18 conflicts clear.
- No record disagrees with port 18. The cable is recorded without Switch-Flex-HT's own port name; see the backlog item.

The store is a bounded snapshot, so the replay covers the retained rows only.

| Artifact | SHA-256 |
| --- | --- |
| `netorbit.zip` | `60da1c28447f26c81580a1ec4b3203b617ff21a9bd0fca678b88eb71fbde9201` |
| `netorbit-2026.12.0rc19.tar` | `22bed9968bf70876a4aae35ce35f95306e076fd91c0bb1fb8efe3cf19f5ef0e5` |
| `RC19-FILES.sha256` | `613751a08c86d4970c1c25d5e882c9c1a6cf4c756b573db62ba10169e5ab45f5` |
| `HAOS-CUTOVER.sh` | `573c28186ceb8cc49e98745eed1d8e28487f1f5409d5388619aabaa48edb564a` |

The package is in `local/releases/2026.12.0rc19/`. Its cutover helper and guide are the RC18 ones moved up a version, with RC18 as the rollback baseline. It has not been staged on HAOS.

### RC19 production cutover (December 24)

The owner approved the cutover.

**Preparation.** The release was verified against its checksums and staged on HAOS, where it was verified again. Full backup `0246deca` was created: full type, recorder included, 650,752,000 bytes. Its payload was checked for the recorder database, entity registry, NetOrbit store and integration.

**Cutover.** The guarded helper ran from 00:58:42 to 01:00:38 UTC. It captured the Atlas checkpoint, verified the RC18 rollback archive and swapped RC19 into place.

**Automatic checks.** Rollback would have run if any check failed; all passed:
- installed manifest, Core, the 38 files against `RC19-FILES`, and the served card;
- all 165 entity IDs;
- the config entry, identical;
- all 14 Lovelace files, identical;
- the Atlas store: 4,193,253 bytes, facts 1,277 → 1,280, 0 pending owners, journal append-and-trim;
- no NetOrbit errors.

**Discovery.** Three scheduled cycles, at 01:05:12, 01:10:34 and 01:15:53 UTC:

| Cycle | Store size | Facts | Pending owners | Journal | NetOrbit errors |
| --- | --- | --- | --- | --- | --- |
| 01:05:12 | 4,193,317 | 1,280 | 0 | 512, no appends or evictions | 0 |
| 01:10:34 | 4,193,413 | 1,280 | 0 | 512, no appends or evictions | 0 |
| 01:15:53 | 4,193,430 | 1,280 | 0 | 512, no appends or evictions | 0 |

Collector evidence stayed current. The only failing sources are the "Default" UniFi entry under maintenance. The startup wrote 5 journal entries, which evicted the 5 oldest for capacity.

**Comparison with backup `0246deca`.** Done one record at a time: all 165 NetOrbit entity records, the config entry and all 14 Lovelace files are identical.

**Cable import.** The import needs a Home Assistant action, and the development session holds no Home Assistant token. The owner runs it from the prepared private steps. The settings were snapshotted first and are unchanged since the replay.

### Owner cable import (December 24)

The owner ran the import at 13:50 UTC. The result was checked after the 14:01 UTC discovery cycle:

- **Settings:** only the four hubs named in the import changed, each exactly as imported. No hub was added or removed, and no other option changed.
- **Store:** three manual cable records, all confirmed: the HQ gateway to the alien AP, the branch gateway to its access switch, and the HQ core switch to the downstream flex switch, whose own port is left blank. No existing evidence row changed classification. The backend's conflicting rows are the same as before the import and are not related to cabling.
- **Card Physical view, over live data:** all three devices sit where the owner placed them, and the branch AP sits behind its switch. Conflicting edges fell from 8 to 6, with none new.
- **Store totals:** 164 nodes, 1,291 facts, 0 pending owners.
- **Rollback:** the prepared private rollback import.

## Network Atlas 2026.12.0rc20

The owner did not accept RC19. It stays in production until RC20 replaces it, and deployment waits for the owner's approval.

**Content.**
- `9a15589`, the owner's view patch: a port that one source names by MAC address and another names as a port is now one port, and a remote site is drawn from its provider through its own gateway.
- `2e6f062`, the owner's online-status patch: a device that Zabbix reaches counts as online, and a provider or remote site with no address shows as unknown.
- `7cb267e`: a device named in a verified cable keeps the role its controller reports. Without this, the Wireless view stopped the branch site's access point at its switch instead of reaching the site's gateway.
- Each change comes with tests that fail without it.

**Release tests.** All passed:
- the full Python suite, card tests, Corelight tests and the examples check;
- the browser preview checks in Chromium and WebKit at both standard sizes;
- an isolated Home Assistant 2026.12.3 cycle, RC19 → RC20 → RC19 → RC20, which kept every entity ID, the settings, dashboards and Atlas store, matched versions at each step, and logged no NetOrbit problems.

**Live replay.** The saved production store was replayed through the card:
- RC19 showed 6 conflicting physical links on three core-switch ports with access points or a switch behind them. RC20 shows none in either view, with the same device pairs.
- The branch site starts at its gateway in both the Physical and Wireless views.
- On live data, the online-status change turns the branch gateway online and shows the HQ provider as unknown. The other not-seen devices are covered by the private Overview audit, with proposed owner actions.

**Branch records.** The owner confirmed the branch cabling. Import and rollback files are drafted privately and not imported:
- a provider hub cabled to the branch gateway's WAN port;
- the sensor host's cable on the SPAN destination port, which stays out of forwarding paths;
- an optional branch-switch hub, which holds the access point and camera ports.

In-memory replay over the live store shows no class changes on existing rows, no new conflicts, and no path through the SPAN port.

### RC20 production cutover (December 24)

The owner approved the cutover.

**Preparation.** The release was verified and staged. Full backup `881d288d` was created, with the recorder included.

**Cutover.** The guarded helper ran from 14:56 to 14:58 UTC. Rollback would have run if any automatic check failed; all passed:
- manifest, Core, files against `RC20-FILES`, and the served card;
- all 165 entity IDs;
- the config entry and all 14 Lovelace files, identical;
- the Atlas store;
- no NetOrbit errors.

**Discovery.** Three scheduled cycles, at 15:02, 15:07 and 15:12 UTC: store size about 4.19 MB, 1,286 to 1,291 facts, 0 pending owners, 0 NetOrbit errors.
- The second cycle recorded 12 link removals. These were baseline facts last seen between 21:11 UTC on December 23 and 05:37 UTC on December 24 aging out: superseded mesh uplinks and older names for links that are still current. It also recorded an access point coming back online.

**Comparison with backup `881d288d`.** All 165 entity records, the config entry and all 14 Lovelace files are identical.

**Live checks.**
- The branch gateway is online, and the HQ provider shows as unknown.
- The served card shows no conflicting links on live data, including the three core-switch ports.
- A full RC20 backup, `e61a4cd5`, is the undo point for the branch-site imports.

### Branch-site records imported (December 24)

The owner imported both prepared drafts in a single settings write at 15:35 UTC. The result was checked after the 15:39 UTC discovery cycle:

- **Settings:** the two new hubs and the cable lists were applied exactly as drafted, and nothing else changed.
- **Entities:** two new entities, one for each new hub. No existing entity is missing.
- **Branch switch:** its hub took over the switch's UniFi identity. The twelve journal removals are the same links filed under the hub.
- **Cable records:** all seven are confirmed. No existing evidence row changed class, and the only conflicting rows are two older ones that have nothing to do with cabling.
- **Paths:** no forwarding path uses the SPAN destination port.
- **Card views, over live data:**
  - Physical runs from the provider to the branch gateway, its switch, then the access point and camera. The sensor host sits on the SPAN port.
  - Wireless starts at the branch gateway.
  - Neither view shows any conflict.
- **Undo point:** RC20 full backup `e61a4cd5`, taken before both imports.

### Sleeping devices patch (December 24)

The owner's patch that shows a device allowed to sleep as gray **Asleep or off**, instead of not seen, is committed under Unreleased. It is not packaged or deployed, and production stays on RC20.

- **Card tests:** 92 pass. The new test fails without the change.
- **Python tests:** 504 pass, 7 skipped.
- **Browser checks:** the Chromium and WebKit preview checks pass.
- **Read-only check of a smart bulb that went not seen:** neither the firewall nor the controller has seen it answer since the previous afternoon. No change was made.

### RC20 accepted (December 24)

The owner's view check passed all eight views, with the backend and card both at `2026.12.0rc20`. RC20 is operationally accepted and is now the last accepted release. Its restore point is full backup `e61a4cd5`. The RC18 and RC19 rollback material is kept. The branch-site imports and the device cleanup are complete.

### Physical-hosts patch (December 24)

The owner's patch that draws Proxmox hosts and map-placed devices in Physical is committed under Unreleased.

- **Card tests:** 93 pass. The new test fails without the change.
- **Python tests:** 504 pass, 7 skipped.
- **Browser checks:** the Chromium and WebKit preview checks pass.

A live replay through the patched card compared the Physical view with RC20:

- **Links:** no existing link changed. The patch adds 14 guest links and 7 placement links.
- **Conflicts:** none, before or after.
- **Map-placed devices:** each is drawn behind its access point.
- **Bottom row:** shrinks from nine items to two: a manual access-point hub with no evidence, and one addressless device.
- **Proxmox hosts:** this check failed. Each host shows its guests but has no link to a switch port, and is also drawn a second time as the device the switch learned. RC21 was not prepared.

### RC21 prepared (December 24)

The owner's Overview fixes patch is committed under Unreleased. It changes four things:

- A device in the firewall's current ARP table counts as present.
- A device that is off keeps its last automatic place.
- On a mostly placed map, the few unplaced devices share one **Location unknown** group.
- A Proxmox host is matched to the device the switch learned, through the host's bridge address.

That bridge-address match replaces the address join proposed earlier. The earlier note that Proxmox reports no host address was wrong: the bridge interfaces do carry it.

**Tests:** 507 Python tests pass with 7 skipped, plus 94 card tests and 43 Corelight tests. The Chromium and WebKit preview checks pass.

**Live replay.** It ran after two full scans with every guest powered on, applying the patched backend rules to the live inputs and comparing the patched card with RC20.

- **Physical:** each Proxmox host is drawn once, on its switch port, with its running guests. Only those two port links were re-keyed to the merged host. There are no conflicts.
- **Overview:** the three laptops that block ping show online from the firewall ARP table. They are the only devices that rule turns online.
- **Location unknown:** holds two devices.

**Release.** RC21 (`abc3474`) is packaged with 38 files, the same set as RC20. The RC20 → RC21 → RC20 → RC21 cycle on an isolated Home Assistant 2026.12.3 kept:

- the entity IDs
- the settings
- the dashboards
- the Atlas store

The installed, served and compiled versions matched each step, and the log check found no NetOrbit problems. RC21 is not deployed.

A private branch-site placement draft and its undo file are prepared and have not been run.

## RC21 deploy attempt, rolled back (20261224T182742Z)

- Owner approval on December 24: deploy RC21 with the guarded procedure, rolling back automatically if any check fails.
- The release was verified and staged. Pre-cutover full backup `eede9cc5`: full, HA 2026.12.3, recorder included, payload checked. The helper deploy exited 0.
- Checks after cutover:
  - Passed: manifest, Core, 38 installed files, served card rc21, config entry, 14 dashboards, and the Atlas store (4,193,478 bytes, facts 1457 → 1459, journal append-and-trim). No NetOrbit errors.
  - Failed: entity IDs, 167 → 166.
- Rolled back with `HAOS-CUTOVER.sh rollback 20261224T182742Z eede9cc5 <entry>` (exit 0). RC20 is restored: files match RC20-FILES, served card rc20, config entry and dashboards identical, no NetOrbit errors.
- Cause, read only: a phone on the IoT Wi-Fi received, by DHCP, an address that a hub not seen since December 14 still has configured. Discovery drops any device whose address belongs to a hub. Under RC20 the journal shows the phone added at 18:21. Under RC21 it shows it removed at 18:31, after its address settled. RC20 has the same code, and the entity stays absent after the rollback. This is not an RC21 regression. Recorded in the backlog.
- Kept: the failed RC21 copy on HAOS and the private receipts in `local/validation/rc21-cutover-20261224T182742Z/`.

## RC21 deployed (20261224T222258Z), waiting for the owner's view check

- Second attempt, approved by the owner with a new stamp and backup. A missing entity is accepted only with a normal discovery reason.
- Before the attempt the owner removed the stale branch AP hub that held the phone's address. Nothing else in the settings changed.
- Two scans, then the baseline: 168 entities, phone included. Full backup `6eb9a45a`. The helper deploy exited 0.
- All checks passed: 168/168 entities kept, config entry and 14 dashboards identical, served card rc21, no NetOrbit errors.
- Three cycles: facts 1472, pending 0, store about 4.19 MB.
  - Cycle 1 journal: 42 interface entries, an AP's 21 interfaces reread with their names.
  - Cycles 2 and 3: no changes.
  - Entity records, config entry and dashboards identical to the pre-cutover backup.
- Live checks:
  - The three laptops are online and present in the gateway ARP table.
  - PM1 and PM2 each appear once on their switch ports with 5 and 12 guests. 0 conflicts.
  - 7 sleeping devices are drawn gray as asleep, and none is stale or offline.
  - Location unknown holds the two predicted devices.
  - Physical draws the branch as ISP → Shield-1 → Switch-Flex-H2H → AP-H2H, with the camera on the switch and H2H-Control on Shield-1.
- The three switches added as manual hubs on December 24 are not duplicates.
- RC21 full backup `c348db93` is verified.

## RC22 prepared (Overview placement)

- The owner reviewed RC21: Physical is good, Overview placement is not. RC21 keeps running, not accepted.
- Owner patch `atlas-overview-placement.patch` → `2a57918`. Overview places hubs from recorded cables, neighbour reports and controller uplinks, and places devices from recorded cables and controller ports further down the same branch. In the tree layout, a provider with nothing attached sits between the Internet and the gateway.
- Tests: 515 passed / 7 skipped, card 95, Corelight 43. Chromium and WebKit preview checks pass. The new tests fail without the patch.
- Read-only live replay over two scans: 11 parent changes, identical in both cycles, every one matching Physical.
  - Four mesh or LLDP access-point moves.
  - Seven devices moved to the switch or access point the controller names.
  - No locked-parent disagreements and no loops.
- RC22 release `0d293ec` was packaged (8/8 checksums), and the isolated RC21 → RC22 → RC21 → RC22 cycle passed. Not deployed.
- Private drafts, not run: the device-settings import and its undo. Records in `local/validation/rc22-overview-replay-20261224/` and `local/releases/2026.12.0rc22/`.

## RC22 deployed (20261225T033557Z), waiting for the owner's view check

- The owner approved RC22 with a new stamp and backup, under the same entity rule as RC21. Before the baseline, the only settings change was the owner's import marking four devices as allowed to sleep.
- Two scans, then the baseline: 168 entities. Pre-cutover full backup `c01d15ed`. The helper deploy exited 0.
- All checks passed: 168/168 entities, settings and 14 dashboards identical, no NetOrbit errors.
- Three cycles: no journal changes, facts 1473, pending 0. Identical to the pre-cutover backup.
- Live checks:
  - All 11 replayed parent moves are present, with no loops.
  - Two cameras alternate between two adjacent hubs, following the controller's alternating port reports (backlog).
  - FortiSwitch 108EP is online.
  - ISP Router is drawn between the Internet and Shield-2 in the tree layout.
  - The four sleeping devices are gray.
- RC22 full backup `98f9af7c` is verified.
- Owner confirmation recorded: the stale Fortinet MAC is Shield-1's, from before its move to H2H. The open item is closed.

## RC22 accepted; RC23 patch replay not clean

- The owner accepted RC22 (`0d293ec`) on December 25, after checking all eight views with the backend and card at rc22. Known issue: camera flapping between AP-Hottub and Switch-Flex - HT, fixed by the RC23 patch.
- Owner patch `atlas-live-placement.patch` (base `bd11fbb`): placement through ports that lead to a child hub, a cross-branch move for a client alone on a controller port, and a 14-day rule for discovered devices nobody saved.
  - It passed 519 Python tests (7 skipped), 95 card tests and the Chromium and WebKit checks. Its new tests fail without it.
  - It was applied in the working tree only, then reverted. It is not committed.
- Read-only replay over four live scans:
  - 15 parent changes, the same in every scan.
  - Both cameras stay under AP-Hottub whichever port UniFi names.
  - NVR, Control and CC-102-LAN move under the Office LAN switch.
  - One move is wrong. A Proxmox container with interfaces on two bridges has its LAN interface moved to the IoT switch, because the other interface's port report follows the guest's shared identity.
- 14-day rule:
  - One discovered device would leave the map now, and two within 7 days. One of the two is the stale Shield-1 entry.
  - No hub, saved device or monitored device is on either list.
- Private record: `local/validation/rc23-live-replay-20261225/`.

## Office LAN switch cable draft

- Owner confirmed Shield-2 internal4. Read-only checks: internal4 exists in the LAN switch group and is up at 1 Gbps, with no recorded cable, tap or LLDP neighbour. The switch's Port 1 is up, marked as uplink by UniFi, and has nothing else named on it.
- A private draft and undo set this one cable on the switch hub, which had no cables or fields. No cables are recorded for the NVR, Control or CC-102-LAN.
- RC23 replay with and without the cable: identical placement.
- The same scan showed that the wrong pihole-01 move in the RC23 patch depends on UniFi naming that container alone on its port, so it would come and go between scans.

## RC23 deployed

- The owner ran the Office LAN cable import. Settings changed by that one cable only.
- Owner patch v2 (base `d0d7df8`) keeps a device with interfaces on two networks where its own interface is, and keeps devices the monitoring server watches. It passed 522 Python tests (7 skipped), 95 card tests and the Chromium and WebKit checks; its tests fail without it.
- Read-only replay over four live scans plus the four saved scans: the same 14 parent changes in every scan; pihole-01 stays under FortiSwitch 124EF, including scans where UniFi names it alone on the IoT switch port; both cameras stay under AP-Hottub; the only device leaving is Proxmox Server Solutions 50:A4. The cable changes no placement.
- Isolated RC22 to RC23 to RC22 to RC23 cycle passed.
- Cutover 22:34 to 22:37 UTC with the guarded helper; all checks passed. 168 to 167 entities: only the 50:A4 device, removed under the 14-day rule.
- Three discovery cycles: live placement of 165 nodes matches the replay in every cycle, with no journal changes, no flapping and no NetOrbit warnings. Physical draws the Office LAN switch cable from Port 1 to Shield-2 internal4.
- Verified RC23 backup `93559088`.
- The Atlas store is close to its 4 MiB limit (820 bytes free after cutover). It trims itself; watch it.

## Codex handback record (December 29; handoff stays open)

*It does not close the handoff; that waits until the owner says Codex is back. Private details (addresses, account names, hosts and evidence) stay in `local/`; this record names only what the map shows.*

### What each accepted map now answers

| Map | Question it answers | Accepted in |
|---|---|---|
| Overview | Which devices are on the network, where each one sits from the gateway outward, and whether it is online, counting Zabbix, controller and firewall ARP sightings as well as ping. | RC20, RC22, RC23, RC25, RC26 |
| Physical | What is cabled to which port, from recorded cables, controller uplinks and neighbor reports, with learned reachability and unresolved attachments drawn apart. Access points carry their Wi-Fi clients. | RC26 (finished) |
| Logical | Which networks the firewall has, with addresses, VLANs and the devices on each; which networks its rules let start a connection to which; tunnel state; switched-off networks and networks Home Assistant doesn't scan. | RC28, RC29, RC30 |
| Virtual | Which guests run on which Proxmox host, on which bridges and networks, and which switch port each one depends on (recorded, or likely). | RC30 |
| Wireless | How each access point connects back, how many devices it has, its weakest signal, and which devices have a weak signal. | RC31 |
| TAP/Monitoring | Which capture outputs are cabled and receive traffic now, and what each sensor processes. | RC32 |
| Performance | One line per device and trouble: what is wrong, since when, whether it is getting worse than the same hour a week ago, and when a disk fills. | RC32 |
| Security | What to fix first per device (silenced warnings shown as known, unbought add-ons only counted), grouped repeated alerts with open ones first, and what the internet can reach from the firewall's rules and port forwards. | RC33, RC34 |

### Releases RC18 to RC34

- **RC18** (`f2224c9`): Zabbix-bound devices resolve interfaces from Zabbix SNMP items; UTMStack 11 receiver probe. Accepted.
- **RC19** (`dbcc776`): one port per MAC spelling, Wireless follows wired switch links, Physical mesh uplinks and Proxmox hosts. Not accepted; replaced by RC20.
- **RC20** (`73bf732`): Zabbix reachability counts as online, remote sites drawn from their provider. Accepted (`e61a4cd5`).
- **RC21** (`abc3474`): FortiGate ARP counts as online, offline devices keep their place, one "Location unknown" group. Not accepted; replaced by RC22.
- **RC22** (`0d293ec`): Overview places hubs by cables, neighbors and controller uplinks. Accepted (`98f9af7c`).
- **RC23** (`08b5068`): controller-named ports behind hubs, unsaved devices leave after 14 days unseen. Accepted (`93559088`).
- **RC24** (`67556dd`): devices heard only on an uplink go behind the parent; hub interfaces fold into the hub. Superseded by RC25.
- **RC25** (`7e71278`): UniFi clients at other sites, Wi-Fi clients grouped under their access point. Accepted (`65fd7e79`).
- **RC26** (`9258598`): Overview keeps router-placed devices; access points count their clients. Accepted (`4ae04106`); Physical finished.
- **RC27** (`0fb74b6`): Logical networks, rule reachability and tunnel state. Not accepted.
- **RC28** (`78defb4`): dial-up tunnels, switched-off networks, FortiSwitch port VLANs. Accepted (`0a404741`).
- **RC29** (`4619d0b`): Logical tables replace its diagram; daily SNMP retry. Accepted (`2fcb4305`).
- **RC30** (`1eddf73`): Virtual guest list and likely switch ports; ARP-only networks in Logical. Accepted (`00e3c3ff`).
- **RC31** (`bb29bd7`): Wireless access point and weak-signal lists, mesh links drawn apart. Accepted (`04e6bc5a`).
- **RC32** (`1232116`): Performance trends and disk forecasts; TAP/Monitoring reads the sensor counter by name. Accepted (`592ccc59`).
- **RC33** (`1aa1dad`): Security fix-first list, grouped alerts, exposure from rules and port forwards. Accepted (`dfe36c85`).
- **RC34** (`e1126e0`): open alerts kept first, "Was open" alerts, unbought FortiGuard add-ons counted in a note, Security capture line matches TAP/Monitoring. Deployed December 29, `20261229T182253Z`. Accepted (`eef74c1e`); all eight maps accepted.

### Current rollback point

RC34 is the last accepted release; its restore point is verified full backup `eef74c1e`, kept on HAOS. To return to RC33, run `HAOS-CUTOVER.sh rollback 20261229T182253Z 5b18c04b <entry>`; RC33's own restore point `dfe36c85` is also kept on HAOS. Older backups are archived off HAOS with checksums in the private manifest.

### Open items

- HQ firewall performance (operations item).
- The private camera and remote-access plan, awaiting owner approval; the branch office camera can't be added until a source reports its MAC.
- TAP output D1 is uncabled; the SPAN exclusion proof is synthetic.
- Optional: send the sensor's Suricata counters to Zabbix more often (prepared, not applied).
- Replacement firewall rules: review the logged-deny export, then the owner decides when the old disabled rule is removed.
- Never delete the two protected owner accounts on the firewall.
- Reduce Atlas's firewall API and SSH access to read-only.
- Change the Home Assistant backup password. Save the old one first, because the archived backups need it.
- The unloaded UniFi "Default" entry causes a banner in Home Assistant; the owner decides what to do with it.
- FortiGuard renewal, planned by the owner.
- Security alerts: UTMStack alerts older than 24 hours aren't read again, and more than 500 alerts a day exceed the read limit.
- Alerts without an address show "Unreported endpoint"; show the reporting host or agent instead.
- Protection checks only cover devices that Zabbix monitors for them.

### Notes

- The alert triage automation runs on the SIEM server, does not use the UTMStack API key that was exposed and rotated, and was polling on December 30 at 09:10 local.
- GitHub Actions had never run on this fork before December 31: it was turned on that day. RC18 to RC34 and every earlier release were checked locally only (tests, examples check and, where recorded, a secret scan), not by the Validate or E2E workflows. On December 31 the examples check was made to pass: tests use documentation addresses, the few that test private-range behavior are marked, and one functional line in the path code has an exact-line exception.
- Six older SHA256SUMS manifests in the private validation records have known mismatches from edits made on December 26–27 (README notes added and one cutover's files rewritten during a later attempt). The secret-holding files they cover still verify.
- The receiver probe's UTMStack check failed about one run in seven (about 15%), all the time and not only around key changes. The owner-approved timeout change (`d170560`, December 30 at 09:27 local) gives each try 8 seconds, so two tries and the pause stay inside the 18-second limit per receiver. Its first three runs (09:30, 09:36 and 09:41) each finished in 2–3 seconds, reported fresh and were delivered to Zabbix. Result: from December 30 at 09:30 to December 31 at 09:30 local, none of 271 UTMStack checks failed (0%, against about 15% before); two runs reported delayed ingestion, which is not an API failure, and one slot was missed while the development host restarted. The slow-first-search cause is supported, and this item is closed.
- Two guests on the second Proxmox host are being decommissioned by the owner (details in `local/`). Their going offline is expected and is not a fault; they stay in Atlas until the owner says otherwise.
- The UTMStack agent container was moved to the correct bridge by the owner on December 30. Atlas's latest scan shows it online, on that bridge, behind the main switch.

### The owner's standing rules

- Routine development, targeted read-only diagnostics, tests, documentation and local commits go ahead; production deployment, destructive operations, credential changes and material network changes need explicit approval.
- Reuse the existing release, cutover and validation tooling; continue from the latest verified checkpoint; keep accepted releases, recovery material and rollback procedures. Delete no backup without approval, and only after a verified copy.
- Connect only to hosts already used for the project; ask before any other host. Don't connect to the FortiAnalyzer. Don't extract or use Atlas's FortiGate token or log in to the firewalls for configuration reads; Atlas reads the firewall itself.
- No firewall, Zabbix, UTMStack or sensor changes unless approved item by item; no packet captures on the TAP.
- Never delete the two protected owner accounts on the firewall.
- Never transmit or print credentials, keys or tokens. Never fabricate topology, forwarding or monitoring evidence, and mark inferences as inferred.
- Keep private details (addresses, names, signal levels, outage times, client details) in `local/`; commit only documentation-range examples.
- Keep work efficient: no redundant audits or repeated full-suite runs, and no unnecessary approval requests.
