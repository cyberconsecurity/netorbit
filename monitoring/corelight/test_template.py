"""Check the fields connecting collector, template and dashboards."""

import re
import unittest
from uuid import UUID

try:
    import yaml
except ImportError:
    yaml = None

import collect
import test_collect


@unittest.skipIf(yaml is None, "PyYAML is available in the NetOrbit test environment")
class TemplateTest(unittest.TestCase):
    def setUp(self):
        self.export = yaml.safe_load((test_collect.ROOT / "template.yaml").read_text())["zabbix_export"]
        [self.template] = self.export["templates"]
        self.items = {item["key"]: item for item in self.template["items"]}

    def test_collector_contract_and_master_history(self):
        # Exercise all schema fields using the same fixtures as the runtime tests.
        fixture = test_collect.CollectorTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for stream in collect.STREAMS.values():
            fixture.ingest_fixture(stream)
        sample = fixture.collect()
        for key in ("pi_throttled_flags", "pi_throttle_now", "pi_throttle_since_boot", "pi_undervoltage_now"):
            sample["metrics"][key] = 0
        dependent = [i for i in self.items.values() if i.get("master_item", {}).get("key") == "corelight.stats"]
        paths = {}
        for item in dependent:
            preprocessing, *additional = item["preprocessing"]
            self.assertEqual(preprocessing["type"], "JSONPATH")
            self.assertEqual(preprocessing["error_handler"], "DISCARD_VALUE")
            [path] = preprocessing["parameters"]
            group, _, field = path.removeprefix("$.").partition(".")
            paths.setdefault(group, set()).add(field)
            if group == "historical":
                self.assertEqual([step["type"] for step in additional], ["DISCARD_UNCHANGED"])
            else:
                self.assertEqual(additional, [])
        for group in ("quality", "metrics"):
            self.assertEqual(paths[group], set(sample[group]))
        self.assertEqual(self.items["corelight.stats"]["history"], "0")
        self.assertEqual(paths["historical"], set(collect.FRESHNESS))
        self.assertIn("execution_ms", paths)
        self.assertIn("diagnostics", paths)
        for stream in collect.STREAMS:
            self.assertIn(f"{stream}.state", paths["sources"])
            self.assertIn(f"{stream}.event_at", paths["sources"])
            self.assertIn(f"{stream}.publication_delay_s", paths["sources"])
            self.assertEqual(set(sample["publication"][stream]), {"state"})
            self.assertIn(f"{stream}.state", paths["publication"])
            self.assertIn(f"{stream}.last_at", paths["publication"])

    def test_export_references_and_storage_owner(self):
        templates = [*self.export["template_groups"], self.template, *self.template["items"],
                     *self.template["dashboards"], *self.export["graphs"], *self.export["triggers"]]
        uuids = [UUID(entry["uuid"]) for entry in templates]
        self.assertEqual(len(uuids), len(set(uuids)))
        self.assertTrue(all(identifier.version == 4 for identifier in uuids))
        self.assertEqual(self.export["version"], "8.0")
        name = self.template["template"]
        macros = {m["macro"] for m in self.template["macros"]}
        referenced_macros = set(re.findall(r"\{\$CORELIGHT\.[A-Z.]+\}", (test_collect.ROOT / "template.yaml").read_text()))
        self.assertEqual(referenced_macros, macros)
        graph_names = {graph["name"] for graph in self.export["graphs"]}
        for graph in self.export["graphs"]:
            for entry in graph["graph_items"]:
                self.assertEqual(entry["item"]["host"], name)
                self.assertIn(entry["item"]["key"], self.items)
        for page in self.template["dashboards"][0]["pages"]:
            for widget in page["widgets"]:
                for field in widget["fields"]:
                    if field["type"] == "ITEM":
                        self.assertIn(field["value"]["key"], self.items)
                    if field["type"] == "GRAPH":
                        self.assertIn(field["value"]["name"], graph_names)
        self.assertFalse(any(key.startswith("vfs.fs.") for key in self.items))
        sampler = 'corelight.storage.filesystem["{$CORELIGHT.STORAGE.MOUNT}",used]'
        self.assertEqual(self.items[sampler]["delay"], "5m")
        self.assertEqual(self.items["corelight.storage.used"]["master_item"]["key"], sampler)
        self.assertEqual(self.items["corelight.storage.used_average"]["params"], "avg(//corelight.storage.used,10m)")
        self.assertIn("15m:now-1h", self.items["corelight.storage.growth"]["params"])
        self.assertIn("count(//corelight.storage.used,10m)>=2", self.items["corelight.storage.history_ready"]["params"])
        self.assertNotIn("system.localtime", self.items)
        self.assertNotIn("vm.memory.size[available]", self.items)
        self.assertNotIn("kernel.openfiles", self.items)
        self.assertNotIn("system.swap.size[,free]", self.items)
        for dest in ("utmstack", "humio"):
            receiver = self.items[f"corelight.export.last_received[{dest}]"]
            self.assertEqual(receiver["status"], "DISABLED")
            self.assertEqual(receiver["allowed_hosts"], "{$CORELIGHT.EXPORT." + dest.upper() + ".SENDERS}")


if __name__ == "__main__":
    unittest.main()
