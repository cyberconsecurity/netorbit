// Browser test of the Atlas views on a dense synthetic network: node scripts/preview/atlas-check.js
// (needs playwright and a server on :8766, or on the address in NETORBIT_PREVIEW). SHOTS=<dir> saves screenshots.
const { chromium, webkit } = require("playwright");
const assert = require("node:assert");
const ENGINE = process.env.BROWSER === "webkit" ? "webkit" : "chromium";
const BASE = (process.env.NETORBIT_PREVIEW || "http://localhost:8766").replace(/\/+$/, "");
(async () => {
  const browser = await { chromium, webkit }[ENGINE].launch(process.env.BROWSER_PATH ? { executablePath: process.env.BROWSER_PATH } : {});
  const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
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
  const shot = async (name) => { if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/${ENGINE}-${name}.png`, fullPage: true }); };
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
    svg.querySelectorAll(".atlas-node").forEach((node, i) => node.querySelectorAll("text").forEach((text) => {
      const t = text.getBBox(), b = boxes[i];
      if (t.x < b.x - 1 || t.x + t.width > b.x + b.w + 1 || t.y + t.height > b.y + b.h + 2) problems.push(`text "${text.textContent}" leaves its box`);
      if (/^(unifi|zabbix|proxmox|hub|tap):|if-index:/.test(text.textContent)) problems.push(`raw ID ${text.textContent}`);
    }));
    return problems.map((p) => `${label}: ${p}`);
  }, name).then((problems) => assert.deepStrictEqual(problems, []));

  await open("atlas");
  // Overview keeps the map, its layout choice and the edit mode.
  assert.ok(await card.locator("svg.map").isVisible());
  await card.locator('.lay button[data-l="tree"]').click();
  const chips = await card.locator(".head .chip").allTextContents();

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
  const captureCells = await panels.getByRole("row").filter({ hasText: "lab-tap · M1" }).locator("td").allTextContents();
  assert.match(captureCells[3], /Not reported/);
  assert.match(captureCells[4], /Up/);
  assert.match(captureCells[6], /RX observed/);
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
    window.replies.metric_history = () => ({
      status: "success", points: [[1790000000, 0], [1790000060, 0]], samples: 2, averaged: false,
      summary: { latest: 0, minimum: 0, average: 0, maximum: 0 },
    });
  });
  await inspect.getByRole("button", { name: "Combined RX/TX" }).first().click();
  const combined = inspect.locator(".atlas-history").filter({ hasText: "Receive and transmit history" });
  await combined.locator(".atlas-series.tx").waitFor({ state: "attached" });
  assert.match(await combined.locator(".atlas-series.tx").getAttribute("d"), /^M\d+,127\b/);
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
  assert.strictEqual(await graph.locator('svg[data-view="security"]').isVisible(), true);
  assert.strictEqual(await panels.locator(".atlas-threat:not(.closed)").count(), 2);
  assert.strictEqual((await panels.locator(".atlas-threats").innerText()).includes("Port 4"), false, "operational problems stay out");
  await page.evaluate(() => { window.replies.trace_path = () => ({ status: "candidate", paths: [{ hops: [{ source_device: "hub:gateway", destination_device: "hub:core", source_interface: "lan1", destination_interface: "Port 1", relationship: "protocol_adjacency", classification: "confirmed", freshness: "current", vlan_ids: [] }], unknowns: ["forwarding_policy_unverified"] }] }); });
  await panels.locator(".atlas-threat:not(.closed) > summary").first().click();
  await panels.getByRole("button", { name: "Show a possible network path" }).first().click();
  await panels.locator(".atlas-paths").waitFor();
  assert.match(await panels.locator(".atlas-paths").innerText(), /Candidate path from topology evidence[\s\S]*Edge firewall · lan1[\s\S]*Firewall policy is not checked/);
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
  await card.locator(".atlas-build summary").click();
  assert.match(await card.locator(".atlas-build").innerText(), /Backend 2026\.12\.0rc12 · Card 2026\.12\.0rc12[\s\S]*Last successful refresh[\s\S]*Collector/);
  await card.locator(".atlas-build summary").click();
  assert.ok(await card.locator("svg.map").isVisible(), "dense Overview");
  await view("physical");
  assert.ok(await graph.locator(".atlas-box").count() < 40, "150 endpoints remain grouped");
  await geometry("dense physical");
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
  for (const name of ["virtual", "wireless", "monitoring", "performance", "security"]) {
    await view(name);
    assert.ok(await graph.locator("svg").isVisible(), `dense ${name} graph`);
    await geometry(`dense ${name}`);
  }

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
  console.log(`atlas views ok in ${ENGINE}`);
})().catch((error) => { console.error(error); process.exit(1); });
