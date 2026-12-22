"""Collector regression tests with no sensor, credentials or service dependencies."""

from datetime import datetime
import gzip
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest.mock import patch

import collect

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
NOW = datetime.fromisoformat("2030-01-01T00:10:30+00:00").timestamp()
MAINT_NOW = datetime.fromisoformat("2026-12-16T10:33:00-05:00").timestamp()
MAINT_DAY = "2026-12-16"


class CollectorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.active = Path(self.temp.name) / "active"
        self.archive = Path(self.temp.name) / "archive"
        self.active.mkdir()
        self.archive.mkdir()
        self.daily = Path(self.temp.name) / "daily"
        self.daily.mkdir()
        self.day = self.daily / MAINT_DAY
        self.day.mkdir()
        self.config = dict(active_dir=str(self.active), archive_dir=str(self.archive))

    def fixture(self, basename):
        return (FIXTURES / f"{basename}.jsonl").read_bytes()

    def write(self, basename, data):
        (self.active / f"{basename}.log").write_bytes(data)

    def ingest_fixture(self, basename):
        self.write(basename, self.fixture(basename))

    def collect(self, now=NOW):
        return collect.collect(self.config, now)

    def test_actual_schema_shapes_and_no_log_data_in_output(self):
        for stream in collect.STREAMS.values():
            self.ingest_fixture(stream)
        result = self.collect()
        self.assertEqual(result["schema"], 1)
        self.assertEqual(result["quality"], dict(read_errors=0, limits=0, invalid_rows=0, conflicts=0))
        self.assertEqual(result["metrics"], {
            "zeek_sample_age_s": 30, "zeek_drop_packets": 3, "zeek_link_packets": 2000,
            "zeek_processed_packets": 1900, "zeek_packet_lag_s": 0.16, "zeek_drop_percent": 0.15,
            "loss_sample_age_s": 13, "loss_acks": 600, "loss_gaps": 3, "loss_percent": 0.5,
            "peer_loss_sample_age_s": 150, "peer_loss_acks": 250, "peer_loss_gaps": 2, "peer_loss_percent": 0.8,
            "suricata_sample_age_s": 6, "suricata_uptime_s": 984, "suricata_rules_loaded": 250,
            "suricata_rules_failed": 0, "suricata_rules_skipped": 0, "suricata_rules_reload_age_s": 630,
            "suricata_packets_s": 25.0, "suricata_drops_s": 0.75, "suricata_errors_s": 0.0,
            "suricata_drop_percent": 3.0, "bridge_sample_age_s": 7, "bridge_alerts": 4,
            "bridge_unmatched_percent": 25.0, "export_error_at": int(NOW - 90),
        })
        self.assertNotIn("example.invalid", json.dumps(result))
        self.assertNotIn("fixture.worker", json.dumps(result))

    def test_rotation_compression_partial_write_and_duplicate(self):
        previous, latest = self.fixture("suricata_stats").splitlines(keepends=True)
        # The new file has one sample and a partial write. Its predecessor is zipped.
        self.write("suricata_stats", latest + b'{"raw_mgmt":"unfinished')
        (self.archive / "suricata_stats-30-01-01_00.10.20.log.gz").write_bytes(gzip.compress(previous + latest))
        (self.archive / "corelight_overall_capture_loss-30-01-01_00.10.20.log").write_bytes(
            self.fixture("corelight_overall_capture_loss")
        )
        self.assertEqual(self.collect()["metrics"]["suricata_drops_s"], 0.75)
        self.assertEqual(self.collect()["metrics"]["loss_percent"], 0.5)

    def test_corrupt_archive_falls_back(self):
        (self.archive / "stats-30-01-01_00.11.00.log.gz").write_bytes(b"invalid gzip")
        (self.archive / "stats-30-01-01_00.10.00.log.gz").write_bytes(gzip.compress(self.fixture("stats")))
        result = self.collect()
        self.assertEqual(result["metrics"]["zeek_drop_packets"], 3)
        self.assertEqual(result["quality"]["read_errors"], 1)

    def test_stale_sources_publish_age_only(self):
        for stream in collect.STREAMS.values():
            self.ingest_fixture(stream)
        result = self.collect(NOW + 2400)["metrics"]
        self.assertEqual(set(result), {stream + "_sample_age_s" for stream in collect.FRESHNESS})
        self.assertEqual(result["suricata_sample_age_s"], 2406)

    def test_missing_and_zero_are_distinct(self):
        self.assertEqual(self.collect()["metrics"], {})
        self.write("stats", b'{"ts":"2030-01-01T00:10:00Z","peer":"fixture.worker-1","pkts_dropped":0,"pkts_link":0}\n')
        self.write("corelight_overall_capture_loss", b'{"ts":"2030-01-01T00:10:00Z","acks":0,"gaps":0,"percent_lost":0}\n')
        metrics = self.collect()["metrics"]
        self.assertEqual(metrics["zeek_drop_packets"], 0)
        self.assertEqual(metrics["loss_acks"], 0)
        for key in ("zeek_drop_percent", "zeek_packet_lag_s", "loss_percent"):
            self.assertNotIn(key, metrics)

    def test_never_reuses_older_value_when_latest_record_omits_field(self):
        data = self.fixture("stats")
        self.write("stats", data + b'{"ts":"2030-01-01T00:10:05Z","peer":"fixture.worker-1","pkts_proc":4}\n')
        metrics = self.collect()["metrics"]
        self.assertEqual(metrics["zeek_sample_age_s"], 25)
        self.assertEqual(metrics["zeek_processed_packets"], 4)
        self.assertNotIn("zeek_drop_packets", metrics)

    def test_zeek_ambiguous_peers_and_configured_selection(self):
        self.write("stats", self.fixture("stats") + b'{"ts":"2030-01-01T00:10:00Z","peer":"fixture.worker-2","pkts_dropped":5}\n')
        self.assertNotIn("zeek_drop_packets", self.collect()["metrics"])
        self.config["zeek_peer"] = "fixture.worker-2"
        self.assertEqual(self.collect()["metrics"]["zeek_drop_packets"], 5)

    def test_conflicting_observations_do_not_publish_value(self):
        line = b'{"ts":"2030-01-01T00:10:00.000000Z","peer":"fixture.worker-1","pkts_dropped":8}\n'
        self.write("stats", self.fixture("stats") + line)
        result = self.collect()
        self.assertEqual(result["quality"]["conflicts"], 1)
        self.assertEqual(result["metrics"]["zeek_sample_age_s"], 30)
        self.assertNotIn("zeek_drop_packets", result["metrics"])

    def test_suricata_counter_reset_and_process_restart(self):
        data = [json.loads(json.loads(line)["raw_mgmt"]) for line in self.fixture("suricata_stats").splitlines()]
        for field, value in (("kernel_drops", 1), ("uptime", 2), ("uptime", 9999)):
            with self.subTest(field=field, value=value):
                changed = json.loads(json.dumps(data[-1]))
                if field == "uptime":
                    changed["stats"][field] = value
                else:
                    changed["stats"]["capture"][field] = value
                rows = (json.dumps({"raw_mgmt": json.dumps(entry)}) for entry in (data[0], changed))
                self.write("suricata_stats", ("\n".join(rows) + "\n").encode())
                metrics = self.collect()["metrics"]
                self.assertIn("suricata_rules_loaded", metrics)
                self.assertNotIn("suricata_drops_s", metrics)
                self.assertNotIn("suricata_packets_s", metrics)
        self.ingest_fixture("suricata_stats")
        self.assertEqual(self.collect()["metrics"]["suricata_drops_s"], 0.75)

    def test_future_and_malformed_numeric_inputs(self):
        self.write("stats", b'bad JSON\n{"ts":"2030-01-01T00:20:00Z","peer":"fixture.worker-1"}\n'
                   b'{"ts":"2030-01-01T00:10:24Z","peer":"fixture.worker-1","pkts_dropped":true,"pkt_lag":NaN}\n')
        result = self.collect()
        self.assertEqual(result["quality"]["invalid_rows"], 2)
        self.assertEqual(result["metrics"], {"zeek_sample_age_s": 6})

    def test_bounded_tail_archive_and_directory(self):
        self.write("stats", b"x" * (collect.ACTIVE_LIMIT + 1) + b"\n" + self.fixture("stats"))
        (self.archive / "stats-30-01-01_00.10.00.log.gz").write_bytes(gzip.compress(b"x" * 10000))
        (self.archive / "corelight_overall_capture_loss-30-01-01_00.10.00.log.gz").write_bytes(
            gzip.compress(b"y" * 10000)
        )
        with patch.object(collect, "OTHER_ARCHIVE_LIMIT", 1024):
            result = self.collect()
        self.assertEqual(result["quality"]["limits"], 2)
        self.assertEqual(result["diagnostics"]["flat.zeek.expanded_bytes"], 1)
        self.assertEqual(result["diagnostics"]["flat.loss.expanded_bytes"], 1)
        self.assertEqual(result["metrics"]["zeek_drop_packets"], 3)
        with patch.object(collect, "DIRECTORY_LIMIT", 1):
            result = self.collect()
        self.assertEqual(result["quality"]["limits"], 1)
        self.assertEqual(result["metrics"]["zeek_drop_packets"], 3)

    def write_daily_fixtures(self):
        self.config["daily_archive_root"] = str(self.daily)
        for fixture in (FIXTURES / "daily" / MAINT_DAY).glob("*.jsonl"):
            path = self.day / (fixture.stem + ".log.gz")
            path.write_bytes(gzip.compress(fixture.read_bytes()))
            os.utime(path, (MAINT_NOW - 25 * 60, MAINT_NOW - 25 * 60))

    def test_delayed_daily_archives_replace_october_even_when_current_empty(self):
        self.write_daily_fixtures()
        for stream in collect.STREAMS.values():
            (self.active / f"{stream}.log.gz").touch()
        old = b'{"ts":"2026-10-05T15:00:00Z","peer":"fixture.worker-1","pkts_dropped":42}\n'
        (self.archive / "stats-26-10-05_15.00.00.log.gz").write_bytes(gzip.compress(old))
        result = self.collect(MAINT_NOW)
        self.assertEqual(result["quality"], dict(read_errors=0, invalid_rows=0, conflicts=0, limits=0))
        self.assertEqual(result["metrics"]["zeek_sample_age_s"], 2017)
        self.assertEqual(result["sources"]["zeek"], {
            "state": collect.DELAYED, "event_at": int(MAINT_NOW) - 2018,
            "location": collect.SOURCE_CODES["daily"], "publication_delay_s": 517, "inspection": "complete",
        })
        self.assertEqual(result["diagnostics"]["current_gzip.zeek.empty"], 1)
        self.assertNotIn("zeek_drop_packets", result["metrics"])
        self.assertNotIn("suricata_drops_s", result["metrics"])
        self.assertEqual(result["historical"]["zeek"]["zeek_drop_packets"], 5)
        self.assertEqual(result["historical"]["suricata"]["suricata_drops_s"], 0.25)
        self.assertEqual(self.collect(MAINT_NOW + 60)["historical"], result["historical"])

    def write_current_suricata(self, make_compressed):
        fixture = self.fixture("suricata_stats")
        text = fixture.replace(b"2030-01-01T00:10:16", b"2026-12-16T15:32:46")
        text = text.replace(b"2030-01-01T00:10:24", b"2026-12-16T15:32:54")
        text = text.replace(b"2030-01-01T00:00:00", b"2026-12-16T15:00:00")
        (self.active / "suricata_stats.log.gz").write_bytes(make_compressed(text))

    def test_active_gzip_incomplete_member_recovers_flushed_rows(self):
        self.write_daily_fixtures()

        def partial(data):
            writer = zlib.compressobj(wbits=31)
            return writer.compress(data + b'{"raw_mgmt":"unfinished') + writer.flush(zlib.Z_SYNC_FLUSH)

        self.write_current_suricata(partial)
        result = self.collect(MAINT_NOW)
        self.assertEqual(result["metrics"]["suricata_drops_s"], 0.75)
        self.assertEqual(result["metrics"]["suricata_sample_age_s"], 6)
        self.assertEqual(result["sources"]["suricata"]["location"], collect.SOURCE_CODES["current_gzip"])
        self.assertEqual(result["diagnostics"]["current_gzip.suricata.gzip_incomplete"], 1)
        self.assertNotIn("suricata", result["historical"])
        self.assertEqual(result["quality"]["read_errors"], 0)

    def test_active_concatenated_and_zero_padded_gzip(self):
        def concatenate(data):
            first, second = data.splitlines(keepends=True)
            # Emulate a small current file padded to the reported size.
            content = gzip.compress(first) + gzip.compress(second)
            return content.ljust(81920, b"\0")

        self.write_current_suricata(concatenate)
        result = self.collect(MAINT_NOW)
        self.assertEqual(result["metrics"]["suricata_packets_s"], 25)
        self.assertEqual(result["quality"]["read_errors"], 0)

    def test_gzip_limit_names_stream_and_discards_prefix(self):
        self.write_daily_fixtures()
        self.write_current_suricata(lambda data: gzip.compress(data + b" " * 3000))
        with patch.object(collect, "SURICATA_ARCHIVE_LIMIT", 900):
            result = self.collect(MAINT_NOW)
        self.assertEqual(result["diagnostics"]["current_gzip.suricata.expanded_bytes"], 1)
        self.assertEqual(result["sources"]["suricata"]["location"], collect.SOURCE_CODES["daily"])
        self.assertNotIn("suricata_drops_s", result["metrics"])
        (self.active / "suricata_stats.log.gz").write_bytes(b"synthetic" * 500)
        with patch.object(collect, "SURICATA_ARCHIVE_LIMIT", 900):
            result = self.collect(MAINT_NOW)
        self.assertEqual(result["diagnostics"]["current_gzip.suricata.compressed_bytes"], 1)
        self.assertEqual(result["quality"]["read_errors"], 0)

    def test_poll_byte_budgets_and_corrupt_current_gzip(self):
        self.write_current_suricata(gzip.compress)
        with patch.object(collect, "POLL_COMPRESSED_LIMIT", 4):
            result = self.collect(MAINT_NOW)
        self.assertEqual(result["diagnostics"]["current_gzip.suricata.poll_compressed_bytes"], 1)
        self.assertEqual(result["sources"]["suricata"]["state"], collect.INCOMPLETE)
        with patch.object(collect, "POLL_EXPANDED_LIMIT", 32):
            result = self.collect(MAINT_NOW)
        self.assertEqual(result["diagnostics"]["current_gzip.suricata.poll_expanded_bytes"], 1)

        def bad_crc(data):
            payload = bytearray(gzip.compress(data))
            payload[-8] ^= 1
            return payload

        self.write_current_suricata(bad_crc)
        result = self.collect(MAINT_NOW)
        self.assertEqual(result["diagnostics"]["current_gzip.suricata.gzip_invalid"], 1)
        self.assertEqual(result["quality"]["read_errors"], 1)
        self.assertNotIn("suricata_drops_s", result["metrics"])

    def test_active_gzip_truncation_rotation_and_reboot_do_not_reuse_live_samples(self):
        path = self.active / "stats.log.gz"
        path.write_bytes(gzip.compress(self.fixture("stats"))[:-8])
        flushed = self.collect()
        self.assertEqual(flushed["sources"]["zeek"]["state"], collect.FRESH)
        self.assertEqual(flushed["sources"]["zeek"]["inspection"], "incomplete")
        self.assertEqual(flushed["metrics"]["zeek_drop_packets"], 3)
        with path.open("rb") as opened:
            info = os.fstat(opened.fileno())
            path.write_bytes(b"")
            self.assertTrue(collect.snapshot_changed(opened, info, 0, info.st_size))
        self.assertEqual(self.collect()["sources"]["zeek"]["state"], collect.MISSING)
        self.assertNotIn("loss_percent", self.collect()["metrics"])
        archived = self.archive / "stats-30-01-01_00.10.00.log.gz"
        path.write_bytes(gzip.compress(self.fixture("stats")))
        path.rename(archived)
        os.utime(archived, (NOW - 30, NOW - 30))
        path.touch()
        self.config["archive_interval_s"] = {"zeek": 3600}
        rotated = collect.collect(self.config, NOW, {"started_at": NOW - 20})
        self.assertEqual(rotated["publication"]["zeek"]["state"], "awaiting_first")
        self.assertEqual(rotated["sources"]["zeek"]["boot_epoch"], "previous")
        self.assertNotIn("zeek_drop_packets", rotated["metrics"])
        self.assertIn("zeek_drop_packets", rotated["historical"]["zeek"])

    def test_unreadable_archive_does_not_signal_current_publication(self):
        self.config["archive_interval_s"] = {"reporter": 3600}
        path = self.archive / "reporter-30-01-01_00.10.00.log.gz"
        path.write_bytes(gzip.compress(self.fixture("reporter"))[:-8])
        os.utime(path, (NOW - 10, NOW - 10))
        result = self.collect()
        self.assertEqual(result["publication"]["reporter"]["state"], "inspection_incomplete")
        self.assertEqual(result["reporter"]["state"], collect.INCOMPLETE)
        self.assertNotIn("export_error_at", result["metrics"])
        path.write_bytes(gzip.compress(self.fixture("reporter")))
        os.utime(path, (NOW - 10, NOW - 10))
        self.assertEqual(self.collect()["publication"]["reporter"]["state"], "on_schedule")

    def test_old_flat_event_does_not_create_historical_snapshot(self):
        record = b'{"ts":"2026-10-05T15:00:00Z","acks":500,"gaps":2,"percent_lost":0.4}\n'
        (self.archive / "corelight_overall_capture_loss-26-10-05_15.00.00.log.gz").write_bytes(gzip.compress(record))
        result = self.collect(MAINT_NOW)
        self.assertEqual(result["sources"]["loss"]["state"], collect.DELAYED)
        self.assertGreater(result["metrics"]["loss_sample_age_s"], 71 * 86400)
        self.assertNotIn("loss", result["historical"])

    def test_fresh_pair_avoids_inflating_older_flat_suricata(self):
        self.ingest_fixture("suricata_stats")
        filename = self.archive / "suricata_stats-30-01-01_00.00.00.log.gz"
        filename.write_bytes(gzip.compress(b"x" * (collect.SURICATA_ARCHIVE_LIMIT + 1)))
        os.utime(filename, (NOW - 500, NOW - 500))
        result = self.collect()
        self.assertEqual(result["diagnostics"]["flat.suricata.older_archive_metadata_only"], 1)
        self.assertEqual(result["quality"]["limits"], 0)
        self.assertEqual(result["sources"]["suricata"]["inspection"], "complete")
        (self.active / "suricata_stats.log").unlink()
        result = self.collect()
        self.assertEqual(result["diagnostics"]["flat.suricata.expanded_bytes"], 1)
        self.assertEqual(result["sources"]["suricata"]["inspection"], "incomplete")

    def test_reconciles_families_by_event_and_deduplicates_offset_variants(self):
        self.write_daily_fixtures()
        latest = b'{"ts":"2026-12-16T15:32:20Z","peer":"fixture.worker-1","pkts_dropped":7}\n'
        equivalent = latest.replace(b"15:32:20Z", b"10:32:20-05:00")
        (self.archive / "stats-26-12-16_09.00.00.log.gz").write_bytes(gzip.compress(latest))
        self.write("stats", equivalent)
        result = self.collect(MAINT_NOW)
        self.assertEqual(result["sources"]["zeek"]["location"], collect.SOURCE_CODES["current_plain"])
        self.assertEqual(result["metrics"]["zeek_drop_packets"], 7)
        self.assertEqual(result["quality"]["conflicts"], 0)
        self.write("stats", equivalent.replace(b":7", b":9"))
        result = self.collect(MAINT_NOW)
        self.assertEqual(result["sources"]["zeek"]["state"], collect.CONFLICT)
        self.assertEqual(result["quality"]["conflicts"], 1)
        self.assertNotIn("zeek_drop_packets", result["metrics"])
        self.write("stats", equivalent.replace(b"10:32:20", b"10:31:20"))
        result = self.collect(MAINT_NOW)
        self.assertEqual(result["sources"]["zeek"]["location"], collect.SOURCE_CODES["flat"])
        self.assertEqual(result["metrics"]["zeek_drop_packets"], 7)

    def test_daily_discovery_allowlist_and_rotation_across_local_days(self):
        self.config["daily_archive_root"] = str(self.daily)
        yesterday = self.daily / "2026-12-15"
        yesterday.mkdir()
        # A filename end clock earlier than the start spans local midnight.
        (yesterday / "stats_20261215_23:59:50-00:00:10-0500.log.gz").write_bytes(gzip.compress(
            b'{"ts":"2026-12-16T05:00:03Z","peer":"fixture.worker-1","pkts_dropped":9}\n'
        ))
        (self.day / "notice_20261216_00:00:00-00:01:00-0500.log.gz").write_bytes(b"do not inspect")
        (self.day / "stats_20261215_23:58:50-00:00:05-0500.log.gz").write_bytes(b"wrong folder")
        (self.daily / "2026-12-14").symlink_to(yesterday, target_is_directory=True)
        result = self.collect(datetime.fromisoformat("2026-12-16T00:01:00-05:00").timestamp())
        self.assertEqual(result["metrics"]["zeek_drop_packets"], 9)
        self.assertEqual(result["quality"]["read_errors"], 1)
        self.assertEqual(result["diagnostics"], {"daily.all.directory_open": 1})

    def test_directory_budget_and_time_budget_have_explicit_state(self):
        self.write_daily_fixtures()
        with patch.object(collect, "DAILY_DIRECTORY_LIMIT", 1):
            result = self.collect(MAINT_NOW)
        self.assertEqual(result["diagnostics"]["daily.all.directory_entries"], 1)
        self.assertEqual(result["sources"]["zeek"]["state"], collect.INCOMPLETE)
        with patch.object(collect, "WORK_SECONDS", -1):
            result = self.collect(MAINT_NOW)
        self.assertEqual(result["diagnostics"]["current_plain.zeek.execution_budget"], 1)
        self.assertEqual(result["sources"]["zeek"]["state"], collect.INCOMPLETE)

    def test_legacy_config_and_optional_daily_path_validation(self):
        path = Path(self.temp.name) / "config.json"
        path.write_text(json.dumps(self.config))
        self.assertEqual(collect.load_config(path), self.config)
        path.write_text(json.dumps({**self.config, "daily_archive_root": "relative"}))
        with self.assertRaises(ValueError):
            collect.load_config(path)

    def test_never_follows_log_symlinks_or_reads_special_files(self):
        (self.active / "stats.log").symlink_to(FIXTURES / "stats.jsonl")
        os.mkfifo(self.active / "suricata_stats.log")
        with socket.socket(socket.AF_UNIX) as untrusted:
            untrusted.bind(str(self.active / "reporter.log"))
            result = self.collect()
        self.assertEqual(result["quality"]["read_errors"], 3)
        self.assertEqual(result["metrics"], {})

    def test_cli_errors_do_not_disclose_config_or_log_values(self):
        path = Path(self.temp.name) / "config.json"
        path.write_text('{"active_dir":"private-example.invalid","archive_dir":"/example"}')
        process = subprocess.run([sys.executable, str(ROOT / "collect.py"), "--config", str(path)],
                                 text=True, capture_output=True, timeout=5)
        self.assertEqual(process.returncode, 1)
        self.assertNotIn("example.invalid", process.stderr)
        self.assertEqual(process.stdout, "")

    def test_firmware_mask_and_missing_firmware(self):
        start = subprocess.Popen

        def simulate(command, **kwargs):
            self.assertEqual(command, ["/usr/bin/vcgencmd", "get_throttled"])
            return start([sys.executable, "-c", 'print("throttled=0x4000d")'], **kwargs)

        metrics = {}
        with patch.object(collect.subprocess, "Popen", simulate):
            collect.thermal_metrics(metrics)
        self.assertEqual(metrics, {
            "pi_throttled_flags": 0x4000D, "pi_throttle_now": 1,
            "pi_throttle_since_boot": 1, "pi_undervoltage_now": 1,
        })
        metrics = {}
        with patch.object(collect.subprocess, "Popen", side_effect=FileNotFoundError):
            collect.thermal_metrics(metrics)
        self.assertEqual(metrics, {})


if __name__ == "__main__":
    unittest.main()
