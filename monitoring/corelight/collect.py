#!/usr/bin/env python3
"""Read a bounded slice of Corelight operational logs and emit numeric telemetry."""

import argparse
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import gzip
from heapq import heappush, heapreplace
import io
import ipaddress
import json
import math
import os
import re
import select
import signal
import stat
import subprocess
import sys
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
REPORTER_TAIL_LIMIT = 1024 * 1024
SURICATA_TAIL_LIMIT = 512 * 1024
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
REPORTER_PATTERNS = {
    "yara_cleanup_timeouts": re.compile(r"^(?=.*\byara\b)(?=.*(?:cleanup|clean.up))(?=.*(?:timed out|timeout))", re.I),
    "syslog_send_errors": re.compile(r"^(?=.*\bsyslog\b)(?=.*(?:send|sending))(?=.*(?:error|fail|unable|could not))", re.I),
    "syslog_creation_errors": re.compile(r"^(?=.*\bsyslog\b)(?=.*(?:creat|construct|format))(?=.*(?:error|fail|unable|could not))", re.I),
    "export_reconnects": re.compile(r"^(?=.*\breconnect)(?=.*\b(?:syslog|export\w*))", re.I),
}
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
        self.publication_incomplete = set()
        self.expanded_left = POLL_EXPANDED_LIMIT
        self.compressed_left = POLL_COMPRESSED_LIMIT
        self.timed_out = False
        self.archive_at = {}
        self.tails = set()
        self.stream_expanded = defaultdict(int)
        self.stream_compressed = defaultdict(int)

    def remaining(self, stream, kind):
        total = getattr(self, kind + "_left")
        # One busy stream can use spare capacity within its allocation without starving the others.
        quota = {"expanded": 14, "compressed": 10}[kind] if stream == "suricata" else 4 if stream == "reporter" else 2
        return min(total, quota * 1024 * 1024 - getattr(self, "stream_" + kind)[stream])

    def consume(self, stream, kind, count):
        field = kind + "_left"
        setattr(self, field, max(0, getattr(self, field) - count))
        getattr(self, "stream_" + kind)[stream] += count

    def note(self, source, stream, reason, counter=None):
        key = f"{source}.{stream}.{reason}"
        self.details[key] = self.details.get(key, 0) + 1
        if counter:
            self.quality[counter] += 1
        if counter in ("limits", "read_errors"):
            self.incomplete.add(stream)
            if source in ("daily", "flat"):
                self.publication_incomplete.add(stream)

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


def snapshot_changed(file, before, count, requested):
    current = os.fstat(file.fileno())
    return count != requested or current.st_size < before.st_size or (
        current.st_size == before.st_size and current.st_ctime_ns != before.st_ctime_ns
    )


def inflate(file, info, limit, stream, location, report):
    source = location.source
    size = info.st_size
    if size > limit:
        report.note(source, stream, "compressed_bytes", "limits")
        return None
    if size > report.remaining(stream, "compressed"):
        reason = "poll_compressed_bytes" if size > report.compressed_left else "stream_compressed_bytes"
        report.note(source, stream, reason, "limits")
        return None
    # Use the fstat size as a snapshot boundary even when a writer is appending.
    payload = file.read(size)
    report.consume(stream, "compressed", len(payload))
    if snapshot_changed(file, info, len(payload), size):
        report.note(source, stream, "file_changed_during_read", "read_errors")
        return None
    output = bytearray()
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as zipped:
            while not report.expired(source, stream):
                available = report.remaining(stream, "expanded")
                chunk = zipped.read1(min(READ_CHUNK, limit - len(output) + 1, max(0, available) + 1))
                if not chunk:
                    return output
                if len(output) + len(chunk) > limit:
                    report.consume(stream, "expanded", len(chunk))
                    report.note(source, stream, "expanded_bytes", "limits")
                    return None
                if len(chunk) > available:
                    reason = "poll_expanded_bytes" if len(chunk) > report.expanded_left else "stream_expanded_bytes"
                    report.consume(stream, "expanded", len(chunk))
                    report.note(source, stream, reason, "limits")
                    return None
                report.consume(stream, "expanded", len(chunk))
                output.extend(chunk)
    except EOFError:
        # Current gzip writers may be mid-member. Keep decoded complete lines.
        # Rotated archives must have a completed gzip stream.
        if source == "current_gzip":
            report.note(source, stream, "gzip_incomplete")
            report.incomplete.add(stream)
            return output
        report.note(source, stream, "gzip_incomplete", "read_errors")
    except (gzip.BadGzipFile, zlib.error):
        report.note(source, stream, "gzip_invalid", "read_errors")
    return None


