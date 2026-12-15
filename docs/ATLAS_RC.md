# Network Atlas 2026.12.0rc2

## Install in an isolated Home Assistant instance

1. Back up the configuration and installed NetOrbit directory. Keep the RC1 package or commit `30c2e95` available for rollback.
2. Run `sha256sum -c SHA256SUMS.txt` beside the RC2 archive. Extract `netorbit.zip` into `custom_components/netorbit` so `manifest.json` is directly inside it.
3. Restart Home Assistant and refresh the dashboard. Confirm the browser console banner shows `2026.12.0rc2`, then open the existing NetOrbit card. Use **Fit diagram** to inspect the full graph and **Actual size** to read port labels on a narrow dashboard.
4. To exercise the diagrams, use the [synthetic modular TAP fixture](../tests/fixtures/atlas_rc2.json) under **Garland TAPs and capture connections** in NetOrbit options. See the [configuration guide](SETUP.md#garland-taps-and-capture-connections) for identifier syntax.

## Accept RC2

| Area | Verify |
| --- | --- |
| Overview | Switch between Radial, Balloon and Tree. Check counts, search, port details, editing and a saved device placement. Confirm the gateway address with the existing configuration. Check the firewall or router role against the operator's records. |
| Physical | Follow both verified inline pairs port by port. Each direction should have its own arrow within the same pair. Check that unresolved devices or interfaces are labeled, that the discovered TAP management identity appears only once in the graph, and that LLDP is distinguishable from verified cable evidence. |
| TAP/Monitoring | Follow each copied direction to its output and each capture cable to NetMon or Corelight. Check the cross-module aggregate, multiple capture destinations and the unused output. Open **Relationship records** to inspect timestamps and sources. |
| Candidate paths | Run **NetOrbit: Trace candidate path** in Developer Tools → Actions and select **Physical**. Trace both directions of a verified inline pair using device and interface names. Check that no path crosses between the two pairs inside the TAP or uses a capture output for production forwarding. |
| Live acceptance | Compare the software diagram to the actual cabling, gateway management identity, TAP model and pair modes. Confirm cross-module aggregation and both copied directions on the deployed capture tools. Check any device or interface left unresolved. Follow the existing vendor acceptance in the [status record](../ATLAS_STATUS.md). |

Model-specific Garland REST discovery still requires the applicable guide and authorized validation. Use verified HTTPS for FortiGate acceptance. NetOrbit preserves existing settings for the configured gateway, including settings originally entered with RC1.

## Roll back to RC1

1. Stop the test instance. Save the configuration, RC2 package and any modular TAP definitions needed for another evaluation.
2. Replace the integration directory with the RC1 package or the integration from `30c2e95`. Restart Home Assistant and refresh the dashboard.
3. Confirm the existing entry, device names, placements and `2026.12.0rc1` browser banner. RC1 reads flat TAP definitions. To use TAP evidence during rollback, restore the pre-RC2 TAP settings or translate the modular records into equivalent flat, qualified port names.

Production deployment and release publication require separate approval.

## RC2 validation record

- 385 Python tests passed. Six screenshot-only tests and one version-gated Home Assistant assertion were skipped. The mDNS regression used loopback.
- 64 frontend tests passed. Home Assistant 2026.2.3 on an isolated network passed onboarding, first scan, authenticated path tracing, and Chromium and WebKit checks for Physical, TAP/Monitoring and the existing Overview. Both browsers exercised Radial, Balloon and Tree, mobile width, graph scaling, search, layout editing and a saved placement.
- RC1 rollback and RC2 reinstall used the same Home Assistant configuration. The tracked entity ID and manual placement persisted. The modular TAP evidence returned on reinstall.
- The repository example check found only synthetic network addresses in the staged change. Diagnostics redaction and authenticated Atlas action coverage passed in regression. Model, root gateway identity, actual wiring and capture visibility still need authorized live acceptance.

## RC1 validation record

- 382 Python tests passed. The seven skips cover six screenshot-only tests and one assertion for Home Assistant versions newer than the test runtime. The mDNS regression used a dedicated loopback port.
- 63 frontend tests passed. Home Assistant 2026.2.3 completed first-scan, card, share and authenticated Atlas action checks on an isolated network. Chromium and WebKit passed Atlas view and search checks.
- The isolated instance rolled back to 2026.11.7 and upgraded again with the same configuration. The tracked fixture kept its entity ID. The Atlas state files used mode `0600`.
- A synthetic checkpoint with 513 devices and 4,000 evidence records stored about 1.42 MB. On the test host, the initial reconciliation took 32 ms. Median times were 10 ms for unchanged reconciliation, 43 ms for a redacted evidence page and 23 ms for a path query.
- Local security checks covered collector permissions and redirects, authentication and redaction, malformed inputs, bounded response sizes and secret scanning. The managed security diff scan could not resolve the development checkout, so no managed report is available.
