"""Focused regression for metadata-only spool scans, reboot and receiver freshness."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import collect
import receiver_probe as receiver
import test_collect
from test_collect import NOW


class OperationsTest(unittest.TestCase):
    def test_yara_inspects_metadata_only_and_discards_incomplete_totals(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            file = folder / "pending"
            file.write_bytes(b"file contents outside collector scope")
            os.utime(file, (NOW - 90000, NOW - 90000))
            (folder / "hardlink").hardlink_to(file)
            (folder / "excluded").symlink_to(file)
            with patch("builtins.open", side_effect=AssertionError("unexpected content read")):
                result = collect.yara_inventory(root, NOW)
                self.assertEqual(result["files"], 2)
                self.assertEqual(result["allocated_b"], file.stat().st_blocks * 512)
                self.assertEqual(result["oldest_s"], 90000)
                self.assertEqual(result["older_than_day"], 2)
                incomplete = collect.yara_inventory(root, NOW, entry_cap=1)
            self.assertEqual(incomplete, {"state": "incomplete", "reason": "directory_budget"})

    def test_expected_disabled_and_unavailable_are_distinct(self):
        with patch.object(collect, "tcp_inventory", return_value={"state": "fresh", "broker_listener": 0}), \
             patch.object(collect, "process_resources", return_value={}):
            self.assertEqual(collect.operations({"yara_enabled": False})["yara"]["broker_state"], "expected_disabled")
            self.assertEqual(collect.operations({"yara_enabled": True})["yara"]["broker_state"], "unexpectedly_unavailable")
        with patch.object(collect, "tcp_inventory", return_value={"state": "unavailable"}), \
             patch.object(collect, "process_resources", return_value={}):
            self.assertEqual(collect.operations({"yara_enabled": False})["yara"]["broker_state"], "unavailable")

    def test_socket_queues_count_and_listener(self):
        with tempfile.TemporaryDirectory() as root:
            net = Path(root) / "net"
            net.mkdir()
            address = int.from_bytes(bytes((192, 0, 2, 40)), sys.byteorder)
            line = f"  1: 00000000:BA45 {address:08X}:0192 08 00000002:00000009 00:00000000 00000000\n"
            (net / "tcp").write_text("header\n" + line)
            (net / "tcp6").write_text("header\n  2: " + "0" * 32 + ":C88B " + "0" * 32
                                      + ":0000 0A 00000000:00000000 00:00000000 00000000\n")
            result = collect.tcp_inventory({"humio": [["192.0.2.40", 402]]}, 51339, root)
            self.assertEqual(result["broker_listener"], 1)
            row = result["destinations"]["humio"]
            self.assertEqual((row["connections"], row["close_wait"], row["send_queue_b"], row["receive_queue_b"]), (1, 1, 2, 9))
            self.assertNotIn("192.0.2.40", json.dumps(result))

    def test_same_boot_pairs_and_reporter_events(self):
        fixture = test_collect.CollectorTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.ingest_fixture("stats")
        fixture.ingest_fixture("suricata_stats")
        messages = [
            {"ts": NOW - 80, "level": "Reporter::ERROR", "message": "YARA cleanup timed out"},
            {"ts": NOW - 3, "level": "Reporter::ERROR", "message": "syslog send failed private-fragment"},
            {"ts": NOW - 2, "level": "Reporter::INFO", "message": "syslog reconnect complete"},
        ]
        fixture.write("reporter", ("\n".join(map(json.dumps, messages + messages)) + "\n").encode())
        result = collect.collect(fixture.config, NOW, {"started_at": NOW - 8})
        self.assertEqual(result["sources"]["zeek"]["boot_epoch"], "previous")
        self.assertEqual(result["historical"]["zeek"]["boot_epoch"], "previous")
        self.assertNotIn("suricata_packets_s", result["metrics"])
        self.assertEqual(result["reporter"]["syslog_send_errors"], 1)
        self.assertEqual(result["reporter"]["export_reconnects"], 1)
        self.assertEqual(result["reporter"]["yara_cleanup_timeouts"], 0)
        self.assertNotIn("export_reconnects_per_min", result["reporter"])
        self.assertNotIn("private-fragment", json.dumps(result))

    def test_ntpsec_selected_peer(self):
        result = "leap=00, stratum=2, offset=-1.5\n*192.0.2.5 .GPS. 1234 1 u 19 64 377 1.0 -1.5 0.1\n"
        with patch.object(collect, "bounded_command", return_value=result):
            self.assertEqual(collect.ntpsec(), {"state": "fresh", "offset_ms": -1.5, "stratum": 2,
                                               "synchronized": 1, "reach": 255, "peer": "192.0.2.5"})


class ReceiverTest(unittest.TestCase):
    def setUp(self):
        self.settings = {"origin": "https://receiver.example.invalid", "sensor": "sensor-example",
                         "source": "conn", "sensor_field": "observer.name", "source_field": "zeek.kind",
                         "credential": "fixture", "event_field": "@timestamp", "event_unit": "ms"}

    def test_humio_indexed_event_and_delayed_ingestion(self):
        settings = dict(self.settings, adapter="logscale", repository="lab")
        requests = []

        def query(method, url, headers, body=None):
            requests.append(method)
            self.assertEqual(headers, {"Authorization": "Bearer fixture"})
            if method == "POST":
                self.assertTrue(body["useIngestTime"])
                self.assertIn('zeek.kind="conn"', body["queryString"])
                return {"id": "example-job"}
            if method == "GET":
                return {"done": True, "events": [{"observer.name": "sensor-example", "zeek.kind": "conn",
                            "@timestamp": int((NOW - 450) * 1000), "@ingesttimestamp": int((NOW - 10) * 1000),
                            "@rawstring": "private fixture"}]}

        result = receiver.probe("humio", settings, NOW, query)
        self.assertEqual(requests, ["POST", "GET", "DELETE"])
        self.assertEqual(result["probe_state"], "delayed_ingestion")
        self.assertEqual((result["receipt_age_s"], result["latency_s"]), (10, 440))
        self.assertNotIn("private fixture", json.dumps(result))

    def test_utmstack_v12_sql_queries_indexed_timestamps_only(self):
        settings = dict(self.settings, adapter="utmstack-v12", data_type="corelight")

        def query(method, url, headers, body=None):
            self.assertEqual(url, self.settings["origin"] + "/api/v1/log-analyzer/search-sql?page=1&size=1")
            self.assertEqual(headers, {"Utm-Api-Key": "fixture"})
            self.assertIn("FROM logs", body["query"])
            self.assertIn("toString(observer.name) = 'sensor-example'", body["query"])
            self.assertIn("toString(zeek.kind) = 'conn'", body["query"])
            self.assertNotIn("raw", body["query"])
            return {"data": [{"sensor_id": "sensor-example", "stream_id": "conn",
                              "event_time": "2030-01-01 00:10:00.000", "receipt_time": "2030-01-01 00:10:20.000"}]}

        result = receiver.probe("utmstack", settings, NOW, query)
        self.assertEqual((result["probe_state"], result["latency_s"]), ("fresh", 20))
        self.assertEqual(result["last_received"], NOW - 10)

    def test_missing_credentials_no_events_authentication_and_api_failure(self):
        config = dict(self.settings, adapter="utmstack-v12", data_type="corelight")
        for expected, details in (
            ("unsupported_configuration", {"adapter": "unverified"}),
            ("missing_credentials", {"credential": None}),
            ("no_recent_events", {}),
        ):
            result = receiver.probe("utmstack", {**config, **details}, NOW, lambda *_: {"data": []})
            self.assertEqual(result, {"probe_state": expected, "last_check": int(NOW)})
        for expected in ("authentication_failure", "api_failure"):
            with patch.object(receiver, "request_json", side_effect=receiver.ProbeError(expected)):
                self.assertEqual(receiver.probe("utmstack", config, NOW)["probe_state"], expected)

    def test_private_credentials_file_rejects_symlink_and_group_access(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "probe.json"
            path.write_text("{}")
            path.chmod(0o640)
            self.assertRaises(ValueError, receiver.private_file, path, 4096)
            path.chmod(0o600)
            self.assertEqual(receiver.private_file(path, 4096), b"{}")
            link = path.with_name("symlink")
            link.symlink_to(path)
            self.assertRaises(OSError, receiver.private_file, link, 4096)
