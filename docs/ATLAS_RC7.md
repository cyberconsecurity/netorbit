# Network Atlas 2026.12.0rc7

## Home Assistant

1. Verify the release checksums. Keep the RC6 ZIP and back up Home Assistant, including its configuration and dashboard storage.
2. Stop Home Assistant. Extract `netorbit.zip` into `custom_components/netorbit/`, replacing the RC6 integration files. Keep the rest of the configuration directory, including `netorbit/certs/`.
3. Start Home Assistant and reload the dashboard with the browser cache cleared. Confirm version `2026.12.0rc7`, your existing entity IDs, a manual placement and the saved layout.

To roll back, repeat the file replacement with RC6 and restart Home Assistant. Keep the configuration when reinstalling RC7.

## Corelight and Zabbix 8.0

1. Verify and extract the monitoring archive. Export the installed Zabbix template and record host overrides and any manually adjusted checks. Follow the [package upgrade instructions](../monitoring/corelight/README.md#upgrade-and-rollback).
2. Apply the in-place collector upgrade through the approved administrator procedure and retain the backup directory it prints. Preserve the local collector settings. Set `archive_interval_s` only for streams with a verified publication schedule.
3. Import `template.yaml` with **Create missing** and **Update existing** enabled and **Delete missing** disabled. Keep the existing template linked to the sensor. RC7 adds `corelight.publication.*` dependent items and six missed-publication triggers. Existing keys, storage formulas and UUIDs stay stable.
4. Check collector execution, active-agent values, storage history, boot identity and the configured streams' publication status. Receiver verification still uses read-only probes and the existing optional trapper items.

For rollback, restore the collector from its backup, then reimport the saved template with **Update existing** enabled and **Delete missing** disabled. Disable the RC7 publication items and triggers left in place to preserve their history. Re-enable those entries when reinstalling RC7.

## Production acceptance required

- Compare device and port identities, multiple capture destinations, bridge membership and wireless uplinks against verified inventory. Coverage applies to the observed directions and capture points.
- Verify Zabbix roles and HTTPS trust, and check the available FortiGate policy metadata and UTMStack alert fields. The Logical graph shows configured interface relationships and incomplete routes. It has no packet-specific firewall evaluation.
- Verify the Pi's archive cadence and resource overhead across its scheduled reboots, plus receiver ingest timestamps, sensor identity and stream fields. Archive age uses file modification time, which can change when a file is copied or touched.

UTMStack collection covers up to 200 alerts per 24-hour poll. Zabbix and graph caps are reported in the relevant views.
