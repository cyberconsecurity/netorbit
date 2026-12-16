#!/bin/sh
set -eu

if [ "$#" -ne 0 ] || [ "$(id -u)" -ne 0 ]; then
    printf '%s\n' 'Usage as root: ./rollback.sh' >&2
    exit 1
fi
collector=/usr/local/libexec/netorbit/corelight-collect.py
config=/etc/netorbit/corelight-monitor.json
manifest=/etc/netorbit/corelight-monitor.install
agent_include=/etc/zabbix/zabbix_agent2.d/netorbit-corelight.conf

for target in "$collector" "$config" "$agent_include" "$manifest"; do
    [ -f "$target" ] && [ ! -L "$target" ] || {
        printf '%s\n' "Missing or unsafe package file: $target" >&2
        exit 1
    }
done
if [ "$(stat -c '%u:%a' -- "$manifest")" != 0:600 ] ||
    [ "$(sha256sum -- "$collector" "$agent_include")" != "$(cat -- "$manifest")" ]; then
    printf '%s\n' 'Package code or include changed. Review the files before manual rollback.' >&2
    exit 1
fi
backup=$(mktemp /etc/netorbit/corelight-monitor.rollback.XXXXXX)
if ! cat -- "$config" > "$backup"; then
    rm -f -- "$backup"
    exit 1
fi
rm -- "$agent_include" "$collector" "$config" "$manifest"
printf '%s\n' "Removed package files. Local settings saved as $backup. Reload Agent 2 during the approved change window."
