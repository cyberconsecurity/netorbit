#!/usr/bin/env python3
"""Read a bounded slice of Corelight operational logs and emit numeric telemetry."""

import argparse
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import gzip
import io
import json
import math
import os
import re
import select
import signal
import stat
import subprocess
import time
import zlib

STREAMS = {
    "zeek": "stats",
    "loss": "corelight_overall_capture_loss",
    "peer_loss": "capture_loss",
    "suricata": "suricata_stats",
    "bridge": "suricata_zeek_stats",
    "reporter": "reporter",
}
FRESHNESS = {"zeek": 720, "loss": 300, "peer_loss": 2100, "suricata": 90, "bridge": 300}
WANTS_PAIR = {"suricata"}
ACTIVE_LIMIT = 256 * 1024
SURICATA_ARCHIVE_LIMIT = 8 * 1024 * 1024
OTHER_ARCHIVE_LIMIT = 512 * 1024
LINE_LIMIT = 64 * 1024
DIRECTORY_LIMIT = 16384
DAILY_DIRECTORY_LIMIT = 4096
ARCHIVE_COUNT = 2
POLL_EXPANDED_LIMIT = 24 * 1024 * 1024
POLL_COMPRESSED_LIMIT = 16 * 1024 * 1024
READ_CHUNK = 64 * 1024
WORK_SECONDS = 3.1
HISTORICAL_WINDOW = 86400
SOURCE_CODES = {"current_gzip": 1, "current_plain": 2, "daily": 3, "flat": 4}
MISSING, FRESH, DELAYED, CONFLICT, INCOMPLETE = range(5)
REPORTER_WINDOW = 1800
MAX_PEERS = 16
WORKER = re.compile(r"(?:^|[./])worker(?:-[0-9]+)*(?:$|[./])", re.IGNORECASE)
EXPORT = re.compile(r"\bexport(?:er|ers|ing)?\b", re.IGNORECASE)
LOG_NAMES = "|".join(STREAMS.values())
ROTATED = re.compile(
    rf"(?P<name>{LOG_NAMES})-(?P<year>[0-9]{{2}}|[0-9]{{4}})-"
    r"(?P<clock>[0-9]{2}-[0-9]{2}_[0-9]{2}\.[0-9]{2}\.[0-9]{2})\.log(?P<gzip>\.gz)?"
)
DAILY = re.compile(
    rf"(?P<name>{LOG_NAMES})_(?P<day>[0-9]{{8}})_(?P<start>[0-9:]{{8}})-"
    r"(?P<end>[0-9:]{8})(?P<offset>[+-][0-9]{4})\.log\.gz"
)
STREAM_BY_NAME = {name: key for key, name in STREAMS.items()}
OPEN_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class CollectionReport:
    """Record bounded operational diagnostics using fixed source, stream and reason codes."""

    def __init__(self):
        self.started = time.monotonic()
        self.deadline = self.started + WORK_SECONDS
        self.quality = dict.fromkeys(("read_errors", "limits", "invalid_rows", "conflicts"), 0)
        self.details = {}
        self.incomplete = set()
        self.expanded_left = POLL_EXPANDED_LIMIT
        self.compressed_left = POLL_COMPRESSED_LIMIT
        self.timed_out = False

    def note(self, source, stream, reason, counter=None):
        key = f"{source}.{stream}.{reason}"
        self.details[key] = self.details.get(key, 0) + 1
        if counter:
            self.quality[counter] += 1
        if counter in ("limits", "read_errors"):
            self.incomplete.add(stream)

    def expired(self, source, stream):
        if not self.timed_out and time.monotonic() >= self.deadline:
            self.timed_out = True
            self.note(source, stream, "execution_budget", "limits")
        return self.timed_out


@dataclass(frozen=True)
class LogFile:
    directory: int
    name: str
    source: str
    compressed: bool


@dataclass(frozen=True)
class Observation:
    row: dict | None
    source: str
    modified: float

    def rank(self):
        return SOURCE_CODES[self.source], self.modified


