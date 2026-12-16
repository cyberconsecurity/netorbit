#!/usr/bin/env python3
"""Read a bounded slice of Corelight operational logs and emit numeric telemetry."""

import argparse
from collections import defaultdict
from datetime import datetime
import gzip
import heapq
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
ARCHIVE_COUNT = 2
REPORTER_WINDOW = 1800
MAX_PEERS = 16
WORKER = re.compile(r"(?:^|[./])worker(?:-[0-9]+)*(?:$|[./])", re.IGNORECASE)
EXPORT = re.compile(r"\bexport(?:er|ers|ing)?\b", re.IGNORECASE)
ROTATED = re.compile(
    r"(" + "|".join(STREAMS.values()) + r")-(\d{2}|\d{4})-(\d{2}-\d{2}_\d{2}\.\d{2}\.\d{2})\.log(\.gz)?"
)
STREAM_BY_NAME = {name: key for key, name in STREAMS.items()}
OPEN_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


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


def read_records(directory, filename, quality, compressed=False, archive_limit=None):
    """Only regular files in the selected directory are eligible for reading."""
    try:
        fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode):
                quality["read_errors"] += 1
                return
            if compressed:
                if info.st_size > archive_limit:
                    quality["limits"] += 1
                    return
                with gzip.GzipFile(fileobj=file) as zipped:
                    data = zipped.read(archive_limit + 1)
                if len(data) > archive_limit:
                    quality["limits"] += 1
                    return
            else:
                limit = archive_limit or ACTIVE_LIMIT
                start = max(0, info.st_size - limit)
                file.seek(start)
                data = file.read(limit)
                if start:
                    # Drop the first fragment unless the preceding byte was a newline.
                    if data and os.pread(file.fileno(), 1, start - 1) != b"\n":
                        _, _, data = data.partition(b"\n")
            # A writer may still be appending the final line.
            end = data.rfind(b"\n")
            if end < 0:
                return
            for line in data[:end].split(b"\n"):
                if not line:
                    continue
                if len(line) > LINE_LIMIT:
                    quality["limits"] += 1
                    continue
                try:
                    entry = json.loads(line)
                    if isinstance(entry, dict):
                        yield entry
                    else:
                        quality["invalid_rows"] += 1
                except (ValueError, UnicodeError, RecursionError):
                    quality["invalid_rows"] += 1
    except FileNotFoundError:
        # A file can disappear if it rotates between directory enumeration and open.
        return
    except (OSError, EOFError, zlib.error):
        quality["read_errors"] += 1


def archives(directory, streams, quality):
    newest = defaultdict(list)
    try:
        with os.scandir(directory) as listing:
            for index, entry in enumerate(listing):
                if index >= DIRECTORY_LIMIT:
                    quality["limits"] += 1
                    return {}
                match = ROTATED.fullmatch(entry.name)
                if not match:
                    continue
                stream = STREAM_BY_NAME[match[1]]
                if stream not in streams:
                    continue
                year = int(match[2])
                if year < 100:
                    year += 2000
                candidate = (year, match[3], entry.name, bool(match[4]))
                candidates = newest[stream]
                if len(candidates) < ARCHIVE_COUNT:
                    heapq.heappush(candidates, candidate)
                else:
                    heapq.heappushpop(candidates, candidate)
    except OSError:
        quality["read_errors"] += 1
        return {}
    return {stream: sorted(files, reverse=True) for stream, files in newest.items()}


