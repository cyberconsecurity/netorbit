#!/bin/sh
set -eu

if [ "$#" -ne 1 ] || [ "$(id -u)" -ne 0 ]; then
    printf '%s\n' 'Usage as root: ./install.sh /path/to/local-collector.json' >&2
    exit 1
fi

package=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
collector=/usr/local/libexec/netorbit/corelight-collect.py
config=/etc/netorbit/corelight-monitor.json
manifest=/etc/netorbit/corelight-monitor.install
agent_include=/etc/zabbix/zabbix_agent2.d/netorbit-corelight.conf
agent_config=/etc/zabbix/zabbix_agent2.conf

fail() { printf '%s\n' "$1" >&2; exit 1; }
safe_directory() {
    [ -d "$1" ] && [ ! -L "$1" ] &&
        [ "$(find "$1" -maxdepth 0 -uid 0 ! -perm /022 -print)" = "$1" ]
}
publish() {
    stage=$(mktemp "$(dirname -- "$2")/.netorbit-corelight.XXXXXX")
    install -m "$3" -o root -g "$4" -- "$1" "$stage"
    if ! ln -T -- "$stage" "$2"; then
        fail 'A target appeared during installation. Existing files were preserved.'
    fi
    installed="$installed $2"
    rm -f -- "$stage"
    stage=
}

version=$(zabbix_agent2 -V)
case "$version" in
    *' (Zabbix) 8.0.'*) ;;
    *) fail 'Zabbix Agent 2 8.0 is required.' ;;
esac
id zabbix >/dev/null
/usr/bin/python3 -I -B "$package/collect.py" --config "$1" --check-config
if [ ! -f "$agent_config" ] || ! safe_directory "$(dirname -- "$agent_include")"; then
    fail 'The standard Agent 2 configuration and include directory are required.'
fi
for target in "$collector" "$config" "$agent_include" "$manifest"; do
    if [ -e "$target" ] || [ -L "$target" ]; then
        fail "Existing package target: $target"
    fi
done
for directory in "$(dirname -- "$collector")" "$(dirname -- "$config")"; do
    if [ ! -e "$directory" ] && [ ! -L "$directory" ]; then
        install -d -m 0755 -o root -g root -- "$directory"
    fi
    safe_directory "$directory" || fail "Unsafe package directory: $directory"
done

stage=
manifest_tmp=
installed=
complete=0
cleanup() {
    if [ -n "$stage" ]; then rm -f -- "$stage"; fi
    if [ -n "$manifest_tmp" ]; then rm -f -- "$manifest_tmp"; fi
    if [ "$complete" -eq 0 ]; then
        # All recorded paths are fixed package filenames and contain no whitespace.
        for target in $installed; do rm -f -- "$target"; done
    fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
publish "$package/collect.py" "$collector" 0755 root
publish "$1" "$config" 0640 zabbix
publish "$package/zabbix_agent2.conf" "$agent_include" 0644 root
zabbix_agent2 -T -c "$agent_config"
sample=$(runuser -u zabbix -- zabbix_agent2 -c "$agent_config" -t corelight.stats) ||
    fail 'Agent 2 could not evaluate the collector as zabbix.'
case "$sample" in
    *'{"schema":1,"metrics":'*) ;;
    *) fail 'Agent 2 did not return a collector envelope. Check Include and item allow/deny rules.' ;;
esac

sample=$(runuser -u zabbix -- zabbix_agent2 -c "$agent_config" -t corelight.operations) ||
    fail 'Agent 2 could not evaluate operational telemetry as zabbix.'
case "$sample" in
    *'"collected_at":'*'"boot":'*) ;;
    *) fail 'Agent 2 did not return an operational telemetry envelope.' ;;
esac
sample=$(runuser -u zabbix -- zabbix_agent2 -c "$agent_config" -t 'corelight.storage.filesystem["/",used]') ||
    fail 'Agent 2 could not evaluate the dedicated filesystem alias.'
printf '%s\n' "$sample" | grep -Eq '\[[a-z]\|[0-9]+\]$' ||
    fail 'Agent 2 did not return numeric filesystem usage.'

manifest_tmp=$(mktemp "$(dirname -- "$manifest")/.netorbit-corelight.XXXXXX")
sha256sum -- "$collector" "$agent_include" > "$manifest_tmp"
publish "$manifest_tmp" "$manifest" 0600 root
complete=1
printf '%s\n' 'Installed and validated. Reload Agent 2 during the approved change window.'