def number(value):
    if type(value) is int and 0 <= value <= 2**64 - 1:
        return value
    if type(value) is float and math.isfinite(value) and 0 <= value <= 2**64 - 1:
        return value
    return None


def counter(value):
    return number(value) if type(value) is int else None


def timestamp(value):
    if isinstance(value, str) and len(value) <= 40:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.timestamp() if parsed.tzinfo is not None else None
        except (ValueError, OverflowError, OSError):
            return None
    return number(value)


def object_at(row, key):
    value = row.get(key)
    return value if isinstance(value, dict) else {}


def assign(target, key, value):
    if value is not None:
        target[key] = value


def percent(value):
    result = number(value)
    return result if result is not None and result <= 100 else None


def age(now, stamp):
    return max(0, int(now - stamp))


def inflate(file, size, limit, stream, location, report):
    source = location.source
    if size > limit:
        report.note(source, stream, "compressed_bytes", "limits")
        return None
    if size > report.compressed_left:
        report.note(source, stream, "poll_compressed_bytes", "limits")
        return None
    # Use the fstat size as a snapshot boundary even when a writer is appending.
    payload = file.read(size)
    report.compressed_left -= len(payload)
    output = bytearray()
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as zipped:
            while not report.expired(source, stream):
                chunk = zipped.read1(min(READ_CHUNK, limit - len(output) + 1, report.expanded_left + 1))
                if not chunk:
                    return output
                if len(output) + len(chunk) > limit:
                    report.expanded_left = max(0, report.expanded_left - len(chunk))
                    report.note(source, stream, "expanded_bytes", "limits")
                    return None
                if len(chunk) > report.expanded_left:
                    report.expanded_left = 0
                    report.note(source, stream, "poll_expanded_bytes", "limits")
                    return None
                report.expanded_left -= len(chunk)
                output.extend(chunk)
    except EOFError:
        # Current gzip writers may be mid-member. Keep decoded complete lines.
        # Rotated archives must have a completed gzip stream.
        if source == "current_gzip":
            report.note(source, stream, "gzip_incomplete")
            return output
        report.note(source, stream, "gzip_incomplete", "read_errors")
    except (gzip.BadGzipFile, zlib.error):
        report.note(source, stream, "gzip_invalid", "read_errors")
    return None