class Samples:
    """Keep the two newest distinct observations per stream and peer."""

    def __init__(self, now, peer, quality):
        self.now = now
        self.peer = peer
        self.quality = quality
        self.rows = defaultdict(dict)
        self.latest_export_error = None
        self.overflow = set()

    def ingest(self, stream, records):
        for row in records:
            if stream == "suricata":
                envelope = row.get("raw_mgmt")
                if not isinstance(envelope, str):
                    self.quality["invalid_rows"] += 1
                    continue
                try:
                    row = json.loads(envelope)
                except (ValueError, RecursionError):
                    self.quality["invalid_rows"] += 1
                    continue
                if not isinstance(row, dict) or row.get("event_type") != "stats":
                    continue
                if not isinstance(row.get("stats"), dict):
                    self.quality["invalid_rows"] += 1
                    continue
            stamp = timestamp(row.get("timestamp" if stream == "suricata" else "ts"))
            if stamp is None or stamp > self.now + 30:
                self.quality["invalid_rows"] += 1
                continue
            if stream == "reporter":
                message = row.get("message")
                if (row.get("level") == "Reporter::ERROR" and isinstance(message, str)
                        and EXPORT.search(message) and age(self.now, stamp) <= REPORTER_WINDOW):
                    self.latest_export_error = max(self.latest_export_error or stamp, stamp)
                continue
            peer = ""
            if stream in ("zeek", "peer_loss"):
                peer = row.get("peer")
                if not isinstance(peer, str) or not peer or len(peer) > 128:
                    self.quality["invalid_rows"] += 1
                    continue
                if self.peer:
                    if peer != self.peer:
                        continue
                elif stream == "zeek" and not (WORKER.search(peer) or "pkts_link" in row or "pkt_lag" in row):
                    continue
            self.keep(stream, peer, stamp, row)

    def keep(self, stream, peer, stamp, row):
        peers = self.rows[stream]
        if peer not in peers and len(peers) >= MAX_PEERS:
            self.overflow.add(stream)
            self.quality["limits"] += 1
            return
        records = peers.setdefault(peer, {})
        if stamp in records:
            if records[stamp] != row and records[stamp] is not None:
                records[stamp] = None
                self.quality["conflicts"] += 1
        else:
            records[stamp] = row
            if len(records) > 2:
                del records[min(records)]

    def get(self, stream):
        peers = self.rows[stream]
        if stream in self.overflow or not peers:
            return []
        # Two concurrently reporting workers require a configured peer. Historic peer
        # names from a rotation alone do not make the current worker ambiguous.
        recent = [rows for rows in peers.values() if age(self.now, max(rows)) <= FRESHNESS[stream]]
        if len(recent) > 1:
            return []
        rows = recent[0] if recent else max(peers.values(), key=max)
        return sorted(rows.items(), reverse=True)

    def needs_archive(self, stream):
        if stream == "reporter":
            return self.latest_export_error is None
        rows = self.get(stream)
        return not rows or age(self.now, rows[0][0]) > FRESHNESS[stream] or (
            stream in WANTS_PAIR and len(rows) < 2
        )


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


def open_directory(path, quality):
    try:
        return os.open(path, OPEN_DIR)
    except OSError:
        quality["read_errors"] += 1
        return None


def collect(config, now=None):
    now = time.time() if now is None else now
    quality = dict.fromkeys(("read_errors", "limits", "invalid_rows", "conflicts"), 0)
    samples = Samples(now, config.get("zeek_peer"), quality)
    active = open_directory(config["active_dir"], quality)
    if active is not None:
        try:
            for stream, name in STREAMS.items():
                samples.ingest(stream, read_records(active, name + ".log", quality))
        finally:
            os.close(active)
    needed = {stream for stream in STREAMS if samples.needs_archive(stream)}
    if needed:
        archive = open_directory(config["archive_dir"], quality)
        if archive is not None:
            try:
                for stream, files in archives(archive, needed, quality).items():
                    limit = SURICATA_ARCHIVE_LIMIT if stream == "suricata" else OTHER_ARCHIVE_LIMIT
                    for _, _, filename, compressed in files:
                        samples.ingest(stream, read_records(archive, filename, quality, compressed, limit))
                        if not samples.needs_archive(stream):
                            break
            finally:
                os.close(archive)

    metrics = {}
    for stream, freshness in FRESHNESS.items():
        rows = samples.get(stream)
        if not rows:
            continue
        stamp, row = rows[0]
        sample_age = age(now, stamp)
        metrics[stream + "_sample_age_s"] = sample_age
        if row is None or sample_age > freshness:
            continue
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
    if samples.latest_export_error is not None:
        metrics["export_error_at"] = int(samples.latest_export_error)
    if config.get("read_throttling", False):
        thermal_metrics(metrics)
    return {"schema": 1, "metrics": metrics, "quality": quality}


def load_config(path):
    with open(path, "rb") as config_file:
        contents = config_file.read(4097)
    if len(contents) > 4096:
        raise ValueError("configuration exceeds size limit")
    data = json.loads(contents)
    if not isinstance(data, dict) or set(data) - {"active_dir", "archive_dir", "zeek_peer", "read_throttling"}:
        raise ValueError("invalid settings")
    for key in ("active_dir", "archive_dir"):
        path = data.get(key)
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
