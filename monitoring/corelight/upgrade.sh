#!/bin/sh
set -eu

fail() { printf '%s\n' "$1" >&2; exit 1; }
if [ "$(id -u)" -ne 0 ]; then
    fail 'Run as root. Use ./upgrade.sh apply [daily-archive-root] or ./upgrade.sh restore backup-directory.'
fi
case "${1:-}" in
    apply) [ "$#" -le 2 ] || fail 'Use ./upgrade.sh apply [daily-archive-root].' ;;
    restore) [ "$#" -eq 2 ] || fail 'Use ./upgrade.sh restore backup-directory.' ;;
    *) fail 'Use ./upgrade.sh apply [daily-archive-root] or ./upgrade.sh restore backup-directory.' ;;
esac

operation=$1
package=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
settings=/etc/netorbit
collector=/usr/local/libexec/netorbit/corelight-collect.py
config=$settings/corelight-monitor.json
manifest=$settings/corelight-monitor.install
agent_include=/etc/zabbix/zabbix_agent2.d/netorbit-corelight.conf
agent_config=/etc/zabbix/zabbix_agent2.conf
lock=$settings/.corelight-upgrade.lock

secure() {
    [ ! -L "$1" ] && [ "$(find "$1" -maxdepth 0 -uid 0 ! -perm /022 -print)" = "$1" ]
}
fingerprint() { sha256sum -- "$collector" "$agent_include"; }
put() {
    stage=$(mktemp "$(dirname -- "$2")/.netorbit-corelight.XXXXXX")
    cp --preserve=mode,ownership -- "$1" "$stage" || return
    mv -fT -- "$stage" "$2" || return
    stage=
}
smoke() {
    zabbix_agent2 -T -c "$agent_config" || return 1
    sample=$(runuser -u zabbix -- zabbix_agent2 -c "$agent_config" -t corelight.stats) || return 1
    case "$sample" in
        *'{"schema":1,"metrics":'*) ;;
        *) return 1 ;;
    esac
    if [ "$operation" = apply ]; then
        case "$sample" in
            *'"sources":'*) ;;
            *) return 1 ;;
        esac
        sample=$(runuser -u zabbix -- zabbix_agent2 -c "$agent_config" -t corelight.operations) || return 1
        case "$sample" in
            *'"collected_at":'*'"boot":'*) ;;
            *) return 1 ;;
        esac
        sample=$(runuser -u zabbix -- zabbix_agent2 -c "$agent_config" -t 'corelight.storage.filesystem["/",used]') || return 1
        printf '%s\n' "$sample" | grep -Eq '\[[a-z]\|[0-9]+\]$' || return 1
    fi
}

for directory in "$settings" "$(dirname -- "$collector")" "$(dirname -- "$agent_include")"; do
    if [ ! -d "$directory" ] || ! secure "$directory"; then
        fail "Unsafe package directory: $directory"
    fi
done
for target in "$collector" "$config" "$manifest" "$agent_include"; do
    if [ ! -f "$target" ] || ! secure "$target"; then
        fail "Missing or unsafe package file: $target"
    fi
done
mkdir -m 0700 "$lock" || fail 'The upgrade lock is held. Verify any interrupted upgrade before clearing it.'

stage=
backup=
changed=0
cleanup() {
    result=$?
    trap - EXIT
    if [ -n "$stage" ]; then rm -f -- "$stage"; fi
    if [ "$result" -ne 0 ] && [ "$changed" -eq 1 ]; then
        if restore_files "$backup" "$operation"; then
            printf '%s\n' "Original files restored from $backup." >&2
        else
            printf '%s\n' "Automatic recovery was incomplete. Verified backup: $backup." >&2
        fi
    fi
    rmdir -- "$lock"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

restore_files() {
    # Restore the configuration first when reverting to the legacy executable.
    if [ "$2" = restore ]; then
        put "$1/collector" "$collector" && put "$1/config" "$config" || return 1
    else
        put "$1/config" "$config" && put "$1/collector" "$collector" || return 1
    fi
    if [ -f "$1/include" ]; then
        put "$1/include" "$agent_include" || return 1
    fi
    put "$1/manifest" "$manifest"
}

[ "$(stat -c '%u:%a' -- "$manifest")" = 0:600 ] &&
    [ "$(fingerprint)" = "$(cat -- "$manifest")" ] ||
        fail 'Installed collector or Agent 2 include does not match its installation manifest.'

backup=$(mktemp -d "$settings/corelight-upgrade.XXXXXX")
cp --preserve=mode,ownership -- "$collector" "$backup/collector"
cp --preserve=mode,ownership -- "$config" "$backup/config"
cp --preserve=mode,ownership -- "$manifest" "$backup/manifest"
cp --preserve=mode,ownership -- "$agent_include" "$backup/include"
(cd -- "$backup" && sha256sum collector config manifest include > SHA256SUMS)

case "$operation" in
    apply)
        (cd -- "$package" && sha256sum --strict -c SHA256SUMS)
        desired=$backup/new-config
        cp --preserve=mode,ownership -- "$backup/config" "$desired"
        if [ "$#" -eq 2 ]; then
            /usr/bin/python3 -I -B - "$desired" "$2" <<'PY'