def read_records(location, stream, report):
    """Yield complete JSON lines from a bounded snapshot of a regular log."""
    source = location.source
    archive_limit = SURICATA_ARCHIVE_LIMIT if stream == "suricata" else OTHER_ARCHIVE_LIMIT
    try:
        fd = os.open(location.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=location.directory)
        with os.fdopen(fd, "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode):
                report.note(source, stream, "not_regular", "read_errors")
                return
            if info.st_size == 0:
                report.note(source, stream, "empty")
                return
            if location.compressed:
                data = inflate(file, info.st_size, archive_limit, stream, location, report)
                if data is None:
                    return
            else:
                limit = ACTIVE_LIMIT if source == "current_plain" else archive_limit
                count = min(info.st_size, limit)
                if count > report.expanded_left:
                    report.note(source, stream, "poll_expanded_bytes", "limits")
                    return
                start = info.st_size - count
                file.seek(start)
                data = file.read(count)
                report.expanded_left -= len(data)
                if start and data and os.pread(file.fileno(), 1, start - 1) != b"\n":
                    _, _, data = data.partition(b"\n")
            for index, line in enumerate(io.BytesIO(data)):
                if index % 32 == 0 and report.expired(source, stream):
                    return
                if line == b"\n" or not line.endswith(b"\n"):
                    continue
                if len(line) - 1 > LINE_LIMIT:
                    report.note(source, stream, "line_bytes", "limits")
                    continue
                try:
                    entry = json.loads(line)
                    if isinstance(entry, dict):
                        yield entry, info.st_mtime
                    else:
                        report.note(source, stream, "invalid_json", "invalid_rows")
                except (ValueError, UnicodeError, RecursionError):
                    report.note(source, stream, "invalid_json", "invalid_rows")
    except FileNotFoundError:
        # A current log can be absent or rotate before open.
        if source in ("daily", "flat"):
            report.note(source, stream, "rotation_race")
    except OSError:
        report.note(source, stream, "file_open_or_read", "read_errors")


def archive_order(filename, day):
    if day is None:
        match = ROTATED.fullmatch(filename)
        if not match:
            return None
        year = int(match["year"])
        year = year + 2000 if year < 100 else year
        return STREAM_BY_NAME[match["name"]], f"{year:04}-{match['clock']}", bool(match["gzip"])
    match = DAILY.fullmatch(filename)
    if not match or match["day"] != day.strftime("%Y%m%d"):
        return None
    try:
        start = datetime.fromisoformat(f"{day}T{match['start']}{match['offset']}")
        end = datetime.fromisoformat(f"{day}T{match['end']}{match['offset']}")
    except ValueError:
        return None
    if end < start:
        end += timedelta(days=1)
    return STREAM_BY_NAME[match["name"]], end.timestamp(), True


def archives(directory, report, day=None):
    source = "daily" if day is not None else "flat"
    limit = DAILY_DIRECTORY_LIMIT if day is not None else DIRECTORY_LIMIT
    newest = defaultdict(list)
    try:
        with os.scandir(directory) as listing:
            for index, entry in enumerate(listing):
                if index % 128 == 0 and report.expired(source, "all"):
                    return {}
                if index >= limit:
                    report.note(source, "all", "directory_entries", "limits")
                    return {}
                ordered = archive_order(entry.name, day)
                if ordered is None:
                    continue
                stream, order, compressed = ordered
                candidates = newest[stream]
                candidates.append((order, entry.name, LogFile(directory, entry.name, source, compressed)))
                candidates.sort(key=lambda entry: entry[:2], reverse=True)
                del candidates[ARCHIVE_COUNT:]
    except OSError:
        report.note(source, "all", "directory_read", "read_errors")
        return {}
    return newest


def discover_daily(root, stack, now, report):
    if root is None:
        return {}
    newest = defaultdict(list)
    today = datetime.fromtimestamp(now, timezone.utc).date()
    # Probe the UTC day, the adjacent future local-time day and two prior days.
    for days in (0, 1, -1, -2):
        day = today + timedelta(days=days)
        directory = open_directory(str(day), report, "daily", stack, dir_fd=root, optional=True)
        if directory is None:
            continue
        for stream, candidates in archives(directory, report, day).items():
            entries = newest[stream]
            entries.extend(candidates)
            entries.sort(key=lambda entry: entry[:2], reverse=True)
            del entries[ARCHIVE_COUNT:]
        if report.timed_out:
            break
    return newest


class Samples:
    """Keep the two newest distinct observations per stream and peer."""

    def __init__(self, now, peer, report):
        self.now = now
        self.peer = peer
        self.report = report
        self.rows = defaultdict(dict)
        self.latest_export_error = None
        self.overflow = set()
        self.ambiguous = set()

    def ingest(self, stream, location):
        source = location.source
        for row, modified in read_records(location, stream, self.report):
            if stream == "suricata":
                envelope = row.get("raw_mgmt")
                if not isinstance(envelope, str):
                    self.report.note(source, stream, "invalid_envelope", "invalid_rows")
                    continue
                try:
                    row = json.loads(envelope)
                except (ValueError, RecursionError):
                    self.report.note(source, stream, "invalid_envelope", "invalid_rows")
                    continue
                if not isinstance(row, dict) or row.get("event_type") != "stats":
                    continue
                if not isinstance(row.get("stats"), dict):
                    self.report.note(source, stream, "invalid_envelope", "invalid_rows")
                    continue
            clock_key = "timestamp" if stream == "suricata" else "ts"
            stamp = timestamp(row.pop(clock_key, None))
            if stamp is None or stamp > self.now + 30:
                self.report.note(source, stream, "invalid_event_time", "invalid_rows")
                continue
            if stream == "reporter":
                message = row.get("message")
                if (row.get("level") == "Reporter::ERROR" and isinstance(message, str)
                        and EXPORT.search(message) and age(self.now, stamp) <= REPORTER_WINDOW):
                    self.latest_export_error = max(self.latest_export_error or stamp, stamp)
            peer = ""
            if stream in ("zeek", "peer_loss"):
                peer = row.get("peer")
                if not isinstance(peer, str) or not peer or len(peer) > 128:
                    self.report.note(source, stream, "invalid_peer", "invalid_rows")
                    continue
                if self.peer:
                    if peer != self.peer:
                        continue
                elif stream == "zeek" and not (WORKER.search(peer) or "pkts_link" in row or "pkt_lag" in row):
                    continue
            self.keep(stream, peer, stamp, Observation(row, source, modified))

    def keep(self, stream, peer, stamp, entry):
        peers = self.rows[stream]
        if peer not in peers and len(peers) >= MAX_PEERS:
            if stream not in self.overflow:
                self.report.note(entry.source, stream, "peers", "limits")
            self.overflow.add(stream)
            return
        records = peers.setdefault(peer, {})
        if stamp in records:
            previous = records[stamp]
            if previous.row is not None and entry.row != previous.row:
                records[stamp] = Observation(None, previous.source, previous.modified)
                self.report.note(entry.source, stream, "conflicting_event", "conflicts")
            elif previous.row is not None and entry.rank() < previous.rank():
                records[stamp] = entry
        else:
            records[stamp] = entry
            if len(records) > 2:
                del records[min(records)]

    def get(self, stream):
        peers = self.rows[stream]
        if stream in self.overflow or not peers:
            return []
        newest = max(max(rows) for rows in peers.values())
        freshness = FRESHNESS.get(stream, REPORTER_WINDOW)
        # Relative to the newest event when delayed, so simultaneously reporting
        # workers still require a configured peer even if their archive is old.
        reference = min(self.now, newest)
        recent = [rows for rows in peers.values() if age(reference, max(rows)) <= freshness]
        if len(recent) > 1:
            self.ambiguous.add(stream)
            return []
        return sorted(recent[0].items(), reverse=True)


def zeek_metrics(row, metrics):
    drops = counter(row.get("pkts_dropped"))
    link = counter(row.get("pkts_link"))
    assign(metrics, "zeek_drop_packets", drops)
    assign(metrics, "zeek_link_packets", link)
    assign(metrics, "zeek_processed_packets", counter(row.get("pkts_proc")))
    assign(metrics, "zeek_packet_lag_s", number(row.get("pkt_lag")))
    if link and drops is not None and drops <= link:
        metrics["zeek_drop_percent"] = 100 * drops / link


def suricata_metrics(now, rows, metrics):
    stamp, row = rows[0]
    stats = object_at(row, "stats")
    current = object_at(stats, "capture")
    uptime = counter(stats.get("uptime"))
    assign(metrics, "suricata_uptime_s", uptime)
    engines = object_at(stats, "detect").get("engines")
    if isinstance(engines, list) and 0 < len(engines) <= 32 and all(isinstance(engine, dict) for engine in engines):
        for name in ("rules_loaded", "rules_failed", "rules_skipped"):
            values = [counter(engine.get(name)) for engine in engines]
            if all(value is not None for value in values):
                assign(metrics, "suricata_" + name, counter(sum(values)))
        reloads = [timestamp(engine.get("last_reload")) for engine in engines]
        if all(value is not None and 0 < value <= stamp + 1 for value in reloads):
            metrics["suricata_rules_reload_age_s"] = age(now, min(reloads))

    if len(rows) < 2 or rows[1][1] is None:
        return
    previous_stamp, previous_row = rows[1]
    elapsed = stamp - previous_stamp
    previous = object_at(previous_row, "stats")
    previous_uptime = counter(previous.get("uptime"))
    if (not 0 < elapsed <= 120 or uptime is None or previous_uptime is None
            or uptime < previous_uptime or abs(uptime - previous_uptime - elapsed) > 2):
        return
    before = object_at(previous, "capture")
    deltas = {}
    for key, suffix in (("kernel_packets", "packets_s"), ("kernel_drops", "drops_s"), ("errors", "errors_s")):
        old, new = counter(before.get(key)), counter(current.get(key))
        if old is not None and new is not None:
            if new < old:
                return
            deltas[suffix] = new - old
    for suffix, delta in deltas.items():
        metrics["suricata_" + suffix] = delta / elapsed
    if deltas.get("packets_s") and "drops_s" in deltas and deltas["drops_s"] <= deltas["packets_s"]:
        metrics["suricata_drop_percent"] = 100 * deltas["drops_s"] / deltas["packets_s"]


def thermal_metrics(metrics):
    try:
        with subprocess.Popen(
            ["/usr/bin/vcgencmd", "get_throttled"], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ) as process:
            # The firmware tool normally produces one short line. Bound its output,
            # elapsed time and lifetime even if a local wrapper misbehaves.
            try:
                output = b""
                deadline = time.monotonic() + 0.35
                while len(output) < 64:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                        return
                    chunk = os.read(process.stdout.fileno(), 64 - len(output))
                    if not chunk:
                        break
                    output += chunk
                if len(output) == 64 or process.wait(timeout=0.15):
                    return
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    except (OSError, subprocess.TimeoutExpired):
        return
    match = re.fullmatch(rb"throttled=0x([0-9a-fA-F]{1,8})\s*", output)
    if match:
        flags = int(match[1], 16)
        metrics["pi_throttled_flags"] = flags
        metrics["pi_throttle_now"] = int(bool(flags & 0xC))
        metrics["pi_throttle_since_boot"] = int(bool(flags & 0xC0000))
        metrics["pi_undervoltage_now"] = int(bool(flags & 1))


def open_directory(path, report, source, stack, dir_fd=None, optional=False):
    try:
        directory = os.open(path, OPEN_DIR, dir_fd=dir_fd)
    except FileNotFoundError:
        if not optional:
            report.note(source, "all", "directory_missing", "read_errors")
        return None
    except OSError:
        report.note(source, "all", "directory_open", "read_errors")
        return None
    stack.callback(os.close, directory)
    return directory


def stream_metrics(stream, now, rows):
    metrics = {}
    row = rows[0][1]
    if stream == "zeek":
        zeek_metrics(row, metrics)
    elif stream in ("loss", "peer_loss"):
        assign(metrics, stream + "_acks", counter(row.get("acks")))
        assign(metrics, stream + "_gaps", counter(row.get("gaps")))
        if counter(row.get("acks")):
            assign(metrics, stream + "_percent", percent(row.get("percent_lost")))
    elif stream == "suricata":
        suricata_metrics(now, rows, metrics)
    elif stream == "bridge":
        alerts = counter(row.get("raised_alerts"))
        assign(metrics, "bridge_alerts", alerts)
        if alerts:
            assign(metrics, "bridge_unmatched_percent", percent(row.get("unmatched_percentage")))
    return metrics


def collect(config, now=None):
    now = time.time() if now is None else now
    report = CollectionReport()
    samples = Samples(now, config.get("zeek_peer"), report)
    with ExitStack() as stack:
        active = open_directory(config["active_dir"], report, "current", stack)
        if active is not None:
            for source, compressed in (("current_plain", False), ("current_gzip", True)):
                for stream, basename in STREAMS.items():
                    if report.expired(source, stream):
                        break
                    name = basename + (".log.gz" if compressed else ".log")
                    samples.ingest(stream, LogFile(active, name, source, compressed))

        daily = {}
        flat = {}
        if config.get("daily_archive_root") and not report.timed_out:
            root = open_directory(config["daily_archive_root"], report, "daily", stack)
            daily = discover_daily(root, stack, now, report)
        # Read the newest candidate from each family/stream before second candidates.
        for index in range(ARCHIVE_COUNT):
            for source in ("daily", "flat"):
                if report.expired(source, "all"):
                    break
                if source == "flat" and index == 0:
                    archive = open_directory(config["archive_dir"], report, "flat", stack)
                    if archive is not None:
                        flat = archives(archive, report)
                candidates = daily if source == "daily" else flat
                for stream in STREAMS:
                    if report.expired(source, stream):
                        break
                    choices = candidates.get(stream, ())
                    if index < len(choices):
                        samples.ingest(stream, choices[index][2])

    metrics, sources, historical = {}, {}, {}
    for stream in STREAMS:
        rows = samples.get(stream)
        if not rows:
            if stream in samples.ambiguous:
                state = CONFLICT
            elif stream in report.incomplete or "all" in report.incomplete or report.timed_out:
                state = INCOMPLETE
            else:
                state = MISSING
            sources[stream] = {"state": state}
            continue
        stamp, observation = rows[0]
        sample_age = age(now, stamp)
        if observation.row is None:
            state = CONFLICT
        elif sample_age <= FRESHNESS.get(stream, REPORTER_WINDOW):
            state = FRESH
        else:
            state = DELAYED
        source = {"state": state, "event_at": int(stamp)}
        if state != CONFLICT:
            source["location"] = SOURCE_CODES[observation.source]
            if observation.source in ("daily", "flat") and stamp <= observation.modified <= now + 30:
                source["publication_delay_s"] = int(observation.modified - stamp)
        sources[stream] = source
        if stream == "reporter":
            continue
        metrics[stream + "_sample_age_s"] = sample_age
        records = [(event_at, candidate.row) for event_at, candidate in rows]
        if state == FRESH:
            metrics.update(stream_metrics(stream, now, records))
        elif state == DELAYED and sample_age <= HISTORICAL_WINDOW:
            values = stream_metrics(stream, stamp, records)
            historical[stream] = {"event_at": stamp, **values}
    if samples.latest_export_error is not None and sources["reporter"]["state"] != CONFLICT:
        metrics["export_error_at"] = int(samples.latest_export_error)
    if config.get("read_throttling", False):
        thermal_metrics(metrics)
    return {
        "schema": 1, "metrics": metrics, "quality": report.quality, "sources": sources,
        "historical": historical, "diagnostics": report.details,
        "execution_ms": round(1000 * (time.monotonic() - report.started)),
    }


def load_config(path):
    with open(path, "rb") as config_file:
        contents = config_file.read(4097)
    if len(contents) > 4096:
        raise ValueError("configuration exceeds size limit")
    data = json.loads(contents)
    if not isinstance(data, dict) or set(data) - {"active_dir", "archive_dir", "daily_archive_root", "zeek_peer", "read_throttling"}:
        raise ValueError("invalid settings")
    for key in ("active_dir", "archive_dir", "daily_archive_root"):
        path = data.get(key)
        if key == "daily_archive_root" and path is None:
            continue
        if not isinstance(path, str) or not path.startswith("/") or len(path) > 512 or "\x00" in path:
            raise ValueError("expected an absolute log directory")
    peer = data.get("zeek_peer")
    if peer is not None and (not isinstance(peer, str) or not 0 < len(peer) <= 128):
        raise ValueError("invalid peer selector")
    if type(data.get("read_throttling", False)) is not bool:
        raise ValueError("invalid throttling setting")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="/etc/netorbit/corelight-monitor.json")
    parser.add_argument("--check-config", action="store_true")
    args = parser.parse_args()
    signal.alarm(4)
    try:
        config = load_config(args.config)
        if not args.check_config:
            print(json.dumps(collect(config), allow_nan=False, separators=(",", ":")))
    except (ValueError, OSError, RecursionError):
        parser.exit(1, "Corelight collector configuration or collection failed\n")
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    main()
