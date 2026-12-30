"""Focused regression for metadata-only spool scans, reboot and receiver freshness."""

import io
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

    def test_archive_cadence_is_independent_of_measurements_and_reboots(self):
        fixture = test_collect.CollectorTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.write_daily_fixtures()
        fixture.config["archive_interval_s"] = {"zeek": 3600}
        now = test_collect.MAINT_NOW
        result = collect.collect(fixture.config, now, {"started_at": now - 3600})
        self.assertEqual(result["publication"]["zeek"], {"state": "on_schedule", "last_at": int(now - 1500), "age_s": 1500})
        self.assertEqual(result["sources"]["zeek"]["state"], collect.DELAYED)
        self.assertNotIn("zeek_drop_packets", result["metrics"])
        self.assertEqual(result["publication"]["suricata"]["state"], "unconfigured")
        after_restart = collect.collect(fixture.config, now, {"started_at": now - 600})
        self.assertEqual(after_restart["publication"]["zeek"]["state"], "awaiting_first")
        self.assertEqual(after_restart["historical"]["zeek"]["boot_epoch"], "previous")
        missed = collect.collect(fixture.config, now + 4600, {"started_at": now - 600})
        self.assertEqual(missed["publication"]["zeek"]["state"], "missed")

    def test_reporter_keeps_distinct_events_and_withholds_conflicting_counts(self):
        fixture = test_collect.CollectorTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        events = [
            {"ts": NOW - 4, "event_id": key, "level": "Reporter::ERROR", "message": "syslog send failed"}
            for key in ("example-A", "example-B")
        ]
        fixture.write("reporter", b"".join((json.dumps(row) + "\n").encode() for row in events + events))
        self.assertEqual(fixture.collect()["reporter"]["syslog_send_errors"], 2)
        events.append({**events[0], "message": "YARA cleanup timed out"})
        fixture.write("reporter", b"".join((json.dumps(row) + "\n").encode() for row in events))
        result = fixture.collect()
        self.assertEqual(result["reporter"], {"state": collect.CONFLICT})
        self.assertEqual(result["quality"]["conflicts"], 1)
        self.assertNotIn("export_error_at", result["metrics"])

    def test_suricata_cpu_uses_per_process_sample_clock_and_start_identity(self):
        first = {(17, 42): ("suricata", 8192, 10, None, 2.0)}
        second = {(17, 42): ("suricata", 8192, 35, 4, 2.5)}
        with patch.object(collect.time, "sleep"), patch.object(collect.os, "sysconf", return_value=100):
            with patch.object(collect, "process_sample", side_effect=[(first, True), (second, True)]):
                self.assertEqual(collect.process_resources("/proc", None)["roles"]["suricata"]["cpu_pct"], 50)
            with patch.object(collect, "process_sample", side_effect=[(first, True), ({(17, 43): second[(17, 42)]}, True)]):
                result = collect.process_resources("/proc", None)
                self.assertEqual(result["state"], "incomplete")
                self.assertNotIn("cpu_pct", result["roles"]["suricata"])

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

    def test_utmstack_v11_search_reads_indexed_receipt_and_nested_stream(self):
        settings = dict(self.settings, adapter="utmstack-v11", data_type="syslog",
                        sensor_field="dataSource", sensor="192.0.2.20", source_field="event.zeekPath", source="http")
        document = {"dataType": "syslog", "dataSource": "192.0.2.20", "raw": "private fixture",
                    "event": {"zeekPath": "http"}, "deviceTime": "2030-01-01T00:10:00.123456Z",
                    "@timestamp": "2030-01-01T00:10:20.123456789Z"}

        def query(method, url, headers, body=None, expect=dict):
            self.assertEqual((method, expect), ("POST", list))
            self.assertTrue(url.startswith(self.settings["origin"] + "/api/elasticsearch/search?"))
            self.assertIn("indexPattern=v11-log-%2A", url)
            self.assertIn("sort=%40timestamp%2Cdesc", url)
            self.assertEqual(headers, {"Utm-Api-Key": "fixture"})
            self.assertEqual([f["field"] for f in body], ["dataType", "dataSource", "event.zeekPath", "@timestamp"])
            self.assertEqual(body[3]["operator"], "IS_BETWEEN")
            return [dict(document)]

        result = receiver.probe("utmstack", settings, NOW, query)
        self.assertEqual((result["probe_state"], result["latency_s"], result["last_received"]), ("fresh", 20, NOW - 10))
        self.assertNotIn("private fixture", json.dumps(result))
        other = {**document, "event": {"zeekPath": "conn"}}
        mismatch = receiver.probe("utmstack", settings, NOW, lambda *_, **__: [other])
        self.assertEqual(mismatch["probe_state"], "unsupported_configuration")
        empty = receiver.probe("utmstack", settings, NOW, lambda *_, **__: [])
        self.assertEqual(empty["probe_state"], "no_recent_events")
        for invalid in ({"ingestion_field": "deviceTime"}, {"source_field": "dataType"}, {"adapter": ["utmstack-v11"]}):
            self.assertEqual(receiver.probe("utmstack", {**settings, **invalid}, NOW, query)["probe_state"],
                             "unsupported_configuration")

    def test_a_slow_first_search_and_its_retry_fit_the_limit(self):
        self.assertLess(2 * receiver.REQUEST_TIMEOUT_S + receiver.RETRY_PAUSE_S, receiver.RECEIVER_LIMIT_S)
        waits = []

        class Opener:
            def open(self, request, timeout):
                waits.append(timeout)
                if timeout <= 5:
                    raise TimeoutError
                return io.BytesIO(b"[]")

        self.assertEqual(receiver.request_json(Opener(), "POST", "https://192.0.2.1", {}, [], list), [])
        self.assertEqual(waits, [receiver.REQUEST_TIMEOUT_S])

    def test_one_retry_absorbs_a_transient_receiver_failure(self):
        settings = dict(self.settings, adapter="utmstack-v11", data_type="syslog",
                        sensor_field="dataSource", sensor="192.0.2.20", source_field="event.zeekPath", source="http")
        document = {"dataType": "syslog", "dataSource": "192.0.2.20", "event": {"zeekPath": "http"},
                    "deviceTime": "2030-01-01T00:10:00Z", "@timestamp": "2030-01-01T00:10:20Z"}
        for failures, expected, calls in ((["api_failure"], "fresh", 2),
                                          (["api_failure", "api_failure"], "api_failure", 2),
                                          (["authentication_failure"], "authentication_failure", 1)):
            pending, seen = list(failures), []

            def query(*_, **__):
                seen.append(1)
                if pending:
                    raise receiver.ProbeError(pending.pop(0))
                return [document]

            with patch.object(receiver.time, "sleep") as pause:
                self.assertEqual(receiver.probe("utmstack", settings, NOW, query)["probe_state"], expected)
            self.assertEqual(len(seen), calls)
            self.assertEqual(pause.call_count, int(failures[0] == "api_failure"))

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