import json
from pathlib import Path
import sys

path = Path(sys.argv[1])
root = sys.argv[2]
with path.open("rb") as file:
    original = file.read(4097)
if len(original) > 4096:
    raise SystemExit("Local collector settings exceed the size limit.")
data = json.loads(original)
if not isinstance(data, dict):
    raise SystemExit("Local collector settings are not a JSON object.")
if data.get("daily_archive_root") not in (None, root):
    raise SystemExit("The daily archive root differs from the installed setting.")
if data.get("daily_archive_root") != root:
    data["daily_archive_root"] = root
    path.write_text(json.dumps(data, indent=2) + "\n")
PY
        fi
        /usr/bin/python3 -I -B "$package/collect.py" --config "$desired" --check-config
        changed=1
        # The maintenance collector accepts the old configuration during the swap.
        mv_source=$backup/new-collector
        install -m 0755 -o root -g root -- "$package/collect.py" "$mv_source"
        put "$mv_source" "$collector"
        put "$desired" "$config"
        install -m 0644 -o root -g root -- "$package/zabbix_agent2.conf" "$backup/new-include"
        put "$backup/new-include" "$agent_include"
        fingerprint > "$backup/new-manifest"
        chmod 0600 "$backup/new-manifest"
        put "$backup/new-manifest" "$manifest"
        ;;
    restore)
        source=$2
        case "$(basename -- "$source")" in
            corelight-upgrade.*) ;;
            *) fail 'Select an upgrade backup made by this script.' ;;
        esac
        [ "$(dirname -- "$source")" = "$settings" ] && [ -d "$source" ] &&
            secure "$source" && [ "$(stat -c '%a' -- "$source")" = 700 ] ||
                fail 'Select a root-only backup under /etc/netorbit.'
        for entry in collector config manifest SHA256SUMS; do
            if [ ! -f "$source/$entry" ] || ! secure "$source/$entry"; then
                fail 'Unsafe upgrade backup file.'
            fi
        done
        if [ -e "$source/include" ] || [ -L "$source/include" ]; then
            [ -f "$source/include" ] && secure "$source/include" &&
                grep -Eq '^[0-9a-f]{64}  include$' "$source/SHA256SUMS" ||
                fail 'Unsafe or unverified Agent 2 include backup.'
        fi
        (cd -- "$source" && sha256sum --strict -c SHA256SUMS)
        if [ ! -e "$source/include" ]; then
            # Legacy backups held the original, unchanged single-parameter include.
            legacy_include='UserParameter=corelight.stats,/usr/bin/python3 -I -B /usr/local/libexec/netorbit/corelight-collect.py'
            expected=$(sed -n '2s/ .*//p' "$source/manifest")
            actual=$(printf '%s\n' "$legacy_include" | sha256sum)
            [ "$expected" = "${actual%% *}" ] || fail 'Legacy include fingerprint is unknown.'
            legacy=$(mktemp -d "$backup/legacy.XXXXXX")
            cp --preserve=mode,ownership -- "$source/collector" "$source/config" "$source/manifest" "$legacy/"
            printf '%s\n' "$legacy_include" > "$legacy/include"
            chmod 0644 "$legacy/include"
            source=$legacy
        fi
        /usr/bin/python3 -I -B "$source/collector" --config "$source/config" --check-config
        changed=1
        restore_files "$source" apply
        [ "$(fingerprint)" = "$(cat -- "$manifest")" ] ||
            fail 'Backup fingerprint does not match the current Agent 2 include.'
        ;;
esac

smoke || fail 'Agent 2 failed to evaluate the collector under its service identity.'
changed=0
rm -f -- "$backup/new-config" "$backup/new-collector" "$backup/new-manifest" "$backup/new-include"
printf '%s\n' "Collector $operation verified. Previous files: $backup"
