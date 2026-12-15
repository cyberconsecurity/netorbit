# Network Atlas 2026.12.0rc1

## Install in a test Home Assistant instance

1. Back up the Home Assistant configuration and the installed NetOrbit integration.
2. Verify `netorbit.zip` against `SHA256SUMS.txt`. Extract the archive into `custom_components/netorbit` so `manifest.json` is directly inside that directory.
3. Restart Home Assistant and refresh the dashboard. The existing NetOrbit entry and card configuration carry over. The card's browser console banner should show `2026.12.0rc1`.
4. Select an Atlas view or use **Search topology** to inspect collected facts. Configure optional sources in NetOrbit options. Start with the [configuration guide](SETUP.md) and the [Atlas status and acceptance notes](../ATLAS_STATUS.md).
5. Use an account with administrative access for **Trace candidate path**, **Diagnose topology** and **Query Atlas**. MCP administrators can use the same [redacted queries](ASSISTANT.md).

The candidate uses a separate private Atlas history file in Home Assistant storage. Set the history retention in NetOrbit settings. Archive and share only synthetic examples or explicitly authorized diagnostics.

## Acceptance checklist

| Area | Acceptance check |
| --- | --- |
| Existing map | Open radial, balloon and tree views. Verify device counts, port details, grouping, editing, navigation and share behavior. |
| Physical | Compare SNMP port names, status, duplex, speed, counter rates, LLDP and aggregate members with the devices. Trace one verified cable and one redundant path. |
| Fortinet and UniFi | Verify scoped interface, zone, VLAN and route reads, active WAN next hops, switch ports and counters with the target firmware. Observe a known Wi-Fi client changing APs. |
| Virtual | Test a trusted Proxmox certificate and separated read-only token. Compare VM and LXC NICs and bridge configuration. Observe an authorized migration. |
| Monitoring | Confirm each Garland model and port mode against its guide and verify the NetMon or Corelight capture interface and both traffic directions. Compare Zabbix host matches, timestamps, symptoms and links with the server. |
| Failures | Remove read permission or simulate a timeout in a test environment. Confirm that failed and partial collections are visible and that a successful empty read clears associated evidence. |
| Paths | Compare candidate hops and VLAN selection with an independently verified path. Check that uncertain policy reachability, mixed evidence and monitoring gaps are visible. |
| Privacy | Verify that redacted queries omit real addresses, credentials, hostnames and raw capture data. Check the private Atlas store's file permissions. |
| Restart | Restart Home Assistant and verify stale snapshots are visible until the relevant sources refresh. |

Model-specific Garland REST discovery depends on the relevant vendor guide. Existing FortiGate entries may permit an unverified certificate or an explicit HTTP address. Use a verified HTTPS endpoint for acceptance testing. Standard SNMP collection uses the integration's existing community-based transport.

## Rollback

1. Stop the test Home Assistant instance. Preserve the Home Assistant backup, the candidate package and the current configuration.
2. Replace the candidate integration directory with the backed-up NetOrbit 2026.11.7 directory and restart Home Assistant.
3. Refresh the dashboard and check the original NetOrbit entry, device names, placements and the browser version banner.
4. Keep the separate Atlas history file if another candidate evaluation is planned. Restore the Home Assistant backup if you also need to reverse configuration edits.

GitHub release publication and production deployment require separate approval.

## Candidate validation record

- 382 Python tests passed. The seven skips cover six screenshot-only tests and one assertion for Home Assistant versions newer than the test runtime. The mDNS regression used a dedicated loopback port.
- 63 frontend tests passed. Home Assistant 2026.2.3 completed first-scan, card, share and authenticated Atlas action checks on an isolated network. Chromium and WebKit passed Atlas view and search checks.
- The isolated instance rolled back to 2026.11.7 and upgraded again with the same configuration. The tracked fixture kept its entity ID. The Atlas state files used mode `0600`.
- A synthetic checkpoint with 513 devices and 4,000 evidence records stored about 1.42 MB. On the test host, the initial reconciliation took 32 ms. Median times were 10 ms for unchanged reconciliation, 43 ms for a redacted evidence page and 23 ms for a path query.
- Local security checks covered collector permissions and redirects, authentication and redaction, malformed inputs, bounded response sizes and secret scanning. The managed security diff scan could not resolve the development checkout, so no managed report is available.
