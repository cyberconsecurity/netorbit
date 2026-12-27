// Browser test of the Atlas views on a dense synthetic network: node scripts/preview/atlas-check.js
// (needs playwright and a server on :8766, or on the address in NETORBIT_PREVIEW). SHOTS=<dir> saves screenshots.
const { chromium, webkit } = require("playwright");
const assert = require("node:assert");
const fs = require("node:fs");
const { version } = require("../../custom_components/netorbit/manifest.json");
const ENGINE = process.env.BROWSER === "webkit" ? "webkit" : "chromium";
const BASE = (process.env.NETORBIT_PREVIEW || "http://localhost:8766").replace(/\/+$/, "");
(async () => {
  const browser = await { chromium, webkit }[ENGINE].launch(process.env.BROWSER_PATH ? { executablePath: process.env.BROWSER_PATH } : {});
  const [width, height] = (process.env.ATLAS_VIEWPORT || "1920x1080").split("x").map(Number);
  const size = `${width}x${height}`;
  const measured = [];
  const page = await browser.newPage({ viewport: { width, height } });
  page.setDefaultTimeout(8000);
  page.on("pageerror", (e) => { console.error("PAGE ERROR", e.message); process.exitCode = 1; });
  const open = async (scenario) => {
    await page.goto(`${BASE}/scripts/preview/index.html?s=${scenario}`);
    await page.addStyleTag({ content: "body { max-width:none !important; }" });
    await page.locator("netorbit-card .atlas-view").waitFor();
  };
  const card = page.locator("netorbit-card"), graph = card.locator(".atlas-graph"), inspect = card.locator(".atlas-inspect"), panels = card.locator(".atlas-panels");
  const view = async (name) => { await card.locator(".atlas-view").selectOption(name); };
  const query = card.getByRole("searchbox", { name: "Search devices and interfaces" });
  const device = (name) => graph.locator(`.atlas-node-label[aria-label^="${name} ·"]`).first();
  const shot = async (name) => { if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${ENGINE}-${size}-${name}.png`, fullPage: true }); };
  // Geometry the reader depends on: boxes stay apart, wires stay out of boxes, labels stay inside, no raw IDs.
  const geometry = (name) => graph.locator("svg").evaluate((svg, label) => {
    const n = (e, a) => Number(e.getAttribute(a)), problems = [];
    const boxes = [...svg.querySelectorAll(".atlas-box")].map((e) => ({ x: n(e, "x"), y: n(e, "y"), w: n(e, "width"), h: n(e, "height"), i: e.dataset.box }));
    boxes.forEach((a, i) => boxes.slice(i + 1).forEach((b) => { if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) problems.push(`boxes ${a.i} and ${b.i} overlap`); }));
    for (const wire of svg.querySelectorAll(".atlas-wire:not(.inline) .wire-line")) {
      const points = wire.getAttribute("d").slice(1).split(" L").map((p) => p.split(",").map(Number));
      points.slice(1).forEach(([x2, y2], i) => {
        const [x1, y1] = points[i], l = Math.min(x1, x2), r = Math.max(x1, x2), t = Math.min(y1, y2), d = Math.max(y1, y2);
        if (x1 !== x2 && y1 !== y2) problems.push("wire is not square");
        for (const b of boxes) if (r > b.x + 1 && l < b.x + b.w - 1 && d > b.y + 1 && t < b.y + b.h - 1) problems.push(`wire crosses box ${b.i}`);
      });
    }
    svg.querySelectorAll(".atlas-node").forEach((node, i) => {
      const labels = [...node.querySelectorAll("text")].filter((text) => text.textContent.trim()).map((text) => ({
        text: text.textContent, ...Object.fromEntries(["x", "y", "width", "height"].map((key) => [key, text.getBBox()[key]])),
      }));
      labels.forEach((t, index) => {
        const b = boxes[i];
        if (t.x < b.x - 1 || t.x + t.width > b.x + b.w + 1 || t.y + t.height > b.y + b.h + 2) problems.push(`text "${t.text}" leaves its box`);
        if (/^(unifi|zabbix|proxmox|hub|tap):|if-index:/.test(t.text)) problems.push(`raw ID ${t.text}`);
        for (const other of labels.slice(index + 1)) {
          const overlapX = Math.min(t.x + t.width, other.x + other.width) - Math.max(t.x, other.x);
          const overlapY = Math.min(t.y + t.height, other.y + other.height) - Math.max(t.y, other.y);
          if (overlapX > 1 && overlapY > 1) problems.push(`labels "${t.text}" and "${other.text}" overlap`);
        }
      });
    });
    const scroll = svg.parentElement;
    const names = [...svg.querySelectorAll(".atlas-node-label text:first-of-type")];
    const font = names.map((text) => parseFloat(getComputedStyle(text).fontSize) * Math.hypot(text.getScreenCTM().a, text.getScreenCTM().b));
    const bounds = svg.getBoundingClientRect();
    if (label.includes("virtual") && bounds.height > 1800) problems.push("virtual host lanes expanded beyond 1800 CSS pixels");
    if (label === "dense logical selection" && boxes.length > 24) problems.push("a single matching route expanded unrelated routes");
    if (label.includes("physical") && Math.min(...font) < 12) problems.push("infrastructure label is below 12 CSS pixels");
    const scrolled = [false, false];
    if (label.includes("physical") && (bounds.width > scroll.clientWidth + 1 || bounds.height > scroll.clientHeight + 1)) {
      if (getComputedStyle(scroll).overflowX !== "auto" || getComputedStyle(scroll).overflowY !== "auto" ||
          scroll.tabIndex !== 0 || scroll.scrollWidth + 1 < bounds.width || scroll.scrollHeight + 1 < bounds.height) {
        problems.push("oversize diagram lacks readable scroll navigation");
      }
      const prior = [scroll.scrollLeft, scroll.scrollTop];
      scroll.scrollTo(0, 0);
      scroll.scrollTo(scroll.scrollWidth, scroll.scrollHeight);
      scrolled[0] = scroll.scrollLeft > 0;
      scrolled[1] = scroll.scrollTop > 0;
      if (bounds.width > scroll.clientWidth + 1 && !scrolled[0]) problems.push("diagram cannot be scrolled horizontally");
      if (bounds.height > scroll.clientHeight + 1 && !scrolled[1]) problems.push("diagram cannot be scrolled vertically");
      scroll.scrollTo(...prior);
    }
    const anchors = [...svg.querySelectorAll(".atlas-node")].reduce((count, node) => {
      const keys = [...node.querySelectorAll("[data-port]")].map((p) => p.dataset.port);
      return count + keys.length - new Set(keys).size;
    }, 0);
    if (anchors) problems.push(`${anchors} duplicate anchors`);
    return { name: label, problems, nodes: boxes.length, minLabelCssPx: Math.min(...font), duplicateAnchors: anchors,
      diagram: [Math.round(bounds.width), Math.round(bounds.height)], viewport: [scroll.clientWidth, scroll.clientHeight], scrolled };
  }, name).then((result) => {
    measured.push(result);
    assert.deepStrictEqual(result.problems, []);
  });

  await open("atlas");
  // Overview keeps the map, its layout choice and the edit mode.
  assert.ok(await card.locator("svg.map").isVisible());
  await card.locator('.lay button[data-l="tree"]').click();
  const chips = await card.locator(".head .chip").allTextContents();
  const positions = await card.evaluate((element) => element._pos);

  await view("physical");
  assert.strictEqual(await card.locator("svg.map").isVisible(), false);
  assert.strictEqual(await card.locator(".lay").isVisible(), false);
  await geometry("physical"); await shot("physical");
  const left = async (name) => Number(await device(name).locator("rect").getAttribute("x"));
  assert.ok(await left("Provider router") < await left("Edge firewall") && await left("Edge firewall") < await left("Core switch") && await left("Core switch") < await left("Rack switch"), "columns follow the hops");
  await device("Core switch").click();
  assert.match(await inspect.innerText(), /Core switch/);
  const faint = await graph.locator(".atlas-node:not(.in-focus)").count();
  assert.ok(faint > 0 && faint < await graph.locator(".atlas-node").count(), "selection highlights a path");
  await graph.locator('[data-kind="protocol_adjacency"]').first().focus();
  await page.keyboard.press("Enter");
  assert.ok(await inspect.locator("tbody tr").count() >= 2, "a merged link lists every observation");
  await inspect.getByRole("button", { name: "Clear selection" }).click();
  assert.strictEqual(await inspect.isVisible(), false);
  assert.match(await panels.innerText(), /Shed switch[\s\S]*Only the name matches/);
  await query.fill("patio");
  assert.ok(await device("Patio AP").isVisible());
  assert.strictEqual(await device("Den AP").count(), 0);
  await query.fill("");

  await view("virtual");
  await geometry("virtual"); await shot("virtual");
  assert.strictEqual(await graph.locator(".atlas-lane").count(), 3);
  const boxes = await graph.locator(".atlas-box").count();
  await graph.getByRole("button", { name: "Collapse node-a", exact: true }).click();
  assert.ok(await graph.locator(".atlas-box").count() < boxes);
  await graph.getByRole("button", { name: "Expand node-a", exact: true }).click();
  assert.strictEqual(await graph.locator(".atlas-box").count(), boxes);
  await graph.getByRole("button", { name: "Show guests of vmbr0", exact: true }).first().click();
  await graph.getByRole("button", { name: "Hide guests of vmbr0", exact: true }).first().click();
  assert.match(await graph.innerText(), /\d guests hidden/);
  await graph.getByRole("button", { name: "Show guests of vmbr0", exact: true }).first().click();
  await query.fill("198.51.100.22");
  assert.deepStrictEqual(await graph.locator(".atlas-node-label text:first-of-type").allTextContents().then((t) => t.filter((x) => /Metrics|Directory/.test(x))), ["Metrics"]);
  assert.ok(await device("eno1").isVisible(), "a guest keeps its path to the cable");
  await query.fill("");

  await view("monitoring");
  await geometry("monitoring"); await shot("monitoring");
  for (const text of ["Copy configured, no cable", "Unused output", "Corelight sensor, direct"]) assert.ok((await graph.innerText()).includes(text), text);
  assert.match(await panels.innerText(), /1 of 3 directions seen/);
  assert.match(await device("node-a · enp1s0").getAttribute("aria-label"), /Link up/);
  const capture = panels.locator("details").filter({ has: page.locator("summary", { hasText: "lab-tap · M1" }) });
  assert.strictEqual(await capture.locator("dl").isVisible(), false);
  await capture.locator("summary").click();
  const captureText = await capture.innerText();
  assert.match(captureText, /TAP output link\s+Unverified[\s\S]*Receiving interface link[\s\S]*Up/);
  assert.match(captureText, /Configured virtual path[\s\S]*vmbr8[\s\S]*Observed ingress[\s\S]*RX observed/);
  assert.ok(await capture.locator("dl").evaluate((node) => node.scrollWidth <= node.clientWidth + 1), "evidence fits the viewport");
  await device("Packet sensor").click();
  assert.ok(await graph.locator('.in-focus[data-kind="monitor_copy"]').count() === 2, "the capture path is highlighted back to both pairs");

  await view("wireless");
  await geometry("wireless");
  assert.ok(await graph.locator('[data-kind="wireless_uplink"]').count() > 0, "wireless mesh uplink");
  const apGroup = graph.locator("[data-group]").first();
  await apGroup.click();
  assert.ok(await graph.locator('[data-kind="endpoint_reachability"]').count() > 0, "selected AP shows client associations");
  await apGroup.click();
  await page.evaluate(() => window.pushHass());
  assert.strictEqual(await graph.locator('[data-kind="endpoint_reachability"]').count(), 0, "poll leaves AP group collapsed");
  await panels.locator("details.atlas-ap summary").first().click();
  const ap = await panels.locator("details.atlas-ap").first().innerText();
  for (const text of ["5 GHz", "VLAN 30", "dBm", "Not reported"]) assert.ok(ap.includes(text), text);
  await shot("wireless");

  await view("performance");
  assert.strictEqual(await graph.isVisible(), false);
  const findings = card.getByRole("table", { name: "Performance findings", exact: true });
  assert.ok(await findings.isVisible());
  assert.match(await findings.innerText(), /Port 4.*Receive errors/s);
  await shot("performance-findings");
  await card.getByRole("button", { name: "Show troubleshooting topology" }).click();
  await geometry("performance"); await shot("performance");
  assert.strictEqual(await graph.locator(".atlas-box.overlay-problem").count(), 1, "default Performance is infrastructure");
  assert.strictEqual(await graph.locator(".atlas-wire.load-high").count(), 1);
  await card.getByRole("combobox", { name: "Performance scope" }).selectOption("device");
  await query.fill("Log store");
  assert.ok(await device("Log store").isVisible(), "device scope includes monitored guests");
  await query.fill("");
  await card.getByRole("combobox", { name: "Performance scope" }).selectOption("infrastructure");
  await page.evaluate(() => { window.replies = { metric_history: () => ({ status: "success", points: Array.from({ length: 40 }, (_, i) => [1790000000 + i * 60, 20 + i % 9]), samples: 40, averaged: false }) }; });
  await device("Core switch").click();
  for (const text of ["Port 4 runs above 90%", "12.4 pps", "3.1 pps", "Physical ports"]) assert.ok((await inspect.innerText()).includes(text), text);
  await inspect.locator("[data-hours]").selectOption("24");
  await inspect.getByRole("button", { name: "History" }).first().click();
  await inspect.locator(".atlas-trend.wide").waitFor();
  const asked = await page.evaluate(() => window.calls[window.calls.length - 1]);
  assert.strictEqual(asked[1], "metric_history");
  assert.strictEqual(asked[2].hours, 24);
  await page.evaluate(() => {
    window.replies.metric_history = ({ item_id }) => {
      const value = item_id === "120" ? 210000 : 0;
      return { status: "success", points: [[1790000000, value], [1790000060, value]], samples: 2, averaged: false,
        summary: { latest: value, minimum: value, average: value, maximum: value } };
    };
  });
  await inspect.getByRole("button", { name: "Combined RX/TX" }).first().click();
  const combined = inspect.locator(".atlas-history").filter({ hasText: "Receive and transmit history" });
  await combined.locator(".atlas-series.tx").waitFor({ state: "attached" });
  assert.match(await combined.locator(".atlas-series.tx").getAttribute("d"), /^M\d+,127\b/);
  assert.notStrictEqual(await combined.locator(".atlas-series:not(.tx)").getAttribute("d"), await combined.locator(".atlas-series.tx").getAttribute("d"));
  await combined.getByRole("button", { name: "Dismiss history chart" }).click();
  assert.strictEqual(await combined.count(), 0);
  await inspect.getByRole("button", { name: "RX errors history" }).first().click();
  await inspect.locator(".atlas-history").filter({ hasText: "Port 4 incoming errors" }).locator(".atlas-series").waitFor({ state: "attached" });
  await panels.locator("[data-map-host]").nth(1).selectOption("hub:core");
  await panels.locator("[data-map-save]").nth(1).click();
  const saved = await page.evaluate(() => window.calls[window.calls.length - 1]);
  assert.strictEqual(saved[1], "update_hub");
  assert.match(saved[2].fields["Zabbix host ID"], /^\d+$/);

  await view("security");
  await shot("security");
  assert.strictEqual(await graph.isVisible(), false);
  assert.strictEqual(await panels.locator(".atlas-threat:not(.closed)").count(), 2);
  assert.strictEqual((await panels.locator(".atlas-threats").innerText()).includes("Port 4"), false, "operational problems stay out");
  await page.evaluate(() => {
    const links = [
      ["isp:provider", null, "tap:lab-tap", "1A", "physical_cabling"],
      ["tap:lab-tap", "1A", "tap:lab-tap", "1B", "tap_forwarding"],
      ["tap:lab-tap", "1B", "hub:gateway", "wan1", "physical_cabling"],
      ["hub:gateway", "lan1", "hub:core", "Port 1", "protocol_adjacency"],
    ];
    const hops = links.map(([source_device, source_interface, destination_device, destination_interface, relationship]) =>
      ({ source_device, destination_device, source_interface, destination_interface, relationship,
        classification: "confirmed", freshness: "current", vlan_ids: [] }));
    window.replies.trace_path = () => ({ status: "candidate", paths: [{ hops, unknowns: ["forwarding_policy_unverified"] }] });
  });
  await panels.locator(".atlas-threat:not(.closed) > summary").first().click();

  await panels.locator(".atlas-paths").waitFor();
  assert.match(await panels.locator(".atlas-paths").innerText(), /Candidate path from topology evidence[\s\S]*Edge firewall · lan1[\s\S]*Firewall policy is not checked/);
  const path = await panels.locator(".atlas-paths ol").innerText();
  assert.match(path, /Provider router[\s\S]*lab-tap · 1A[\s\S]*lab-tap · 1B[\s\S]*Edge firewall · wan1/);
  assert.doesNotMatch(path, /Packet sensor|Copy configured/);
  assert.match(await panels.locator(".atlas-threat[open]").innerText(), /Log store[\s\S]*Reported by[\s\S]*packet-sensor/);
  await panels.locator(".atlas-threat[open] > summary").click();
  await page.evaluate(() => window.pushHass());
  assert.strictEqual(await panels.locator(".atlas-threat[open]").count(), 0);
  await card.locator(".atlas-tracer > summary").click();
  await card.getByRole("combobox", { name: "Path from" }).fill("Edge firewall");
  await card.getByRole("combobox", { name: "Path to" }).fill("Core switch");
  await card.getByRole("button", { name: "Trace path" }).click();
  await card.locator(".atlas-trace-out ol").waitFor();

  await view("logical");
  assert.strictEqual(await card.locator("svg.map").isVisible(), false);
  await graph.getByRole("button", { name: "Expand Interfaces", exact: true }).click();
  await graph.getByRole("button", { name: "Expand Routes", exact: true }).click();
  await geometry("logical");
  assert.ok(await graph.locator('[data-kind="logical_route"]').count() >= 1);
  assert.strictEqual(await card.locator(".atlas-results details").count(), 4);
  await shot("logical");
  await view("overview");
  assert.ok(await card.locator('.lay button[data-l="tree"]').evaluate((b) => b.classList.contains("on")), "the saved layout is kept");
  assert.deepStrictEqual(await card.evaluate((element) => element._pos), positions);
  assert.deepStrictEqual(await card.locator(".head .chip").allTextContents(), chips);
  await shot("overview");

  // A state update must not move the reader's place, close sections or drop a choice.
  await view("performance");
  await device("Core switch").click();
  await panels.locator("[data-map-host]").first().selectOption("hub:core");
  await page.evaluate(() => window.pushHass());
  assert.strictEqual(await panels.locator("[data-map-host]").first().inputValue(), "hub:core");
  assert.ok(await inspect.isVisible());

  await open("atlasdense");
  await card.evaluate((element) => {
    element._config.collector_maintenance = { "unifi_ports:spare": "Scheduled controller maintenance" };
    element._renderAtlas(true);
  });
  assert.equal(await card.locator(".atlas-build summary").innerText(), `Backend ${version} · Card ${version}`);
  await card.locator(".atlas-build summary").click();
  assert.match(await card.locator(".atlas-build").innerText(), /Last successful refresh[\s\S]*Collector/);
  const status = card.locator(".atlas-build");
  assert.strictEqual(await status.getByRole("row").filter({ hasText: "zabbix_hosts" }).count(), 1);
  assert.match(await status.getByRole("row").filter({ hasText: "unifi_ports:spare" }).innerText(), /failed[\s\S]*Maintenance Scheduled controller maintenance/);
  assert.match(await status.getByRole("row").filter({ hasText: "zabbix_items" }).innerText(), /partial[\s\S]*next inventory batches/);
  await card.locator(".atlas-build summary").click();
  assert.ok(await card.locator("svg.map").isVisible(), "dense Overview");
  await card.getByRole("button", { name: "Search topology" }).click();
  await query.fill("Example console");
  assert.match(await card.locator(".atlas-results").innerText(), /Example console · Gaming endpoint[\s\S]*attachment unresolved/);
  assert.match(await panels.getByRole("table", { name: "Site membership" }).innerText(), /Remote site AP[\s\S]*remote/i);
  await query.fill("");
  await view("physical");
  assert.ok(await graph.locator(".atlas-box").count() < 40, "150 endpoints remain grouped");
  await geometry("dense physical");
  const relationships = await card.evaluate((element) => {
    const { nodes, edges } = element._atlasGraphModel;
    const between = (a, b) => edges.filter((edge) => [edge.from.key, edge.to.key].includes(a) && [edge.from.key, edge.to.key].includes(b));
    const uplink = nodes.find((node) => node.label === "Hallway AP");
    const bypass = between("hub:gateway", "unifi:00:00:5e:00:53:5a");
    const switched = edges.filter((edge) => (edge.from.label === "Rack switch" || edge.to.label === "Rack switch")
      && (edge.from.label === "label-printer" || edge.to.label === "label-printer"));
    return { endpoints: element._entities().filter((state) => state.attributes.topology_role === "endpoint").length,
      expanded: nodes.filter((node) => /^Lab endpoint/.test(node.label)).length, groups: nodes.filter((node) => node.label === "Learned endpoints").length,
      manual: nodes.some((node) => node.label === "Backup provider handoff" && !node.unresolved), bypass: bypass.length,
      inlinePairs: nodes.filter((node) => node.chassis).length, passedController: edges.some((edge) => edge.passed.some((row) => row.relationship_type === "controller_uplink")),
      uplinkAnchors: [...uplink.ports.keys()], switchLinkCount: switched.length,
      learnedAsCable: edges.some((edge) => edge.kind === "physical_cabling" && edge.observations.some((row) => row.relationship_type === "mac_reachability")) };
  });
  assert.ok(relationships.endpoints >= 145 && relationships.endpoints <= 160, JSON.stringify(relationships));
  assert.deepStrictEqual({ ...relationships, endpoints: 150, groups: 4 }, { endpoints: 150, expanded: 0, groups: 4, manual: true, bypass: 0, inlinePairs: 2,
    passedController: true, uplinkAnchors: ["uplink", "Wi-Fi clients"], switchLinkCount: 1, learnedAsCable: false });
  await query.fill("Example console");
  assert.match(await device("Example console").getAttribute("aria-label"), /attachment unresolved/i);
  assert.strictEqual(await graph.locator(".atlas-wire").count(), 0);
  await query.fill("");
  measured.push({ relationships });
  const learned = graph.getByRole("button", { name: "Expand Learned endpoints" }).first();
  await learned.click();
  assert.ok(await graph.locator(".atlas-node-label[aria-label^='Lab endpoint']").count() > 0);
  await graph.getByRole("button", { name: "Collapse Learned endpoints" }).first().click();
  await page.evaluate(() => window.pushHass());
  assert.strictEqual(await graph.locator(".atlas-node-label[aria-label^='Lab endpoint']").count(), 0);
  await shot("physical-dense");
  await view("logical");
  assert.ok(await graph.locator(".atlas-box").count() < 10);
  await geometry("dense logical initial");
  await graph.getByRole("button", { name: "Expand Routes", exact: true }).click();
  assert.ok(await graph.locator(".atlas-box").count() < 18);
  await query.fill("198.18.4.212/30");
  await device("198.18.4.212/30").click();
  await graph.getByRole("button", { name: "Fit selection" }).click();
  await geometry("dense logical selection");
  assert.ok(Number(await graph.locator("svg").getAttribute("data-atlas-scale")) >= 0.72);
  assert.match(await inspect.innerText(), /198.18.4.212\/30[\s\S]*Next hop 198.51.100.1/);
  await shot("logical-focused");
  await query.fill("");
  const logical = await card.evaluate((element) => {
    const model = element._atlasGraphModel;
    return model.edges.some((edge) => edge.kind === "logical_dependency" && edge.from.key === "hub:gateway" && edge.to.key === "hub:core");
  });
  assert.ok(logical, "FortiLink connects the managed switch");
  await query.fill("Branch VPN");
  const tunnel = await card.evaluate((element) => {
    const { nodes, edges } = element._atlasGraphModel;
    return { vdom: nodes.some((node) => node.role === "Virtual domain" && node.label === "branch"),
      tunnel: nodes.some((node) => node.role === "VPN or tunnel interface"),
      kinds: [...new Set(edges.map((edge) => edge.kind))].sort() };
  });
  assert.ok(tunnel.vdom && tunnel.tunnel);
  for (const kind of ["logical_route", "logical_zone", "logical_segment"]) assert.ok(tunnel.kinds.includes(kind), JSON.stringify(tunnel));
  measured.push({ logical: tunnel });
  await query.fill("branch-member");
  assert.strictEqual(await graph.locator('[data-kind="logical_hardware_switch"]').count(), 1);
  await query.fill("site-tunnel");
  assert.match(await device("site-tunnel").getAttribute("aria-label"), /Peer 203.0.113.254.*Operational state unknown/);
  await query.fill("");
  for (const name of ["virtual", "wireless", "monitoring"]) {
    await view(name);
    assert.ok(await graph.locator("svg").isVisible(), `dense ${name} graph`);
    await geometry(`dense ${name}`);
    if (name === "wireless") {
      const peer = await card.evaluate((el) => el._atlasGraphModel.edges.filter((edge) => edge.to.key === "unifi:remote-ap")
        .map((edge) => [edge.from.key, edge.kind, edge.p.key]));
      assert.deepStrictEqual(peer, [["unifi:remote-switch", "controller_uplink", "Port 6"]]);
    }
    if (name === "monitoring") {
      const output = panels.locator("details").filter({ has: page.locator("summary", { hasText: "lab-tap · M4" }) });
      await output.locator("summary").click();
      assert.match(await output.innerText(), /Archive publication[\s\S]*On schedule[\s\S]*Source inspection[\s\S]*Incomplete/);
      assert.doesNotMatch(await output.innerText(), /Receiver ingestion|Receipt reported/);
      await panels.locator("summary", { hasText: "Corelight sensor: Packet sensor" }).click();
      const receiver = panels.getByRole("table", { name: "Corelight receivers" });
      assert.match(await receiver.innerText(), /UTMStack[\s\S]*Fresh/);
      await panels.locator("summary", { hasText: "Corelight sensor: Second sensor" }).click();
      assert.match(await panels.innerText(), /FortiGate SPAN[\s\S]*Second sensor[\s\S]*Receiver probe[\s\S]*Receiver ingestion is unverified/);
    }
  }
  await view("performance");
  assert.strictEqual(await graph.isVisible(), false);
  assert.match(await card.getByRole("table", { name: "Managed FortiSwitches" }).innerText(), /Office switch[\s\S]*FortiSwitch measurements unavailable/);
  await card.getByRole("table", { name: "Performance findings", exact: true }).getByRole("button", { name: "Core switch" }).first().click();
  const total = inspect.locator('details[data-keep="Port 4:zabbix-counters"]');
  await total.locator(":scope > summary").click();
  assert.ok(await total.getByText("9007199254740993 packets", { exact: true }).isVisible());
  const internal = inspect.locator('details[data-keep="internal-interfaces"]');
  await internal.locator(":scope > summary").click();
  await internal.getByText("Logical interface counters").click();
  for (const total of ["18446744073709551615", "9007199254740993"]) assert.ok(await internal.getByText(total, { exact: true }).isVisible());
  await internal.locator(":scope > summary").click();
  await view("overview"); await view("performance");
  await card.getByRole("table", { name: "Performance findings", exact: true }).getByRole("button", { name: "Core switch" }).first().click();
  await page.evaluate(() => window.pushHass());
  assert.ok(await internal.evaluate((element) => !element.open), "dismissed internal interface panel stays closed");
  await view("security");
  assert.strictEqual(await graph.isVisible(), false);
  assert.strictEqual(await panels.locator(".atlas-threat[open]").count(), 0);
  const unattributed = panels.locator(".atlas-threat").filter({ hasText: "Unattributed connection" });
  await unattributed.locator(":scope > summary").click();
  assert.match(await unattributed.innerText(), /NAT attribution is unresolved/);
  assert.doesNotMatch(await unattributed.innerText(), /Unrelated gateway peer|203\.0\.113\.241|Other detections at these endpoints/);

  await open("atlasquiet");
  await view("security");
  assert.match(await panels.innerText(), /No active security detections[\s\S]*Not configured/);
  await view("performance");
  assert.match(await panels.innerText(), /sensor restarted/);
  // A phone: the page itself never scrolls sideways.
  await page.setViewportSize({ width: 400, height: 860 });
  for (const name of ["physical", "logical", "virtual", "wireless", "monitoring", "performance", "security"]) {
    await view(name);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${name} fits a phone`);
  }
  await view("physical");
  const fit = graph.getByRole("button", { name: "Fit diagram", exact: true });
  if (await fit.count()) await fit.click();
  const fitWidth = await graph.locator("svg").evaluate((svg) => svg.getBoundingClientRect().width);
  const viewport = await graph.locator(".atlas-graph-scroll").evaluate((element) => element.clientWidth);
  assert.ok(fitWidth <= viewport + 1, "the complete diagram fits the viewport");
  await graph.getByRole("button", { name: "Zoom in", exact: true }).click();
  assert.ok(await graph.locator("svg").evaluate((svg) => svg.getBoundingClientRect().width) > fitWidth, "zoom increases fitted size");
  await browser.close();
  if (process.env.SHOTS) fs.writeFileSync(`${process.env.SHOTS}/${ENGINE}-${size}-measurements.json`, JSON.stringify(measured, null, 2));
  console.log(`atlas views ok in ${ENGINE} at ${size}`, JSON.stringify(measured));
})().catch((error) => { console.error(error); process.exit(1); });