def read_records(location, stream, report, older_than=None):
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
            if older_than is not None and info.st_mtime < older_than:
                report.note(source, stream, "older_archive_metadata_only")
                return
            if location.compressed:
                limit = max(archive_limit, REPORTER_TAIL_LIMIT) if stream == "reporter" else archive_limit
                data = inflate(file, info, limit, stream, location, report)
                if data is None:
                    return
            else:
                limit = {"reporter": REPORTER_TAIL_LIMIT, "suricata": SURICATA_TAIL_LIMIT}.get(
                    stream, ACTIVE_LIMIT if source == "current_plain" else archive_limit)
                count = min(info.st_size, limit, max(0, report.remaining(stream, "expanded")))
                if count < min(info.st_size, limit):
                    reason = "poll_expanded_bytes" if min(info.st_size, limit) > report.expanded_left else "stream_expanded_bytes"
                    report.note(source, stream, reason, "limits")
                    if not count:
                        return
                start = info.st_size - count
                file.seek(start)
                data = file.read(count)
                report.consume(stream, "expanded", len(data))
                if snapshot_changed(file, info, len(data), count):
                    report.note(source, stream, "file_changed_during_read", "read_errors")
                    return
                if start and stream in ("reporter", "suricata"):
                    report.tails.add(location)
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
                candidate = (order, entry.name, LogFile(directory, entry.name, source, compressed))
                if len(candidates) < ARCHIVE_COUNT:
                    heappush(candidates, candidate)
                elif candidate[:2] > candidates[0][:2]:
                    heapreplace(candidates, candidate)
    except OSError:
        report.note(source, "all", "directory_read", "read_errors")
        return {}
    return {stream: sorted(entries, key=lambda entry: entry[:2], reverse=True) for stream, entries in newest.items()}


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
        self.reporter_events = {}
        self.reporter_conflicts = set()
        self.overflow = set()
        self.ambiguous = set()

    def ingest(self, stream, location):
        source = location.source
        first = last = None
        ordered = True
        cutoff = None
        if source == "flat" and stream in ("suricata", "reporter"):
            retained = self.rows.get(stream, {}).get("", {})
            window = FRESHNESS.get(stream, REPORTER_WINDOW)
            if retained and self.now - max(retained) <= window:
                if stream == "reporter":
                    cutoff = self.now - window
                elif len(retained) == 2 and all(entry.row is not None for entry in retained.values()):
                    cutoff = min(min(retained), self.now - window)
        for row, modified in read_records(location, stream, self.report, cutoff):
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
            if first is None:
                first = stamp
            if last is not None and stamp < last:
                ordered = False
            last = stamp
            if stream == "reporter":
                self.keep_reporter(row, stamp, source)
                # Multiple events with the same time are valid in Reporter. Track freshness separately.
                self.keep(stream, "", stamp, Observation({}, source, modified))
                continue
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
        if last is not None and source in ("daily", "flat"):
            self.report.archive_at[stream] = max(modified, self.report.archive_at.get(stream, 0))
        if location in self.report.tails:
            self.report.note(source, stream, "bounded_tail")
            if not ordered or first is None or first > self.now - FRESHNESS.get(stream, REPORTER_WINDOW):
                self.report.note(source, stream, "tail_coverage_incomplete", "limits")

    def keep_reporter(self, row, stamp, source):
        message, level = row.get("message"), row.get("level")
        if not isinstance(message, str) or len(message) > 2048 or age(self.now, stamp) > REPORTER_WINDOW:
            return
        kinds = frozenset(key for key, pattern in REPORTER_PATTERNS.items() if pattern.search(message))
        export_error = level == "Reporter::ERROR" and (
            bool(EXPORT.search(message)) or any(key.startswith("syslog_") for key in kinds)
        )
        ident = row.get("event_id")
        identifiable = isinstance(ident, str) and 0 < len(ident) <= 128
        if not identifiable and not (kinds or export_error):
            return
        origin = tuple(value[:128] if isinstance(value, str) else None for value in (row.get("peer"), row.get("location")))
        signature = (message, level if isinstance(level, str) else None)
        key = (stamp, origin, ident if identifiable else signature)
        previous = self.reporter_events.get(key)
        if previous is not None:
            if previous[0] != signature and key not in self.reporter_conflicts:
                self.reporter_conflicts.add(key)
                self.report.note(source, "reporter", "conflicting_event", "conflicts")
            return
        if len(self.reporter_events) >= 4096:
            if "reporter" not in self.report.incomplete:
                self.report.note(source, "reporter", "reporter_event_budget", "limits")
            return
        self.reporter_events[key] = signature, kinds, export_error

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


