# Network Atlas 2026.12.0rc5

Use the release candidate in an isolated Home Assistant or an approved acceptance environment. Verify the files against `SHA256SUMS.txt`. The packages are staged locally and require separate authorization for production publication and deployment.

## Home Assistant installation and rollback

1. Back up Home Assistant and retain the known-good RC4.post1 `netorbit.zip`. Record the current NetOrbit version, config entry and a representative manually placed entity.
2. Stop Home Assistant, replace the contents of `custom_components/netorbit` with the files at the root of the RC5 ZIP, then restart and refresh the dashboard. Preserve the configuration, storage and dashboard files under `/config`. Existing Proxmox and Zabbix PEM trust paths stay under `/config/netorbit/certs/`.
3. Verify the version, Overview counters, manual placement and all saved layout modes. Check the Virtual and TAP diagrams, select a relationship in the diagram and in the details list, and verify matching selection. Check the Performance and Security overlays and collector status. Retain the usual scoped, read-only collector credentials.
4. To roll back, stop Home Assistant and replace the same integration directory with the RC4.post1 ZIP. Restart and refresh the dashboard. Verify the existing entry, entity IDs, placement and HTTPS trust. Repeat step 2 to reinstall RC5. If you added an RC5-specific configuration change during acceptance, use the recorded pre-upgrade options for a strict rollback.

## Corelight and Zabbix 8.0

The monitoring archive includes configuration examples, package checksums and the template and Agent 2 upgrade and rollback procedures. It preserves template and item UUIDs for existing Zabbix series. Back up the database and export the current template before import. Use the dedicated storage alias with the verified mount and confirm history readiness before enabling storage alerts. Keep optional receiver alarms off until indexed receipt timestamps are verified. [Corelight package guide](../monitoring/corelight/README.md#upgrade-and-rollback)

## Collection and live acceptance

- Zabbix requires token access to the relevant hosts and read methods. The collector paginates large inventories, rotates selected one-hour numeric histories, reads trigger events within 24 hours, and links to visible Zabbix maps. Item, event and graph caps surface in the relevant view. Security classification uses explicit Zabbix tags and contradictory topology evidence. Review the actual tag mappings, multi-host triggers, interface aliases and TLS trust in the acceptance environment. [Zabbix 8.0 API](https://www.zabbix.com/documentation/8.0/en/manual/api)
- Verify bridge and NIC identity, VLAN membership and physical cabling on the installed Proxmox hosts. Atlas uses reported runtime fields and uniquely matched Zabbix metrics when available. Unresolved ports or membership remain visible.
- Verify Garland port roles, replication configurations and each monitor direction. A configured capture path, interface activity, a packet-delivery observation and receiver ingestion are independently recorded. The observed direction does not establish complete bidirectional coverage.
- Check device and port timestamps, interface names, PoE state and area using the existing Home Assistant UniFi cache. Firmware or cache versions can omit port fields.
- On the approved Corelight acceptance host, confirm the mount, YARA policy projection and directory access, reporter message shapes, kernel and process access, and NTPsec peer data. Keep the scheduled reboot unchanged and check data continuity across several cycles. Confirm indexed sensor and source fields and timestamp semantics in UTMStack and LogScale before enabling required-exporter alarms.
