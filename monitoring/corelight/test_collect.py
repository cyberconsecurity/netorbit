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
from unittest.mock import patch

import collect

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
NOW = datetime.fromisoformat("2030-01-01T00:10:30+00:00").timestamp()


class CollectorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.active = Path(self.temp.name) / "active"
        self.archive = Path(self.temp.name) / "archive"
        self.active.mkdir()
        self.archive.mkdir()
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
        self.assertEqual(result["quality"]["limits"], 1)
        self.assertEqual(result["metrics"]["zeek_drop_packets"], 3)
        with patch.object(collect, "DIRECTORY_LIMIT", 1):
            result = self.collect()
        self.assertEqual(result["quality"]["limits"], 1)
        self.assertEqual(result["metrics"]["zeek_drop_packets"], 3)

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