def publication_state(stream, report, now, started_at, interval):
    if not interval:
        return {"state": "unconfigured"}
    observed = report.archive_at.get(stream)
    if observed and observed > now + 30:
        return {"state": "clock_mismatch"}
    result = {"last_at": int(observed), "age_s": age(now, observed)} if observed else {}
    deadline = interval + max(60, interval // 4)
    if observed and now - observed <= deadline and observed >= started_at:
        state = "on_schedule"
    elif stream in report.publication_incomplete or "all" in report.publication_incomplete or report.timed_out:
        state = "inspection_incomplete"
    elif started_at and now - started_at <= deadline:
        state = "awaiting_first"
    else:
        state = "missed"
    return {**result, "state": state}


def collect(config, now=None, boot=None):
    if now is None:
        now = time.time()
        boot = boot_context()
    boot = boot or {}
    started_at = boot.get("started_at", 0)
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
    intervals = config.get("archive_interval_s", {})
    publication = {stream: publication_state(stream, report, now, started_at, intervals.get(stream)) for stream in STREAMS}
    for stream in STREAMS:
        rows = samples.get(stream)
        if not rows:
            if stream in samples.ambiguous:
                state = CONFLICT
            elif stream in report.incomplete or "all" in report.incomplete or report.timed_out:
                state = INCOMPLETE
            else:
                state = MISSING
            sources[stream] = {"state": state, "inspection": "incomplete" if state == INCOMPLETE else "complete"}
            continue
        stamp, observation = rows[0]
        sample_age = age(now, stamp)
        if observation.row is None or stream == "reporter" and any(key[0] >= started_at for key in samples.reporter_conflicts):
            state = CONFLICT
        elif stamp >= started_at and sample_age <= FRESHNESS.get(stream, REPORTER_WINDOW):
            state = FRESH
        else:
            state = DELAYED
        source = {"state": state, "event_at": int(stamp), "inspection": "incomplete" if
                  stream in report.incomplete or "all" in report.incomplete or report.timed_out else "complete"}
        if started_at:
            source["boot_epoch"] = "previous" if stamp < started_at else "current"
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
            metrics.update(stream_metrics(stream, now, [row for row in records if row[0] >= started_at]))
        elif state == DELAYED and sample_age <= HISTORICAL_WINDOW:
            values = stream_metrics(stream, stamp, records)
            historical[stream] = {"event_at": stamp, **values}
            if started_at:
                historical[stream]["boot_epoch"] = source["boot_epoch"]
    if config.get("read_throttling", False):
        thermal_metrics(metrics)
    reporter_state = sources["reporter"]["state"]
    reporter = {"state": reporter_state}
    if reporter_state == FRESH and "reporter" not in report.incomplete and "all" not in report.incomplete and not report.timed_out:
        floor = max(now - REPORTER_WINDOW, started_at)
        current = [(stamp, kinds, is_error) for (stamp, _origin, _identity), (_signature, kinds, is_error)
                   in samples.reporter_events.items() if stamp >= floor]
        errors = [stamp for stamp, _kinds, is_error in current if is_error]
        if errors:
            metrics["export_error_at"] = int(max(errors))
        for key in REPORTER_PATTERNS:
            count_in_window = sum(key in kinds for _stamp, kinds, _error in current)
            reporter[key] = count_in_window
            if not started_at or now - started_at >= REPORTER_WINDOW:
                reporter[key + "_per_min"] = round(count_in_window * 60 / REPORTER_WINDOW, 3)
    elif reporter_state == FRESH:
        reporter["state"] = INCOMPLETE
    return {
        "schema": 1, "metrics": metrics, "quality": report.quality, "sources": sources,
        "historical": historical, "diagnostics": report.details, "reporter": reporter, "publication": publication,
        "execution_ms": round(1000 * (time.monotonic() - report.started)),
    }


def read_small(path, limit=65536):
    with open(path, "rb") as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError("input limit")
    return data.decode("ascii", errors="replace")


def boot_context(proc="/proc"):
    try:
        identity = read_small(f"{proc}/sys/kernel/random/boot_id", 64).strip()
        if not re.fullmatch(r"[a-f0-9-]{36}", identity):
            return {}
        uptime = float(read_small(f"{proc}/uptime", 128).split()[0])
        boot_at = next(int(line.split()[1]) for line in read_small(f"{proc}/stat").splitlines()
                       if line.startswith("btime "))
        if math.isfinite(uptime) and uptime >= 0 and boot_at > 0:
            return {"id": identity, "uptime_s": int(uptime), "started_at": boot_at}
    except (OSError, ValueError, IndexError, StopIteration):
        pass
    return {}


def yara_inventory(directory, now, *, entry_cap=65536, deadline=None):
    """Inspect file metadata only. Reject symlinks, special files and other mounts."""
    report = {"state": "fresh", "files": 0, "allocated_b": 0, "older_than_day": 0}
    oldest = None
    seen = set()
    deadline = time.monotonic() + 0.6 if deadline is None else deadline

    def walk(fd, device, depth):
        nonlocal oldest, remaining
        with os.scandir(fd) as entries:
            for entry in entries:
                remaining -= 1
                if remaining < 0 or time.monotonic() >= deadline:
                    raise ValueError("directory_budget")
                try:
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        if depth >= 8:
                            raise ValueError("directory_depth")
                        if info.st_dev != device:
                            raise ValueError("mount_boundary")
                        child = os.open(entry.name, OPEN_DIR, dir_fd=fd)
                        try:
                            if os.fstat(child).st_dev != device:
                                raise ValueError("mount_boundary")
                            walk(child, device, depth + 1)
                        finally:
                            os.close(child)
                    elif stat.S_ISREG(info.st_mode):
                        if info.st_dev != device:
                            raise ValueError("mount_boundary")
                        report["files"] += 1
                        if info.st_ino not in seen:
                            report["allocated_b"] += info.st_blocks * 512
                            if info.st_nlink > 1:
                                seen.add(info.st_ino)
                        oldest = info.st_mtime if oldest is None else min(oldest, info.st_mtime)
                        report["older_than_day"] += int(now - info.st_mtime > 86400)
                except FileNotFoundError:
                    report.update(state="incomplete", reason="directory_changed")

    remaining = entry_cap
    try:
        root = os.open(directory, OPEN_DIR)
    except OSError:
        return {"state": "unavailable", "reason": "directory_open"}
    try:
        walk(root, os.fstat(root).st_dev, 0)
    except ValueError as error:
        report.update(state="incomplete", reason=str(error))
    except OSError:
        report.update(state="incomplete", reason="directory_access")
    finally:
        os.close(root)
    report["oldest_s"] = age(now, oldest) if oldest is not None else 0
    if report["state"] != "fresh":
        return {key: report[key] for key in ("state", "reason")}
    return report


TCP_STATES = {
    "01": "established", "02": "syn_sent", "03": "syn_received", "04": "fin_wait_1",
    "05": "fin_wait_2", "06": "time_wait", "07": "closed", "08": "close_wait",
    "09": "last_ack", "0A": "listen", "0B": "closing", "0C": "new_syn_received",
}


def tcp_inventory(destinations, broker_port, proc="/proc"):
    wanted = {}
    for name, endpoints in destinations.items():
        for address, port in endpoints:
            ip = ipaddress.ip_address(address)
            wanted[getattr(ip, "ipv4_mapped", None) or ip, port] = name
    exports = {name: {"connections": 0, "send_queue_b": 0, "receive_queue_b": 0, "close_wait_with_queue": 0,
                      **dict.fromkeys(TCP_STATES.values(), 0)}
               for name in destinations}
    listener = 0

    def endpoint(value):
        address, port = value.split(":")
        packed = bytes.fromhex(address)
        address = ipaddress.ip_address(b"".join(
            int.from_bytes(packed[i:i + 4], sys.byteorder).to_bytes(4, "big")
            for i in range(0, len(packed), 4)))
        return getattr(address, "ipv4_mapped", None) or address, int(port, 16)

    for suffix in ("", "6"):
        try:
            lines = read_small(f"{proc}/net/tcp{suffix}", 1024 * 1024).splitlines()
            for line in lines[1:]:
                _, local, remote, state, queues, *_ = line.split()
                if state == "0A":
                    listener |= int(endpoint(local)[1] == broker_port)
                elif (name := wanted.get(endpoint(remote))) is not None:
                    tx, rx = (int(queue, 16) for queue in queues.split(":"))
                    row = exports[name]
                    row["connections"] += 1
                    row["send_queue_b"] += tx
                    row["receive_queue_b"] += rx
                    if state in TCP_STATES:
                        row[TCP_STATES[state]] += 1
                    if state == "08" and (tx or rx):
                        row["close_wait_with_queue"] += 1
        except FileNotFoundError:
            if not suffix:
                return {"state": "unavailable", "reason": "socket_table"}
        except OSError:
            return {"state": "unavailable", "reason": "socket_table"}
        except ValueError:
            return {"state": "incomplete", "reason": "socket_table_limit_or_format"}
    return {"state": "fresh", "broker_listener": listener, "destinations": exports}


ROLES = ("manager", "worker", "logger", "proxy", "zeek_other", "suricata", "supervisor")


def process_sample(proc, supervisor, deadline, descriptors=True):
    rows = {}
    complete = True
    page = os.sysconf("SC_PAGE_SIZE")
    with os.scandir(proc) as entries:
        for index, entry in enumerate(entries):
            if index >= 8192 or time.monotonic() >= deadline:
                return rows, False
            if not entry.name.isdecimal():
                continue
            path = f"{proc}/{entry.name}"
            try:
                raw = read_small(f"{path}/stat", 4096)
                name, _, rest = raw.rpartition(")")
                name = name.split("(", 1)[1]
                fields = rest.split()
                if name == "zeek":
                    cmd = read_small(f"{path}/cmdline", 16384)
                    # Zeek cluster roles commonly appear in worker names and -i arguments.
                    role = next((key for key in ROLES[:4] if re.search(
                        rf"(?<![a-z]){key}(?:[-./0-9]|\x00|$)", cmd, re.I)), "zeek_other")
                elif name.casefold() in ("suricata", "suricata-main", "suricata-engine"):
                    role = "suricata"
                elif name in supervisor:
                    role = "supervisor"
                else:
                    continue
                rss = max(0, int(fields[21])) * page
                ticks = int(fields[11]) + int(fields[12])
                identity = entry.name, int(fields[19])
                sampled_at = time.monotonic()
            except (FileNotFoundError, ProcessLookupError):
                continue
            except (OSError, ValueError, IndexError):
                complete = False
                continue
            fds = None
            if descriptors:
                try:
                    with os.scandir(f"{path}/fd") as handles:
                        fds = 0
                        for _ in handles:
                            fds += 1
                            if fds > 16384 or time.monotonic() >= deadline:
                                raise ValueError("descriptor budget")
                except (OSError, ValueError):
                    fds = None
            rows[identity] = role, rss, ticks, fds, sampled_at
    return rows, complete


def process_resources(proc, supervisor):
    start = time.monotonic()
    deadline = start + 1.2
    try:
        before, first_complete = process_sample(proc, supervisor, deadline, descriptors=False)
        time.sleep(0.25)
        after, second_complete = process_sample(proc, supervisor, deadline)
    except OSError:
        return {"state": "unavailable"}
    groups = {}
    ticks_per_second = os.sysconf("SC_CLK_TCK")
    for role in ROLES:
        members = {pid: row for pid, row in after.items() if row[0] == role}
        if not members and (role != "supervisor" or not supervisor):
            continue
        group = {"processes": len(members), "rss_b": sum(row[1] for row in members.values())}
        if members and all(row[3] is not None for row in members.values()):
            group["fds"] = sum(row[3] for row in members.values())
        previous = {pid for pid, row in before.items() if row[0] == role}
        if members and first_complete and second_complete and previous == members.keys():
            samples = [(row[2] - before[pid][2], row[4] - before[pid][4]) for pid, row in members.items()]
            if all(delta >= 0 and elapsed >= 0.20 for delta, elapsed in samples):
                group["cpu_pct"] = round(100 * sum(delta / elapsed for delta, elapsed in samples) / ticks_per_second, 2)
        groups[role] = group
    complete = first_complete and second_complete and all(
        group["processes"] == 0 or "fds" in group and "cpu_pct" in group for group in groups.values())
    return {"state": "fresh" if complete else "incomplete", "roles": groups if second_complete else {}}


def bounded_command(argv, seconds=0.4, limit=65536):
    try:
        with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as process:
            try:
                data = b""
                deadline = time.monotonic() + seconds
                while len(data) <= limit:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                        return None
                    chunk = os.read(process.stdout.fileno(), min(4096, limit + 1 - len(data)))
                    if not chunk:
                        return data.decode("ascii", errors="replace") if process.wait(timeout=0.05) == 0 else None
                    data += chunk
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def ntpsec():
    report = bounded_command(["/usr/bin/ntpq", "-n", "-c", "rv 0", "-c", "apeers", "127.0.0.1"])
    if report is None:
        return {"state": "unavailable"}
    stratum = re.search(r"\bstratum=([0-9]+)", report)
    offset = re.search(r"\boffset=([+-]?[0-9]+(?:\.[0-9]+)?)", report)
    leap = re.search(r"\bleap=(00|01|10|11)\b", report)
    if not (stratum and offset and leap):
        return {"state": "incomplete"}
    value = int(stratum[1])
    result = {"state": "fresh", "stratum": value, "offset_ms": float(offset[1]),
              "synchronized": int(0 < value < 16 and leap[1] != "11")}
    for line in report.splitlines():
        if line.startswith(("*", "o")):
            fields = line[1:].split()
            # apeers adds an association ID before stratum.
            if len(fields) >= 10 and re.fullmatch(r"[0-7]{1,3}", fields[-4]):
                result.update(peer=fields[0][:64], reach=int(fields[-4], 8))
            break
    if result["synchronized"] and "reach" not in result:
        result["state"] = "incomplete"
    return result


def disk_fields(path):
    fields = [int(value) for value in read_small(path, 512).split()]
    return {key: fields[index] for key, index in (
        ("read_ops", 0), ("read_ms", 3), ("write_ops", 4), ("write_ms", 7), ("in_flight", 8), ("busy_ms", 9),
    )}


def system_resources(config, previous_disk=None, proc="/proc", sysfs="/sys"):
    values = {}
    keys = {"pswpin": "swap_pages_in", "pswpout": "swap_pages_out", "oom_kill": "oom_kills"}
    try:
        for line in read_small(f"{proc}/vmstat").splitlines():
            key, value, *_ = line.split()
            if (metric := keys.get(key)) and value.isdecimal():
                values[metric] = int(value)
    except (OSError, ValueError):
        pass
    values["state"] = "fresh" if len(values) == len(keys) else "incomplete" if values else "unavailable"
    for resource in ("io", "memory"):
        try:
            match = re.search(r"^some avg10=([0-9.]+)", read_small(f"{proc}/pressure/{resource}", 512), re.M)
            if match:
                values[f"{resource}_pressure_pct"] = float(match[1])
        except (OSError, ValueError):
            pass
    disk = config.get("disk")
    values["disk_state"] = "unconfigured"
    values["kernel_state"] = "unconfigured"
    if disk:
        try:
            fields = disk_fields(f"{sysfs}/class/block/{disk}/stat")
            values.update({f"disk_{key}": value for key, value in fields.items()})
            if previous_disk is not None:
                first, measured_at = previous_disk
                elapsed_ms = (time.monotonic() - measured_at) * 1000
                if elapsed_ms > 0 and fields["busy_ms"] >= first["busy_ms"]:
                    values["disk_utilization_pct"] = round(min(100, 100 * (fields["busy_ms"] - first["busy_ms"]) / elapsed_ms), 2)
                for direction in ("read", "write"):
                    ops, ticks = f"{direction}_ops", f"{direction}_ms"
                    if fields[ops] > first[ops] and fields[ticks] >= first[ticks]:
                        values[f"disk_{direction}_latency_ms"] = round((fields[ticks] - first[ticks]) / (fields[ops] - first[ops]), 3)
        except (OSError, ValueError, IndexError):
            values["disk_state"] = "unavailable"
        else:
            values["disk_state"] = "fresh"
    if config.get("kernel_journal"):
        # Require pre-existing scoped read permission. No privilege elevation.
        journal = bounded_command(["/usr/bin/journalctl", "--dmesg", "--boot", "--since=-15min",
                                   "-n", "1001", "--quiet", "-o", "cat", "--no-pager"])
        if journal is None or not journal.strip():
            values["kernel_state"] = "unavailable"
        elif len(journal.splitlines()) > 1000:
            values["kernel_state"] = "incomplete"
        else:
            values.update(kernel_state="fresh",
                          kernel_storage_errors=sum(bool(re.search(r"I/O error|EXT4-fs error|nvme.*timeout|mmc.*error", line, re.I))
                                                    for line in journal.splitlines()),
                          kernel_hardware_errors=sum(bool(re.search(r"hardware error|under-voltage|machine check|EDAC.*error", line, re.I))
                                                     for line in journal.splitlines()))
    return values


def yara_policy(config):
    expected = config.get("yara_enabled")
    if not config.get("read_yara_policy"):
        return expected, "operator_setting" if expected is not None else "unconfigured"
    try:
        fd = os.open("/etc/netorbit/corelight-yara-policy.zeek", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as policy:
            info = os.fstat(policy.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022:
                return None, "policy_unavailable"
            text = policy.read(4097)
    except OSError:
        return None, "policy_unavailable"
    if len(text) > 4096:
        return None, "policy_incomplete"
    matches = set(re.findall(rb"^\s*(?:redef\s+)?CorelightPackages::yara_enable\s*(?:=\s*)?([TF])\s*;?\s*(?:#[^\n]*)?$",
                             text, re.M))
    if len(matches) != 1:
        return None, "policy_incomplete"
    return matches == {b"T"}, "policy_projection"


def operations(config):
    now = time.time()
    boot = boot_context()
    boot["state"] = "fresh" if boot else "unavailable"
    tcp = tcp_inventory(config.get("export_destinations", {}), config.get("yara_broker_port", 51339))
    expected, policy_source = yara_policy(config)
    listener = tcp.get("broker_listener")
    yara = {"configured": {True: "enabled", False: "disabled", None: "unknown"}[expected],
            "configured_source": policy_source}
    if listener is not None and expected is not None:
        yara["broker_state"] = {
            (True, 1): "listening", (True, 0): "unexpectedly_unavailable",
            (False, 0): "expected_disabled", (False, 1): "unexpected_listener",
        }[expected, listener]
    else:
        yara["broker_state"] = "unavailable" if listener is None else "configuration_unknown"
    yara.update(yara_inventory(config["yara_temp_dir"], now) if config.get("yara_temp_dir")
                else {"state": "unconfigured"})
    previous_disk = None
    if disk := config.get("disk"):
        try:
            previous_disk = disk_fields(f"/sys/class/block/{disk}/stat"), time.monotonic()
        except (OSError, ValueError, IndexError):
            pass
    processes = process_resources("/proc", config.get("supervisor_processes", ()))
    system = system_resources(config, previous_disk)
    return {"schema": 1, "metrics": {}, "collected_at": int(now), "boot": boot, "tcp": tcp, "yara": yara,
            "processes": processes, "system": system,
            "ntp": ntpsec() if config.get("ntpsec") else {"state": "unconfigured"}}


def load_config(path):
    with open(path, "rb") as config_file:
        contents = config_file.read(4097)
    if len(contents) > 4096:
        raise ValueError("configuration exceeds size limit")
    data = json.loads(contents)
    if not isinstance(data, dict) or set(data) - {"active_dir", "archive_dir", "daily_archive_root", "zeek_peer", "read_throttling", "operations", "archive_interval_s"}:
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
    cadence = data.get("archive_interval_s", {})
    if not isinstance(cadence, dict) or set(cadence) - STREAMS.keys() or any(
        type(interval) is not int or not 300 <= interval <= 86400 for interval in cadence.values()
    ):
        raise ValueError("invalid archive publication interval")
    validate_operations(data.get("operations", {}))
    return data


def validate_operations(config):
    if not isinstance(config, dict) or set(config) - {
        "yara_enabled", "read_yara_policy", "yara_temp_dir", "yara_broker_port", "export_destinations",
        "supervisor_processes", "disk", "kernel_journal", "ntpsec",
    }:
        raise ValueError("invalid operations settings")
    for key in ("yara_enabled", "read_yara_policy", "kernel_journal", "ntpsec"):
        if key in config and type(config[key]) is not bool:
            raise ValueError("invalid operations flag")
    port = config.get("yara_broker_port", 51339)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("invalid Broker port")
    directory = config.get("yara_temp_dir")
    if directory is not None and (not isinstance(directory, str) or not directory.startswith("/")
                                  or len(directory) > 512 or "\x00" in directory or os.path.normpath(directory) in ("/", "//")):
        raise ValueError("invalid YARA directory")
    disk = config.get("disk")
    if disk is not None and (not isinstance(disk, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", disk)):
        raise ValueError("invalid block device")
    names = config.get("supervisor_processes", [])
    if not isinstance(names, list) or len(names) > 8 or any(
        not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", name) for name in names
    ):
        raise ValueError("invalid supervisor process name")
    destinations = config.get("export_destinations", {})
    if not isinstance(destinations, dict) or set(destinations) - {"utmstack", "humio"}:
        raise ValueError("invalid exporter destinations")
    seen = set()
    for endpoints in destinations.values():
        if not isinstance(endpoints, list) or not 1 <= len(endpoints) <= 8:
            raise ValueError("invalid exporter endpoint list")
        for endpoint in endpoints:
            if not isinstance(endpoint, list) or len(endpoint) != 2:
                raise ValueError("invalid exporter endpoint")
            address, port = endpoint
            if not isinstance(address, str) or "%" in address or type(port) is not int or not 1 <= port <= 65535:
                raise ValueError("invalid exporter address or port")
            ip = ipaddress.ip_address(address)
            pair = getattr(ip, "ipv4_mapped", None) or ip, port
            if pair in seen:
                raise ValueError("duplicate exporter endpoint")
            seen.add(pair)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="/etc/netorbit/corelight-monitor.json")
    parser.add_argument("--check-config", action="store_true")
    parser.add_argument("--operations", action="store_true")
    args = parser.parse_args()
    signal.alarm(4)
    try:
        config = load_config(args.config)
        if not args.check_config:
            result = operations(config.get("operations", {})) if args.operations else collect(config)
            print(json.dumps(result, allow_nan=False, separators=(",", ":")))
    except (ValueError, OSError, RecursionError):
        parser.exit(1, "Corelight collector configuration or collection failed\n")
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    main()
