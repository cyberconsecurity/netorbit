# Network Atlas 2026.12.0rc6

This is a release candidate for an isolated Home Assistant or an approved acceptance environment. It is not approved for production. Verify the files against `SHA256SUMS.txt` first.

## Install

1. Back up Home Assistant. Keep the RC5 `netorbit.zip`. Note the NetOrbit version, the entity IDs you rely on and one manually placed device.
2. Stop Home Assistant. Replace the contents of `custom_components/netorbit` with the files at the root of the RC6 ZIP. Leave everything else under `/config` alone, including `/config/netorbit/certs/`.
3. Start Home Assistant and reload the dashboard without the browser cache. The browser console shows version 2026.12.0rc6.
4. Check the same entity IDs, the manual placement and the saved layout.

RC6 does not change the Corelight collector or the Zabbix template. Keep the RC5 monitoring package.

A narrow dashboard column shows only part of a large diagram. Use **Fit diagram**, or put the card in a panel or full-width view.

## Roll back

Stop Home Assistant, put the RC5 files back in the same directory, and start it again. RC5 ignores the UTMStack option if you added one, and RC6 uses it again after a reinstall.

## Live acceptance

None of these have been checked against the real network yet:

1. **UniFi:** the healthy controller stays current while the offline entry shows as failed. Port names, uplinks, SSID, VLAN and radio values match the controller.
2. **Physical:** switch roles and cables match the verified records. Devices that cannot be identified are flagged. Set the switch's address or name in NetOrbit if it is still unresolved.
3. **Virtual:** each host lane matches the configured bridges, guests and VLANs.
4. **TAP/Monitoring:** copies and cables match the TAP records. An output with a copy but no cable says so. Delivery and ingestion are shown only where they were observed.
5. **Zabbix:** apply the [least-privilege role](SETUP.md#zabbix-role-for-netorbit), then check that history, events and maps recover. Map the unmatched hosts.
6. **Security:** add the [UTMStack connection](SETUP.md#utmstack-security-alerts), then compare one known alert with UTMStack.
7. **HTTPS:** every collector still connects with its configured certificate.

Capture coverage is established only at the verified capture interfaces. Do not read the diagrams as complete visibility of LAN, DMZ, inter-VM or wireless traffic.
