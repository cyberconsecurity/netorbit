// Layout tests for the card. Run with: node --test tests/card.test.js
const test = require("node:test");
const assert = require("node:assert");
// Minimal browser stand-ins so the card file can load under Node.
globalThis.HTMLElement = class {};
globalThis.customElements = { get: () => undefined, define: (name, cls) => { globalThis.NetOrbitCard = cls; } };
globalThis.window = globalThis;
console.info = () => {};
const { netorbitLayout, netorbitBalloonLayout, netorbitFocus, netorbitDraw, noPrivateMac } = require("../custom_components/netorbit/frontend/netorbit-card.js");

function model(hubDefs, devCounts) {
  const hubs = {};
  hubDefs.forEach(([key, parent]) => (hubs[key] = { key, parent, label: key }));
  const devices = [];
  Object.entries(devCounts).forEach(([hub, n]) => {
    for (let i = 0; i < n; i++) devices.push({ key: `${hub}-d${i}`, link: hub, label: `${hub} ${i}` });
  });
  return { hubs, devices, root: hubDefs[0][0] };
}

function dist(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

test("every device and hub gets a position", () => {
  const m = model([["r", null], ["sw", "r"], ["ap1", "sw"], ["ap2", "sw"], ["mesh", "r"]], { r: 2, sw: 3, ap1: 10, ap2: 7, mesh: 4 });
  const L = netorbitLayout(m);
  for (const d of m.devices) assert.ok(L.pos[d.key], d.key);
  for (const k of Object.keys(m.hubs)) assert.ok(L.pos[k], k);
});

test("devices do not overlap", () => {
  const m = model([["r", null], ["a", "r"], ["b", "r"]], { r: 5, a: 30, b: 25 });
  const L = netorbitLayout(m);
  const pts = m.devices.map((d) => L.pos[d.key]);
  for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) assert.ok(dist(pts[i], pts[j]) > 30);
});

test("deeper hubs sit further out than their parents", () => {
  const m = model([["r", null], ["sw", "r"], ["ap", "sw"], ["rep", "ap"]], { rep: 3 });
  const L = netorbitLayout(m);
  const c = L.pos.r;
  assert.ok(dist(c, L.pos.ap) > dist(c, L.pos.sw));
  assert.ok(dist(c, L.pos.rep) > dist(c, L.pos.ap));
  assert.ok(dist(c, L.pos.rep) < 370);
});

test("flat network with only a router", () => {
  const m = model([["r", null]], { r: 12 });
  const L = netorbitLayout(m);
  assert.strictEqual(Object.keys(L.pos).length, 13);
});

test("unknown parent and cycles fall back to the root", () => {
  const m = model([["r", null], ["x", "missing"], ["y", "z"], ["z", "y"]], { x: 1, y: 1, z: 1 });
  m.devices.push({ key: "orphan", link: "nowhere", label: "orphan" });
  const L = netorbitLayout(m);
  for (const k of ["x", "y", "z", "orphan"]) assert.ok(L.pos[k], k);
});

test("large networks stagger device rings", () => {
  const m = model([["r", null], ["a", "r"]], { a: 120 });
  const L = netorbitLayout(m);
  const radii = new Set(m.devices.map((d) => Math.round(L.pos[d.key].r)));
  assert.strictEqual(radii.size, 2);
});

// ---------------------------------------------------------------- balloon layout and branches

// A chain of switches, each feeding the next, plus two busy access points off the router.
function chain() {
  return model(
    [["r", null], ["ap1", "r"], ["ap2", "r"], ["s1", "r"], ["s2", "s1"], ["s3", "s2"], ["s4", "s3"], ["s5", "s4"], ["ap3", "s5"], ["side", "s1"]],
    { ap1: 16, ap2: 10, s1: 3, s2: 1, s3: 1, s4: 1, s5: 1, ap3: 6, side: 2 }
  );
}

test("balloon: every hub and device gets a position, each device on a ring round its own hub", () => {
  const m = chain();
  const L = netorbitBalloonLayout(m);
  for (const k of Object.keys(m.hubs)) assert.ok(L.pos[k], k);
  for (const d of m.devices) {
    const p = L.pos[d.key], h = L.pos[d.link];
    assert.ok(p, d.key);
    assert.strictEqual(p.hub, d.link);
    assert.ok(Math.abs(p.ox - h.x) < 0.05 && Math.abs(p.oy - h.y) < 0.05, `${d.key} ring centre is its hub`);
    assert.ok(Math.abs(dist(p, h) - p.r) < 0.5, `${d.key} sits on its ring`);
  }
});

test("balloon: nothing overlaps, across branches too", () => {
  const m = chain();
  const L = netorbitBalloonLayout(m);
  const devs = m.devices.map((d) => L.pos[d.key]);
  const hubs = Object.keys(m.hubs).map((k) => L.pos[k]);
  for (let i = 0; i < devs.length; i++) for (let j = i + 1; j < devs.length; j++) assert.ok(dist(devs[i], devs[j]) > 30, `devices ${i} and ${j}`);
  for (let i = 0; i < hubs.length; i++) for (let j = i + 1; j < hubs.length; j++) assert.ok(dist(hubs[i], hubs[j]) > 70, `hubs ${i} and ${j}`);
  for (const d of devs) for (const h of hubs) assert.ok(dist(d, h) > 45, "device clear of every hub");
});

test("balloon: branches pulled in towards the middle still never overlap, in a large random network", () => {
  let seed = 7;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const defs = [["r", null]];
  const counts = { r: 3 };
  for (let i = 0; i < 18; i++) { defs.push([`h${i}`, i < 4 ? "r" : `h${Math.floor(rnd() * i)}`]); counts[`h${i}`] = Math.floor(rnd() * 12); }
  const m = model(defs, counts);
  const L = netorbitBalloonLayout(m);
  const devs = m.devices.map((d) => L.pos[d.key]);
  const hubs = Object.keys(m.hubs).map((k) => L.pos[k]);
  for (let i = 0; i < devs.length; i++) for (let j = i + 1; j < devs.length; j++) assert.ok(dist(devs[i], devs[j]) > 30, `devices ${i} and ${j}`);
  for (let i = 0; i < hubs.length; i++) for (let j = i + 1; j < hubs.length; j++) assert.ok(dist(hubs[i], hubs[j]) > 70, `hubs ${i} and ${j}`);
  for (const d of devs) for (const h of hubs) assert.ok(dist(d, h) > 45, "device clear of every hub");
});

test("balloon: a chain of switches grows a step at a time, not doubling", () => {
  const steps = (n) => {
    const defs = [["r", null]];
    const counts = {};
    for (let i = 1; i <= n; i++) { defs.push([`s${i}`, i === 1 ? "r" : `s${i - 1}`]); counts[`s${i}`] = 1; }
    const L = netorbitBalloonLayout(model(defs, counts));
    for (let i = 2; i <= n; i++) assert.ok(dist(L.pos[`s${i}`], L.pos[`s${i - 1}`]) < 400, `step ${i}`);
    return Math.max(L.view.w, L.view.h);
  };
  // Twice the switches makes a map roughly twice as long, not many times longer.
  assert.ok(steps(8) < steps(4) * 2.6);
});

test("balloon: the view holds everything and has the card's shape", () => {
  for (const aspect of [0.8, 1.5, 2.2]) {
    const m = chain();
    const L = netorbitBalloonLayout(m, { aspect });
    const v = L.view;
    assert.ok(v.w / v.h >= aspect - 0.01, `aspect ${aspect}`);
    for (const p of Object.values(L.pos)) assert.ok(p.x > v.x && p.x < v.x + v.w && p.y > v.y && p.y < v.y + v.h);
  }
});

test("balloon: unknown parents, loops, a big access point and a bare router all work", () => {
  const m = model([["r", null], ["x", "missing"], ["y", "z"], ["z", "y"], ["big", "r"]], { x: 1, y: 1, z: 1, big: 120 });
  m.devices.push({ key: "orphan", link: "nowhere", label: "orphan" });
  const L = netorbitBalloonLayout(m);
  for (const k of ["x", "y", "z", "big", "orphan"]) assert.ok(L.pos[k], k);
  const big = m.devices.filter((d) => d.link === "big").map((d) => L.pos[d.key]);
  for (let i = 1; i < big.length; i++) assert.ok(dist(big[i], big[i - 1]) > 30);
  const bare = netorbitBalloonLayout(model([["r", null]], {}));
  assert.ok(bare.pos.r && bare.view.w > 0);
});

test("balloon: drawn labels run out from the device's own hub", () => {
  const m = chain();
  const D = netorbitDraw(m, {}, { layout: "balloon" });
  assert.ok(D.view, "the balloon map says what part of the map to show");
  for (const l of D.scene.devLabels) {
    const d = m.devices.find((x) => x.key === l.k);
    const hub = D.pos[d.link], dev = D.pos[d.key];
    assert.ok(dist(l, hub) > dist(dev, hub), `${d.key} label beyond its device`);
  }
  assert.strictEqual(netorbitDraw(m, {}, {}).view, null, "the radial map keeps its fixed view");
});

test("a branch on its own: the hub becomes the middle, with only what is below it", () => {
  const m = chain();
  m.internet = { key: "internet", status: "online" };
  const f = netorbitFocus(m, "s2");
  assert.strictEqual(f.root, "s2");
  assert.strictEqual(f.hubs.s2.parent, null);
  // The branch, plus the hub above it as the way back up: hanging off the middle hub, without its own devices.
  assert.deepStrictEqual(Object.keys(f.hubs).sort(), ["ap3", "s1", "s2", "s3", "s4", "s5"]);
  assert.strictEqual(f.hubs.s1.kind, "uphub");
  assert.strictEqual(f.hubs.s1.parent, "s2");
  assert.strictEqual(f.up, "s1");
  assert.ok(f.devices.every((d) => f.hubs[d.link] && d.link !== "s1"));
  assert.strictEqual(f.devices.length, 1 + 1 + 1 + 1 + 6);
  assert.deepStrictEqual(f.path, ["r", "s1", "s2"]);
  // A branch straight off the router has the router as its way up.
  const top = netorbitFocus(m, "s1");
  assert.strictEqual(top.hubs.r.kind, "uphub");
  assert.strictEqual(top.up, "r");
  assert.strictEqual(m.hubs.r.kind, undefined, "the whole map's hubs are copied, not changed");
  assert.strictEqual(f.internet, null);
  assert.strictEqual(m.hubs.s2.parent, "s1", "the whole map is left as it was");
  // The root, or a hub that isn't there, is the whole map.
  assert.strictEqual(netorbitFocus(m, "r"), m);
  assert.strictEqual(netorbitFocus(m, "gone"), m);
  assert.strictEqual(netorbitFocus(m, null), m);
  // Both layouts draw a branch.
  assert.ok(netorbitBalloonLayout(f).pos.ap3);
  assert.ok(netorbitLayout(f).pos.ap3);
});

test("devices are grouped by type from their icon", () => {
  const { noGroupFor } = require("../custom_components/netorbit/frontend/netorbit-card.js");
  assert.strictEqual(noGroupFor("mdi:television"), "media");
  assert.strictEqual(noGroupFor("mdi:laptop"), "computers");
  assert.strictEqual(noGroupFor("mdi:cctv"), "cameras");
  assert.strictEqual(noGroupFor("mdi:thermostat"), "home");
  assert.strictEqual(noGroupFor("mdi:lan-connect"), "other");
});

test("height takes pixels or a CSS length, and nothing that could leave the style block", () => {
  const { noHeight } = require("../custom_components/netorbit/frontend/netorbit-card.js");
  assert.strictEqual(noHeight(1300), "1300px");
  assert.strictEqual(noHeight("1300"), "1300px");
  assert.strictEqual(noHeight(undefined), "900px");
  assert.strictEqual(noHeight(""), "900px");
  assert.strictEqual(noHeight(0), "900px");
  assert.strictEqual(noHeight("calc(100vh - 180px)"), "calc(100vh - 180px)");
  assert.strictEqual(noHeight("80vh"), "80vh");
  assert.strictEqual(noHeight("min(1200px, 90vh)"), "min(1200px, 90vh)");
  assert.strictEqual(noHeight("100px; } svg { display:none"), "900px");
  assert.strictEqual(noHeight("100px /*"), "900px");
  assert.strictEqual(noHeight("100px */"), "900px");
  assert.strictEqual(noHeight(true), "900px");
  assert.strictEqual(noHeight(false), "900px");
  assert.strictEqual(noHeight("1px</style><img src=x onerror=alert(1)>"), "900px");
  assert.strictEqual(noHeight("url('x')"), "900px");
});

const BASE = { x: -70, y: -40, w: 1140, h: 1090 };
const MIDDLE = { x: BASE.x + BASE.w / 2, y: BASE.y + BASE.h / 2 };
const near = (a, b) => Math.abs(a - b) < 1e-9;

test("zooming about the middle keeps the middle and the shape of the map", () => {
  const { netorbitZoomView } = require("../custom_components/netorbit/frontend/netorbit-card.js");
  const v = netorbitZoomView(null, MIDDLE, MIDDLE, 2);
  assert.ok(near(v.w, BASE.w / 2) && near(v.h, BASE.h / 2));
  assert.ok(near(v.x + v.w / 2, MIDDLE.x) && near(v.y + v.h / 2, MIDDLE.y));
  assert.ok(near(v.w / v.h, BASE.w / BASE.h));
});

test("the map point under the finger stays under it through a pinch", () => {
  const { netorbitZoomView } = require("../custom_components/netorbit/frontend/netorbit-card.js");
  const start = netorbitZoomView(null, MIDDLE, MIDDLE, 2);
  const anchor = { x: 300, y: 420 };
  const now = { x: 350, y: 470 }; // the fingers' midpoint moved, and they spread 1.5x
  const v = netorbitZoomView(start, anchor, now, 1.5);
  // Where `now` sits on the screen in the start view is where the anchor must sit in the new one.
  assert.ok(near((anchor.x - v.x) / v.w, (now.x - start.x) / start.w));
  assert.ok(near((anchor.y - v.y) / v.h, (now.y - start.y) / start.h));
  assert.ok(near(v.w, BASE.w / 3));
});

test("a drag pans by the finger's travel", () => {
  const { netorbitZoomView } = require("../custom_components/netorbit/frontend/netorbit-card.js");
  const v = netorbitZoomView(null, MIDDLE, MIDDLE, 2);
  const p = netorbitZoomView(v, { x: 400, y: 400 }, { x: 450, y: 430 }, 1);
  assert.ok(near(p.x, v.x - 50) && near(p.y, v.y - 30) && near(p.w, v.w));
});

test("zooming out past the whole map gives the whole map", () => {
  const { netorbitZoomView } = require("../custom_components/netorbit/frontend/netorbit-card.js");
  const v = netorbitZoomView(null, MIDDLE, MIDDLE, 2);
  assert.strictEqual(netorbitZoomView(v, MIDDLE, MIDDLE, 0.4), null);
  assert.strictEqual(netorbitZoomView(null, MIDDLE, MIDDLE, 0.5), null);
  assert.strictEqual(netorbitZoomView(null, MIDDLE, MIDDLE, 1), null);
});

test("zoom stops at the maximum and the view stays inside the map", () => {
  const { netorbitZoomView } = require("../custom_components/netorbit/frontend/netorbit-card.js");
  let v = null;
  for (let i = 0; i < 20; i++) v = netorbitZoomView(v, MIDDLE, MIDDLE, 2);
  assert.ok(near(v.w, BASE.w / 5) && near(v.h, BASE.h / 5));
  const corner = { x: BASE.x, y: BASE.y };
  const w = netorbitZoomView(null, corner, corner, 3);
  assert.ok(near(w.x, BASE.x) && near(w.y, BASE.y));
  // Dragging the finger far up and left pulls the far corner of the map into view and no further.
  const far = netorbitZoomView(w, corner, { x: corner.x - 5000, y: corner.y - 5000 }, 1);
  assert.ok(near(far.x + far.w, BASE.x + BASE.w) && near(far.y + far.h, BASE.y + BASE.h));
});

test("group hubs sit near their devices, not in the middle", () => {
  const hubs = { r: { key: "r", label: "Router" }, g: { key: "g", parent: "r", label: "TVs", kind: "group" } };
  const devices = [1, 2, 3].map((i) => ({ key: "d" + i, link: "g", label: "TV " + i }));
  const L = netorbitLayout({ hubs, devices, root: "r" });
  assert.ok(Math.hypot(L.pos.g.x - 500, L.pos.g.y - 500) > 200);
});

test("hubs keep clear of the internet node above the router", () => {
  const m = model([["r", null], ["a", "r"], ["b", "r"], ["c", "r"], ["d", "r"], ["e", "r"], ["f", "r"]], { a: 6, b: 6, c: 6, d: 6, e: 6, f: 6 });
  const L = netorbitLayout(m);
  const inet = { x: L.pos.r.x, y: L.pos.r.y - 62 }; // the default spot; the card moves it to a clear diagonal if a link runs there
  for (const k of "abcdef") assert.ok(dist(L.pos[k], inet) > 16 + 25, k); // node radii: internet 16, hub 25
});

// ---------------------------------------------------------------- scanning and sharing

const card = require("../custom_components/netorbit/frontend/netorbit-card.js");

test("scan mode comes from the summary sensor's attributes", () => {
  const { netorbitScanMode } = card;
  assert.strictEqual(netorbitScanMode({ scanning: true, first_scan_done: false, scan_phase: "ping" }), "takeover");
  // A first sweep that is not running (it failed, or has not started) never hides the map.
  assert.strictEqual(netorbitScanMode({ scanning: false, first_scan_done: false }), "none");
  assert.strictEqual(netorbitScanMode({ first_scan_done: false }), "none");
  assert.strictEqual(netorbitScanMode({ scanning: true, first_scan_done: true }), "chip");
  assert.strictEqual(netorbitScanMode({ scanning: false, first_scan_done: true }), "none");
  // Older versions of the integration have none of these: draw the map as before.
  assert.strictEqual(netorbitScanMode({ counts: {} }), "none");
  assert.strictEqual(netorbitScanMode(null), "none");
});

test("scan text shows the phase, the found count and the progress", () => {
  const { netorbitScanText } = card;
  const s = netorbitScanText({ scan_phase: "names", scan_progress: 50, found: 17 });
  assert.strictEqual(s.phase, "Asking devices their names");
  assert.strictEqual(s.line, "Scanning your network... found 17 devices");
  assert.strictEqual(s.pct, 50);
  assert.strictEqual(netorbitScanText({ scan_phase: "ping", found: 1 }).line, "Scanning your network... found 1 device");
  assert.strictEqual(netorbitScanText({ scan_phase: "arp" }).phase, "Reading the router's address table");
  assert.strictEqual(netorbitScanText({ scan_phase: "snmp" }).phase, "Reading switch forwarding tables");
  assert.strictEqual(netorbitScanText({ scan_phase: "layout" }).phase, "Working out the layout");
  assert.strictEqual(netorbitScanText({ scan_phase: "starting" }).phase, "Getting ready");
  assert.strictEqual(netorbitScanText({ scan_phase: null, scan_progress: 140, found: -3 }).pct, 100);
  assert.strictEqual(netorbitScanText({ found: -3 }).found, 0);
});

// A map model shaped like the card builds it from Home Assistant, with everything a real one carries.
function richModel(order) {
  const hub = (key, label, hub_type, parent, icon) => ({ key, label, kind: "hub", hub_type, parent, link: parent, status: "online", icon,
    ip: "192.0.2." + (key.length + 1), mac: "00:00:5E:00:53:0" + key.length, entity: "sensor.netorbit_" + key, hostname: label.toLowerCase() + ".lan", vendor: "Acme" });
  const hubs = {
    "hub:gw": hub("hub:gw", "Kitchen Router", "router", null, "mdi:router-network"),
    "hub:sw": hub("hub:sw", "Basement Switch", "switch", "hub:gw", "mdi:switch"),
    "hub:ap": hub("hub:ap", "Attic AP", "access_point", "hub:sw", "mdi:access-point"),
    __new: { key: "__new", label: "New devices", kind: "newhub", parent: "hub:gw", status: "new", icon: "mdi:tag-plus-outline" },
  };
  let i = 10;
  const dev = (label, icon, link, extra) => Object.assign({ key: "00:00:5e:00:53:" + (i++).toString(16), label, kind: "device", link, parent: link, status: "online",
    icon, ip: "192.0.2." + i, mac: "00:00:5E:00:53:" + i.toString(16).toUpperCase(), entity: "sensor.netorbit_" + i, hostname: "host-" + i, vendor: "Acme", last_seen: "2026-01-01T00:00:00Z", placement: "snmp" }, extra || {});
  let devices = [
    dev("Living Room TV", "mdi:television", "hub:ap"),
    dev("Bedroom TV", "mdi:television", "hub:ap"),
    dev("Front Door Cam", "mdi:cctv", "hub:ap"),
    dev("Garage Cam", "mdi:cctv", "hub:sw"),
    dev("Office Laptop", "mdi:laptop", "hub:sw"),
    dev("192.0.2.77", "mdi:lan-connect", "hub:sw"),
    dev("Device 3A:91", "mdi:lan-connect", "hub:gw"),
    dev("Kids Tablet", "mdi:tablet", "hub:gw", { pending: true }),
    dev("esp-shed", "mdi:access-point-network", "hub:gw", { suggested: { key: "x", type: "access_point", reasons: ["Shed"] } }),
    { key: "new:new0", label: "Strange Gadget", kind: "new", link: "__new", status: "new", icon: "mdi:help-circle-outline", ip: "192.0.2.200", mac: "00:00:5E:00:53:C8", raw: { mac: "00:00:5E:00:53:C8", ip: "192.0.2.200" } },
  ];
  if (order) devices = order(devices);
  return { hubs, devices, root: "hub:gw", summary: { attributes: { config_entry_id: "abc" } }, internet: { key: "internet", entity: "sensor.netorbit_internet", kind: "internet", label: "Internet", status: "online" }, suggestions: { X: {} }, sig: "x" };
}
const REAL = ["Kitchen Router", "Basement Switch", "Attic AP", "Living Room TV", "Bedroom TV", "Front Door Cam", "Garage Cam", "Office Laptop", "Kids Tablet", "esp-shed", "Strange Gadget", "Acme", "host-", ".lan", "sensor.netorbit", "abc"];
const MAC_RE = /\b[0-9a-f]{2}([:-][0-9a-f]{2})+\b/i;

function assertSafe(text, what) {
  assert.ok(!text.includes("192.0.2."), `${what} holds an IP address`);
  assert.ok(!MAC_RE.test(text), `${what} holds a MAC address: ${(text.match(MAC_RE) || [])[0]}`);
  for (const name of REAL) assert.ok(!text.includes(name), `${what} holds ${name}`);
}

test("shareModel names devices by type, numbered per type by hub then name", () => {
  const m = card.shareModel(richModel());
  const byType = m.devices.map((d) => d.label);
  // Hubs by name (Attic AP, Basement Switch, Kitchen Router), then devices by name within each hub.
  assert.deepStrictEqual(byType, ["TV 1", "Camera 1", "TV 2", "Device 1", "Camera 2", "Laptop 1", "Device 2", "Tablet 1"]);
  assert.strictEqual(m.title, "My home network");
  // The same network in another order gives the same names.
  const again = card.shareModel(richModel((list) => list.slice().reverse()));
  assert.deepStrictEqual(again.devices.map((d) => d.label), byType);
  assert.deepStrictEqual(again.devices.map((d) => d.key), m.devices.map((d) => d.key));
});

test("shareModel hubs show their type only and waiting or suggested devices are left out", () => {
  const m = card.shareModel(richModel());
  assert.deepStrictEqual(Object.values(m.hubs).map((h) => h.label).sort(), ["Access point", "Router", "Switch"]);
  assert.ok(!Object.values(m.hubs).some((h) => h.kind === "newhub"));
  assert.ok(!m.devices.some((d) => d.kind === "new" || d.suggested || d.pending));
  assert.strictEqual(m.devices.length, 8);
  assert.deepStrictEqual(m.suggestions, {});
  assert.strictEqual(m.summary, null);
});

test("shared output never holds addresses or real names", () => {
  const m = card.shareModel(richModel());
  assertSafe(JSON.stringify(m), "shareModel");
  assertSafe(card.netorbitShareSvg(m, m.title), "share SVG");
  for (const d of m.devices) for (const k of ["ip", "mac", "entity", "hostname", "vendor", "raw", "last_seen"]) assert.strictEqual(d[k], undefined, k);
});

test("with names shown, labels stay but addresses still never do", () => {
  const m = card.shareModel(richModel(), { hideNames: false });
  const labels = m.devices.map((d) => d.label);
  assert.ok(labels.includes("Living Room TV") && labels.includes("Garage Cam"));
  assert.ok(Object.values(m.hubs).some((h) => h.label === "Attic AP"));
  // A device named after its address gets a generic name.
  assert.ok(!labels.some((l) => l.includes("192.0.2.") || MAC_RE.test(l)), labels.join(","));
  const svg = card.netorbitShareSvg(m, "Network");
  assert.ok(!svg.includes("192.0.2.") && !MAC_RE.test(svg));
  assert.ok(svg.includes("Living Room TV"));
});

test("the share image follows the layout on show: radial keeps its frame, balloon gets its own", () => {
  const m = card.shareModel(richModel());
  const size = (svg) => svg.match(/^<svg[^>]* width="(\d+)" height="(\d+)"/).slice(1).map(Number);
  const radial = card.netorbitShareSvg(m, m.title);
  assert.deepStrictEqual(size(radial), [1140, 1220]);
  assert.ok(radial.includes('viewBox="-70 -40 1140 1090"') && radial.includes('class="ring"'));
  const balloon = card.netorbitShareSvg(m, m.title, "balloon");
  const [w, h] = size(balloon);
  assert.ok(w >= 1140 && w <= 1600 && h > 0);
  assert.ok(!balloon.includes('class="ring"'), "no router ring on a balloon map");
  const view = card.netorbitDraw(m, { show_ip: false }, { layout: "balloon", aspect: 1.4 }).view;
  assert.ok(balloon.includes(`viewBox="${view.x} ${view.y} ${view.w} ${view.h}"`), "the map is the balloon map");
  assertSafe(balloon, "balloon share SVG");
});

test("the reveal pops nodes in the order the beam passes them", () => {
  const { netorbitRevealNode, netorbitRevealGlobal } = card;
  const top = netorbitRevealNode(0.4, 0.1), left = netorbitRevealNode(0.4, 1.5 * Math.PI);
  assert.ok(top.o > 0 && left.o === 0);
  assert.ok(netorbitRevealNode(0.4, 0.1).at < netorbitRevealNode(0.4, Math.PI).at);
  for (const a of [0, 1, 3, 6.2]) assert.deepStrictEqual([netorbitRevealNode(4, a).s, netorbitRevealNode(4, a).o, netorbitRevealNode(4, a).draw], [1, 1, 1]);
  // Reduced motion: no scaling, only a fade.
  assert.strictEqual(netorbitRevealNode(0.4, 0.1, true).s, 1);
  assert.strictEqual(netorbitRevealGlobal(0.5).labels, 0);
  assert.strictEqual(netorbitRevealGlobal(4).labels, 1);
  assert.strictEqual(netorbitRevealGlobal(0.5).header, false);
  assert.strictEqual(netorbitRevealGlobal(4).header, true);
});

test("links draw in from their start", () => {
  const { noPartialPath } = card;
  assert.strictEqual(noPartialPath("M0,0 L10,20", 0.5), "M0.0,0.0 L5.0,10.0");
  assert.strictEqual(noPartialPath("M0,0 Q10,0 10,10", 1), "M0,0 Q10,0 10,10");
  assert.strictEqual(noPartialPath("M0,0 Q10,0 10,10", 0.5), "M0.0,0.0 Q5.0,0.0 7.5,2.5");
});

// Names shown, one device called `name`: what does the share model make of it?
function sharedLabel(name) {
  const m = richModel();
  m.devices = [Object.assign({}, m.devices[0], { label: name })];
  return card.shareModel(m, { hideNames: false }).devices[0].label;
}

test("with names shown, a name holding any form of address is replaced", () => {
  const leaky = [
    "192.0.2.7", "Cam 192.0.2.7", "Cam_192.0.2.7", "cam-192.0.2.7-lan", // IPv4, also next to an underscore
    "00:00:5e:00:53:01", "00-00-5E-00-53-01", "Device 53:01", // MAC with separators, whole or partial
    "00005e005301", "Cam 00005E005301", "Cam_00005e005301", // 12 hex characters
    "0000.5e00.5301", "Cam_0000.5e00.5301", // dotted Cisco form
    "ESP_A1B2C3", "esp32-a1b2c3", "Plug 00ff12", "Shelly.5e0053", // last six characters of a MAC after a separator
    "2001:db8::1", "Cam_2001:db8::7", "fe80::", "::1", "2001:db8:0:0:0:0:0:1", // IPv6
  ];
  for (const n of leaky) assert.notStrictEqual(sharedLabel(n), n, n + " should be replaced");
});

test("with names shown, ordinary names stay", () => {
  // Names made of the letters a to f only (Deadbeef, Facade) are words, not addresses: six hex characters need a digit.
  // A name needs more than a short number or a version to be treated as an address.
  const fine = ["Living Room TV", "Office Switch", "Cafe", "Deadbeef Lamp", "Facade Light", "Decade", "Echo Dot 3", "Pixel 7 Pro", "Room 12", "Hallway 2nd Floor", "TV: Den", "Attic AP2"];
  for (const n of fine) assert.strictEqual(sharedLabel(n), n, n + " should stay");
});

test("a private (locally administered) MAC is spotted, a normal one is not", () => {
  // example-ok: synthetic values, the second hex digit is what makes a MAC private
  for (const m of ["02:00:5E:00:53:01", "06-00-5e-00-53-01", "0a0000000001", "FE:00:5E:00:53:01", "AE:00:5E:00:53:01"]) assert.ok(noPrivateMac(m), m); // example-ok
  for (const m of ["00:00:5E:00:53:01", "", null, undefined, "02:00"]) assert.ok(!noPrivateMac(m), String(m));
});

// The share video's frame pump: animation time comes from the frame number, so a late timer never makes it jump.
const { noFramePump } = require("../custom_components/netorbit/frontend/netorbit-card.js");

function fakeClock() {
  const c = { now: 0, q: [], id: 0 };
  c.later = (fn, ms) => { const id = ++c.id; c.q.push({ id, at: c.now + ms, fn }); return id; };
  c.clear = (id) => { c.q = c.q.filter((x) => x.id !== id); };
  // Runs timers in order; `late(i)` says how many ms a timer fires after it was due (a stalled main thread).
  c.run = (late) => {
    let n = 0;
    while (c.q.length && n++ < 10000) {
      c.q.sort((a, b) => a.at - b.at || a.id - b.id);
      const x = c.q.shift();
      c.now = Math.max(c.now, x.at) + (late ? late(n) : 0);
      x.fn();
    }
  };
  return c;
}

function pumpRun(late, opts) {
  const clk = fakeClock();
  const painted = [], pushed = [];
  let finished = 0;
  const o = Object.assign({ fps: 30, frames: 120, lead: 8 }, opts);
  noFramePump(Object.assign(o, {
    frame: (t, i) => { painted.push(t); pushed.push(i); },
    done: () => finished++,
    now: () => clk.now, later: clk.later, clear: clk.clear,
  }));
  clk.run(late);
  return { painted, pushed, finished, clk };
}

test("a node popup closes on a tap outside, on Escape and when left alone; unsaved changes keep it open", () => {
  const saved = { document: globalThis.document, setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout };
  const on = {};
  const timers = [];
  globalThis.document = { addEventListener: (t, f) => (on[t] = f), removeEventListener: (t, f) => { if (on[t] === f) delete on[t]; } };
  globalThis.setTimeout = (f, ms) => timers.push({ f, ms });
  globalThis.clearTimeout = (id) => { if (id) timers[id - 1].f = null; };
  try {
    const make = () => {
      const l = {};
      return { isConnected: true, addEventListener: (t, f) => (l[t] = f), remove() { this.isConnected = false; }, fire: (t) => l[t]({}) };
    };
    const el = (cls) => ({ classList: { contains: (c) => c === cls } });
    const tap = (path) => on.click({ composedPath: () => path });
    const card = new globalThis.NetOrbitCard();
    let redraws = 0;
    Object.defineProperty(card, "hass", { get: () => undefined, set: () => redraws++ });
    let pop = make();
    const wrap = { querySelector: () => (pop.isConnected ? pop : null) };
    const open = () => { pop = make(); card._popOpen = true; card._popAway(pop, wrap); };
    const run = () => timers.splice(0).forEach((x) => x.f && x.f());

    open();
    tap([el("node")]);
    assert.ok(pop.isConnected, "a tap on another node is left to that node, which swaps the popup");
    tap([el("row"), pop]);
    assert.ok(pop.isConnected, "a tap inside keeps it");
    tap([el("sharebtn")]);
    assert.ok(!pop.isConnected, "a tap outside closes it");
    assert.ok(!on.click && !on.keydown && !card._popOff, "and lets go of the page");
    assert.strictEqual(redraws, 0, "the redraw waits until the tap has been handled, so the button under it still works");
    run();
    assert.strictEqual(redraws, 1);

    open();
    tap([el("sharebtn")]);
    card._popOpen = true; // that tap opened the share popup
    run();
    assert.strictEqual(redraws, 1, "no redraw under a popup the same tap opened");
    card._popOpen = false;

    open();
    on.keydown({ key: "Escape" });
    assert.ok(!pop.isConnected, "Escape closes it");
    assert.strictEqual(redraws, 2);

    open();
    const t = timers.find((x) => x.f && x.ms > 119000);
    t.f();
    assert.ok(!pop.isConnected, "left alone for two minutes, it closes");
    run();

    open();
    pop.fire("input");
    tap([el("map")]);
    timers.forEach((x) => x.f && x.f());
    assert.ok(pop.isConnected, "a form with unsaved changes stays open");
    on.keydown({ key: "Escape" });
    assert.ok(!pop.isConnected, "until Escape (or Close, or its own buttons)");
    run();

    open();
    pop.fire("input");
    pop.isConnected = false; // the card redrew under it
    tap([el("map")]);
    assert.ok(!card._popOpen && !card._popOff, "a popup no longer on the page never keeps the map frozen");

    open();
    pop.fire("pointerdown");
    assert.ok(card._popPressed, "a press inside holds redraws");
    on.pointerup({});
    assert.ok(card._popPressed, "until its click has been handled");
    timers.filter((x) => x.f && x.ms === 0).forEach((x) => { const f = x.f; x.f = null; f(); });
    assert.ok(!card._popPressed);
    on.keydown({ key: "Escape" });
    assert.ok(!on.pointerup && !on.pointercancel, "and lets go of the page when it closes");
  } finally {
    Object.assign(globalThis, saved);
  }
});

test("the details popup lets the map update and opens again from the new data; forms and presses hold updates", () => {
  const st = (id, attrs, state = "online") => ({ entity_id: id, state, attributes: Object.assign({ netorbit: true }, attrs) });
  const PC = "00:00:5e:00:53:10";
  const list = (pc) => [
    st("sensor.sum", { kind: "summary", config_entry_id: "E1" }, "1"),
    st("sensor.r", { kind: "hub", node_key: "hub:gateway", label: "Router", hub_type: "router" }),
    ...(pc ? [st("sensor.pc", { kind: "device", node_key: PC, mac: PC.toUpperCase(), link: "hub:gateway", label: "PC" }, pc)] : []),
  ];
  const hass = (l) => ({ states: Object.fromEntries(l.map((s) => [s.entity_id, s])), entities: {}, user: { is_admin: true } });
  const card = new globalThis.NetOrbitCard();
  card.shadowRoot = {};
  card.setConfig({});
  let drawn = 0;
  const shown = [];
  // What _render and _wire leave behind, without a DOM: the popup sat at 40,60 scrolled down 30 px.
  const wrap = { isConnected: true, querySelector: () => ({ style: { left: "40px", top: "60px" }, scrollTop: 30 }) };
  card._render = (m) => {
    drawn++;
    card._detailsCtx = { wrap, place: () => {}, hubs: m.hubs, all: Object.fromEntries(m.devices.map((d) => [d.key, d])), col: () => "" };
  };
  card._detailsPopup = (n, ev, w, place, hubs, all, col, keep) => {
    shown.push([n.status, keep.left, keep.top, keep.scroll, keep.touched]);
    card._liveDetails = { key: n.key, ev };
  };
  card.hass = hass(list("online"));
  assert.strictEqual(drawn, 1);

  card._popOpen = true;
  card._liveDetails = { key: PC, ev: {} };
  card._popLast = 1234;
  card.hass = hass(list("stale"));
  assert.strictEqual(drawn, 2, "the map updates under the details popup");
  // "stale" with no last-seen time is drawn as "gone" (orange) with offline colors, which are on by default.
  assert.deepStrictEqual(shown, [["gone", "40px", "60px", 30, 1234]], "and the popup opens again with the new status, where it was");

  card._liveDetails = null; // a form (Edit, a menu) is open instead
  card.hass = hass(list("online"));
  assert.strictEqual(drawn, 2, "a form holds updates");

  card._liveDetails = { key: PC, ev: {} };
  card._popPressed = true;
  card.hass = hass(list("online"));
  assert.strictEqual(drawn, 2, "so does a press inside the details popup");
  card._popPressed = false;
  card.hass = card._hass;
  assert.strictEqual(drawn, 3);
  assert.strictEqual(shown[1][0], "online");

  card.hass = hass(list(null));
  assert.strictEqual(drawn, 4);
  assert.ok(!card._popOpen && !card._liveDetails, "a device gone from the map closes its popup");
});

test("the video pump holds the first frame, then advances exactly 1/30 s per frame", () => {
  const { painted, pushed, finished } = pumpRun();
  assert.strictEqual(painted.length, 120);
  assert.strictEqual(finished, 1);
  assert.deepStrictEqual(pushed, painted.map((_, i) => i), "one frame per tick, in order");
  assert.ok(painted.slice(0, 9).every((t) => t === 0), "opening held");
  for (let i = 9; i < painted.length; i++) assert.ok(Math.abs(painted[i] - painted[i - 1] - 1 / 30) < 1e-9, `step ${i}`);
  assert.ok(Math.abs(painted[119] - 111 / 30) < 1e-9);
});

test("a stalled timer freezes the video but never makes the animation jump", () => {
  // Frames 20 to 25 each fire 700 ms late, and one later tick is 3 s late.
  const { painted, finished } = pumpRun((n) => (n >= 20 && n <= 25 ? 700 : n === 60 ? 3000 : 0));
  assert.strictEqual(painted.length, 120);
  assert.strictEqual(finished, 1);
  for (let i = 9; i < painted.length; i++) assert.ok(Math.abs(painted[i] - painted[i - 1] - 1 / 30) < 1e-9, `step ${i} jumped`);
});

test("a late timer is followed by one frame per tick, not a burst that skips ahead", () => {
  const { painted, clk } = pumpRun((n) => (n === 10 ? 1000 : 0), { frames: 40, lead: 0 });
  assert.strictEqual(painted.length, 40);
  assert.deepStrictEqual(painted.map((t) => Math.round(t * 30)), painted.map((_, i) => i));
  assert.ok(clk.now >= 1000);
});

test("the video is about 7.2 s: a quarter second lead, the scan and reveal, then a short hold on the finished map", () => {
  // The same frame count the card computes: lead + ceil((PRE + reveal end + tail) * fps) + 1.
  const lead = Math.round(0.25 * 30);
  const frames = lead + Math.ceil((2.05 + 4 + 0.8) * 30) + 1;
  const { painted, finished } = pumpRun(null, { frames, lead });
  assert.strictEqual(lead, 8);
  assert.strictEqual(frames, 215);
  assert.strictEqual(painted.length, frames);
  assert.strictEqual(finished, 1);
  assert.ok(Math.abs(painted.length / 30 - 7.17) < 0.01);
  // The animation reaches the end of the reveal plus the 0.8 s hold on the very last frame.
  assert.ok(Math.abs(painted[frames - 1] - (frames - 1 - lead) / 30) < 1e-9);
  assert.ok(painted[frames - 1] >= 2.05 + 4 + 0.8 - 1 / 30);
});

test("stop() ends the pump and clears its timer", () => {
  const clk = fakeClock();
  let n = 0, finished = 0, p;
  p = noFramePump({ fps: 30, frames: 100, lead: 0, frame: () => { if (++n === 5) p.stop(); }, done: () => finished++, now: () => clk.now, later: clk.later, clear: clk.clear });
  clk.run();
  assert.strictEqual(n, 5);
  assert.strictEqual(finished, 0);
  assert.strictEqual(clk.q.length, 0);
});

const { noLink, noParseFields } = require("../custom_components/netorbit/frontend/netorbit-card.js");

test("managed by: a link, a node on the map, or words", () => {
  const nodes = { "hub:core": { key: "hub:core", kind: "hub", label: "Core Switch", ip: "192.0.2.5" }, d1: { key: "d1", kind: "device", label: "NAS", mac: "00:00:5E:00:53:0A", hostname: "nas" } };
  assert.deepStrictEqual(noLink("https://192.0.2.5/admin", nodes), { kind: "url", href: "https://192.0.2.5/admin" });
  assert.deepStrictEqual(noLink("core switch", nodes), { kind: "node", key: "hub:core" });
  assert.deepStrictEqual(noLink("core", nodes), { kind: "node", key: "hub:core" });
  assert.deepStrictEqual(noLink("00:00:5e:00:53:0a", nodes), { kind: "node", key: "d1" });
  assert.deepStrictEqual(noLink("nas", nodes), { kind: "node", key: "d1" });
  assert.deepStrictEqual(noLink("ISP support", nodes), { kind: "text" });
  assert.deepStrictEqual(noLink("javascript:alert(1)", nodes), { kind: "text" });
  assert.deepStrictEqual(noLink("", nodes), { kind: "none" });
});

test("extra fields parse one Label: value per line", () => {
  assert.deepStrictEqual(noParseFields("Location: Hall\n\nURL: https://192.0.2.1/x\nEmpty:"), { Location: "Hall", URL: "https://192.0.2.1/x", Empty: "" });
  assert.throws(() => noParseFields("no separator"), /Label: value/);
  assert.throws(() => noParseFields(": nothing before"), /Label: value/);
  assert.deepStrictEqual(noParseFields(""), {});
});

// ---------------------------------------------------------------- the layout a card shows

function layoutCard(config, path, store) {
  globalThis.localStorage = store;
  globalThis.location = { pathname: path };
  const c = new card.NetOrbitCard();
  c.shadowRoot = {};
  Object.defineProperty(c, "hass", { set() {}, configurable: true }); // _setLayout redraws; nothing to draw here
  c.setConfig(config);
  return c;
}

function memStore() {
  const m = {};
  return { getItem: (k) => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, keys: () => Object.keys(m) };
}

test("a layout picked on one card stays on that card", () => {
  const store = memStore();
  const a = layoutCard({ title: "Network" }, "/lovelace/net", store);
  a._setLayout("balloon");
  assert.strictEqual(a._layoutName(), "balloon");
  assert.deepStrictEqual(store.keys(), [card.noLayoutKey({ title: "Network" }, "/lovelace/net")]);
  assert.ok(!store.keys().includes("netorbit-layout"), "no site-wide key");
  // The same card again (a reload) remembers it.
  assert.strictEqual(layoutCard({ title: "Network" }, "/lovelace/net", store)._layoutName(), "balloon");
  // Another card, or the same card on another view, starts from its own config.
  assert.strictEqual(layoutCard({ title: "Upstairs" }, "/lovelace/net", store)._layoutName(), "radial");
  assert.strictEqual(layoutCard({ title: "Network" }, "/lovelace/other", store)._layoutName(), "radial");
});

test("with the switch hidden, the card's layout option always wins", () => {
  const store = memStore();
  const cfg = { title: "Network", layout: "radial", layout_toggle: false };
  store.setItem(card.noLayoutKey(cfg, "/lovelace/net"), "balloon");
  const c = layoutCard(cfg, "/lovelace/net", store);
  assert.strictEqual(c._layoutName(), "radial");
  c._layoutOverride = "balloon"; // left over from before the switch was hidden
  assert.strictEqual(c._layoutName(), "radial");
  assert.strictEqual(layoutCard({ layout: "balloon", layout_toggle: false }, "/", memStore())._layoutName(), "balloon");
});

test("editing the card's layout option takes effect over an earlier pick", () => {
  const store = memStore();
  const c = layoutCard({ title: "Network" }, "/lovelace/net", store);
  c._setLayout("balloon");
  c.setConfig({ title: "Network", layout: "radial" });
  assert.strictEqual(c._layoutName(), "radial", "a new config starts from its own layout");
  c.setConfig({ title: "Network", layout: "balloon" });
  assert.strictEqual(c._layoutName(), "balloon");
});

test("blocked storage falls back to the card's option, and a pick still works on show", () => {
  const blocked = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
  const c = layoutCard({ layout: "balloon" }, "/", blocked);
  assert.strictEqual(c._layoutName(), "balloon");
  c._setLayout("radial");
  assert.strictEqual(c._layoutName(), "radial");
});

// ------------------------------------------------------------------ offline colors, tree, overlap, ports

const NO = require("../custom_components/netorbit/frontend/netorbit-card.js");

test("offline colors: red while recently gone, orange once gone longer than the offline time", () => {
  const now = Date.parse("2026-11-09T12:00:00Z");
  const ago = (min) => new Date(now - min * 60000).toISOString();
  assert.strictEqual(NO.netorbitLiveStatus("online", ago(500), null, now, 60), "online");
  assert.strictEqual(NO.netorbitLiveStatus("recent", ago(5), null, now, 60), "offline");
  assert.strictEqual(NO.netorbitLiveStatus("recent", ago(59), null, now, 60), "offline");
  assert.strictEqual(NO.netorbitLiveStatus("recent", ago(61), null, now, 60), "gone");
  assert.strictEqual(NO.netorbitLiveStatus("stale", ago(3000), null, now, 60), "gone");
  // Never answered: the first time it was seen counts; nothing at all is orange.
  assert.strictEqual(NO.netorbitLiveStatus("recent", null, ago(2), now, 60), "offline");
  assert.strictEqual(NO.netorbitLiveStatus("recent", null, null, now, 60), "gone");
  // A custom offline time.
  assert.strictEqual(NO.netorbitLiveStatus("recent", ago(20), null, now, 15), "gone");
  for (const s of ["new", "unknown", "group"]) assert.strictEqual(NO.netorbitLiveStatus(s, null, null, now, 60), s);
  assert.strictEqual(NO.noMinutes(60), "1 h");
  assert.strictEqual(NO.noMinutes(90), "90 min");
});

function cardWith(config, states) {
  const c = new globalThis.NetOrbitCard();
  c.shadowRoot = {};
  c.setConfig(config);
  c._hass = { states: Object.fromEntries(states.map((s) => [s.entity_id, s])), entities: {}, user: { is_admin: true } };
  return c;
}

test("the few devices without a place share one group when the rest of the map is placed", () => {
  const st = (key, attrs) => ({ entity_id: `sensor.${key}`, state: "online", attributes: { netorbit: true, kind: "device", node_key: key, link: "hub:gateway", label: key, ...attrs } });
  const network = (placed) => [
    st("hub:gateway", { kind: "hub", link: null }), st("hub:sw", { kind: "hub" }),
    ...Array.from({ length: placed }, (_, i) => st(`d${i}`, { link: "hub:sw", placement: "snmp" })),
    st("laptop", { icon: "mdi:laptop" }), st("bulb", { icon: "mdi:lightbulb" }), st("chosen", { placement: "manual" }),
    st("cabled", { placement: "cable" }), st("reported", { placement: "fortigate" }), st("lost", { placement: "none" }),
  ];
  const model = cardWith({}, network(6))._model(), link = (key, m = model) => m.devices.find((d) => d.key === key).link;
  assert.deepStrictEqual([link("laptop"), link("bulb"), link("chosen")], ["__grp_unplaced", "__grp_unplaced", "hub:gateway"]);
  assert.deepStrictEqual([link("cabled"), link("reported"), link("lost")], ["hub:gateway", "hub:gateway", "__grp_unplaced"], "a place on the gateway is a place");
  assert.strictEqual(model.hubs.__grp_unplaced.label, "Location unknown");
  assert.strictEqual(link("laptop", cardWith({ group_by_type: false }, network(6))._model()), "hub:gateway");
  assert.strictEqual(link("laptop", cardWith({}, network(1))._model()), "hub:gateway", "a mostly unplaced network keeps its layout");
});

test("a device allowed to sleep is gray, not offline, while it does not answer", () => {
  const st = (key, state, attrs = {}) => ({ entity_id: `sensor.${key}`, state, attributes: { netorbit: true, kind: "device", node_key: key, link: "hub:gateway", label: key, ...attrs } });
  const states = [
    st("hub:gateway", "online", { kind: "hub", link: null }),
    st("tv", "stale", { sleepy: true }), st("laptop", "recent", { sleepy: true }), st("console", "online", { sleepy: true }), st("camera", "stale"),
  ];
  for (const config of [{}, { offline_colors: false }]) {
    const model = cardWith(config, states)._model();
    const status = Object.fromEntries(model.devices.map((d) => [d.key, d.status]));
    assert.deepStrictEqual(status, { tv: "asleep", laptop: "asleep", console: "online", camera: config.offline_colors === false ? "stale" : "gone" });
    const { counts } = NO.netorbitDraw(model, { show_ip: false }, { layout: "tree", aspect: 1.4 });
    assert.deepStrictEqual([counts.online, counts.asleep, (counts.gone || 0) + (counts.stale || 0) + (counts.offline || 0)], [1, 2, 1]);
  }
  assert.deepStrictEqual(cardWith({ hide_sleepy_offline: true }, states)._model().devices.map((d) => d.key), ["console", "camera"]);
});

test("the card draws non-answering devices red, then orange, and the classic colors when asked", () => {
  const st = (id, attrs, state) => ({ entity_id: id, state, attributes: Object.assign({ netorbit: true }, attrs) });
  const ago = (min) => new Date(Date.now() - min * 60000).toISOString();
  const states = [
    st("sensor.r", { kind: "hub", node_key: "hub:gateway", label: "Router" }, "online"),
    st("sensor.a", { kind: "device", node_key: "a", link: "hub:gateway", label: "A", last_seen: ago(3) }, "recent"),
    st("sensor.b", { kind: "device", node_key: "b", link: "hub:gateway", label: "B", last_seen: ago(200) }, "recent"),
    st("sensor.c", { kind: "device", node_key: "c", link: "hub:gateway", label: "C", last_seen: ago(5000) }, "stale"),
  ];
  const by = (m) => Object.fromEntries(m.devices.map((d) => [d.key, d.status]));
  assert.deepStrictEqual(by(cardWith({}, states)._model()), { a: "offline", b: "gone", c: "gone" });
  assert.deepStrictEqual(by(cardWith({ offline_minutes: 300 }, states)._model()), { a: "offline", b: "offline", c: "gone" });
  assert.deepStrictEqual(by(cardWith({ offline_colors: false }, states)._model()), { a: "recent", b: "recent", c: "stale" });
  assert.strictEqual(cardWith({ offline_minutes: 90 }, states)._model().labels.gone, "Offline 90 min+");
});

function discsOf(m, D) {
  const out = [];
  Object.values(m.hubs).forEach((h) => out.push([h.key, D.pos[h.key], h.key === m.root ? 32 : 25]));
  m.devices.forEach((d) => out.push([d.key, D.pos[d.key], 15]));
  if (m.internet) out.push(["internet", D.pos.internet, 16]);
  return out.filter((x) => x[1]);
}

function assertNoOverlap(m, D, what) {
  const all = discsOf(m, D);
  for (let i = 0; i < all.length; i++) {
    for (let j = i + 1; j < all.length; j++) {
      const [ka, a, ra] = all[i], [kb, b, rb] = all[j];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      assert.ok(d >= ra + rb - 0.5, `${what}: ${ka} and ${kb} overlap (${d.toFixed(1)} < ${ra + rb})`);
    }
  }
}

test("no icons overlap in any layout, on small and very busy maps", () => {
  const shapes = [
    [[["r", null], ["sw", "r"], ["ap1", "sw"], ["ap2", "sw"], ["mesh", "r"]], { r: 2, sw: 3, ap1: 10, ap2: 7, mesh: 4 }],
    [[["r", null], ["a", "r"], ["b", "r"], ["c", "a"], ["d", "c"], ["e", "d"]], { r: 30, a: 40, b: 35, c: 20, d: 18, e: 12 }],
    [[["r", null]], { r: 210 }],
    [[["r", null], ["s1", "r"], ["s2", "r"], ["s3", "r"], ["s4", "s1"]], { r: 1, s1: 0, s2: 60, s3: 0, s4: 70 }],
  ];
  for (const [hubs, devs] of shapes) {
    const m = model(hubs, devs);
    m.internet = { key: "internet", status: "online" };
    for (const layout of ["radial", "balloon", "tree"]) {
      const D = netorbitDraw(m, {}, { layout, aspect: 1.5 });
      assertNoOverlap(m, D, `${layout} ${m.devices.length} devices`);
    }
  }
});

test("tree layout: router on top, each hub below its parent, devices under their own hub", () => {
  const m = model([["r", null], ["sw", "r"], ["ap1", "sw"], ["ap2", "sw"], ["mesh", "r"]], { r: 4, sw: 3, ap1: 14, ap2: 7, mesh: 2 });
  const L = NO.netorbitTreeLayout(m, {});
  assert.ok(L.tree && L.view);
  for (const k of Object.keys(m.hubs)) assert.ok(L.pos[k], k);
  for (const d of m.devices) {
    const p = L.pos[d.key], h = L.pos[d.link];
    assert.ok(p.y > h.y, `${d.key} below its hub`);
    assert.strictEqual(p.hub, d.link);
  }
  for (const [k, parent] of [["sw", "r"], ["ap1", "sw"], ["ap2", "sw"], ["mesh", "r"]]) assert.ok(L.pos[k].y > L.pos[parent].y, `${k} below ${parent}`);
  // Hubs on one level line up.
  assert.strictEqual(L.pos.sw.y, L.pos.mesh.y);
  assert.strictEqual(L.pos.ap1.y, L.pos.ap2.y);
  // Siblings' branches don't share any width: every device of ap1 is left of every device of ap2, or the other way.
  const xs = (hub) => m.devices.filter((d) => d.link === hub).map((d) => L.pos[d.key].x);
  const a = xs("ap1"), b = xs("ap2");
  assert.ok(Math.max(...a) < Math.min(...b) || Math.max(...b) < Math.min(...a));
  // Device labels in one grid row don't run into each other: cells are wider than the longest label.
  const row = m.devices.filter((d) => d.link === "ap1").map((d) => L.pos[d.key]).filter((p, _, all) => p.y === all[0].y).map((p) => p.x).sort((x, y) => x - y);
  for (let i = 1; i < row.length; i++) assert.ok(row[i] - row[i - 1] >= 12 * 7 + 8);
});

test("tree layout draws square elbow lines and flat labels", () => {
  const m = model([["r", null], ["sw", "r"]], { sw: 3 });
  const D = netorbitDraw(m, {}, { layout: "tree" });
  const swLine = D.scene.links.find((l) => l.k === "sw");
  assert.match(swLine.d, /^M[\d.-]+,[\d.-]+ V[\d.-]+ H[\d.-]+ V[\d.-]+$/);
  const devLine = D.scene.links.find((l) => l.k === "sw-d0");
  assert.match(devLine.d, / V.* H.* V.* H/);
  assert.ok(D.scene.devLabels.every((l) => l.rot === 0 && l.anchor === "middle"));
});

test("the card's layout switch offers the tree, and remembers it", () => {
  const c = new globalThis.NetOrbitCard();
  c.shadowRoot = {};
  c.setConfig({ layout: "tree" });
  globalThis.localStorage = { getItem: () => null, setItem: () => {} };
  assert.strictEqual(c._layoutName(), "tree");
  c.setConfig({ layout: "nonsense" });
  assert.strictEqual(c._layoutName(), "radial");
});

test("link speed: lines take the speed color when the far end answers, the status color otherwise", () => {
  assert.strictEqual(NO.noSpeed(null), null);
  assert.strictEqual(NO.noSpeed(10).label, "10 Mb/s");
  assert.strictEqual(NO.noSpeed(100).label, "100 Mb/s");
  assert.strictEqual(NO.noSpeed(1000).label, "1 Gb/s");
  assert.strictEqual(NO.noSpeed(2500).label, "2.5–5 Gb/s");
  assert.strictEqual(NO.noSpeed(10000).label, "10 Gb/s+");
  assert.strictEqual(NO.noSpeedText(2500), "2.5 Gb/s");
  assert.strictEqual(NO.noSpeedText(100), "100 Mb/s");
  const m = model([["r", null], ["sw", "r"]], { sw: 2 });
  m.hubs.sw.kind = "hub"; m.hubs.sw.status = "online"; m.hubs.sw.port_speed = 10000;
  m.devices[0].status = "online"; m.devices[0].port_speed = 1000;
  m.devices[1].status = "offline"; m.devices[1].port_speed = 1000;
  const D = netorbitDraw(m, {}, {});
  const color = (k) => D.scene.links.find((l) => l.k === k).color;
  assert.strictEqual(color("sw"), NO.noSpeed(10000).color);
  assert.strictEqual(color("sw-d0"), NO.noSpeed(1000).color);
  assert.strictEqual(color("sw-d1"), "#fb923c"); // offline: the warning color matters more than the speed
  assert.deepStrictEqual(D.speeds.map((b) => b.label), ["10 Gb/s+", "1 Gb/s"]);
  const plain = netorbitDraw(m, { speed_colors: false }, {});
  assert.deepStrictEqual(plain.speeds, []);
});

test("port view: states, what each port lights up, and the uplink", () => {
  const sw = { key: "hub:sw", kind: "hub", hub_type: "switch", parent: "hub:gateway", ports: [
    { port: 3, up: true, speed: 1000, nodes: ["nas"], macs: 1 },
    { port: 1, up: true, speed: 10000, uplink: true, nodes: [], macs: 40 },
    { port: 2, up: false, nodes: [], macs: 0 },
    { port: 4, up: true, nodes: [], macs: 3 },
    { port: 5, up: true, nodes: [], macs: 0 },
    { port: 6, up: null, nodes: [], macs: 0 },
    { port: 7, up: true, speed: 2500, nodes: ["hub:ap", "pc"], macs: 9 },
  ] };
  const hubs = { "hub:gateway": { key: "hub:gateway" }, "hub:sw": sw, "hub:ap": { key: "hub:ap" } };
  const v = NO.netorbitPortView(sw, { nas: {}, pc: {} }, hubs);
  assert.deepStrictEqual(v.map((p) => p.port), [1, 2, 3, 4, 5, 6, 7]);
  assert.deepStrictEqual(v.map((p) => p.state), ["used", "down", "used", "learned", "idle", "unknown", "used"]);
  assert.deepStrictEqual(v[0].targets, ["hub:gateway"]);
  assert.deepStrictEqual(v[0].lines, ["hub:sw"]);
  assert.deepStrictEqual(v[2].targets, ["nas"]);
  assert.deepStrictEqual(v[6].lines, ["hub:ap", "pc"]);
  assert.ok(NO.netorbitHasPorts(sw));
  assert.ok(NO.netorbitHasPorts({ kind: "hub", hub_type: "switch" }), "a switch with no readable ports still opens the port view, to say so");
  assert.ok(!NO.netorbitHasPorts({ kind: "hub", hub_type: "access_point" }));
  assert.ok(!NO.netorbitHasPorts({ kind: "device", ports: [{ port: 1 }] }));
});

test("port popup describes evidence and still highlights legacy associations", () => {
  const card = new NO.NetOrbitCard();
  const sw = { key: "hub:sw", label: "Switch", hub_type: "switch", entity: "sensor.sw", status: "online",
    ports: [{ port: 1, up: true, nodes: ["nas"], macs: 1 }] };
  const attributes = {
    netorbit: true, node_key: sw.key,
    interfaces: [{ id: "if-name:eth1", name: "eth1", alias: "Lab uplink", if_index: 101, legacy_ports: [1],
      admin_status: 1, oper_status: 1, duplex: "full", source: "snmp_interfaces", freshness: "current",
      traffic: { rx_bps: 100, rx_utilization_pct: 0 } }],
    topology_collections: { snmp_fdb: { status: "failed" } },
    relationship_evidence: [
      { local_port: 1, relationship_type: "protocol_adjacency", classification: "confirmed",
        source: "fortigate_lldp", remote_device: "peer", remote_interface: null },
      { local_port: 1, relationship_type: "mac_reachability", classification: "inferred", source: "snmp_fdb",
        remote_device: "nas", freshness: "stale", context: { fdb_id: 7, vlan_indices: [100, 200] } },
    ],
  };
  card._config = {};
  card._hass = { states: { "sensor.sw": { attributes } } };
  const nas = { label: "NAS <lab>", kind: "device", status: "online" };
  const info = { innerHTML: "", querySelectorAll: () => [] };
  const interfaceResults = { innerHTML: "" };
  const interfaceList = { open: false };
  const search = { value: "", addEventListener: (_type, handler) => { search.filter = handler; } };
  const selectors = new Map([
    [".pinfo", info], [".iface-search", search], [".iface-results", interfaceResults], [".iface-list", interfaceList],
  ]);
  let click, markup, highlighted;
  const button = { dataset: { p: "1" }, classList: { add() {} }, addEventListener: (_type, handler) => { click = handler; } };
  card._openPop = (html) => {
    markup = html;
    return {
      classList: { add() {} },
      querySelector: (s) => selectors.get(s) || { addEventListener() {} },
      querySelectorAll: (s) => s === "button.pt" ? [button] : [],
    };
  };
  card._fitPop = card._dockPop = () => {};
  card._highlight = (...args) => { highlighted = args; return { missing: [] }; };
  card._portsPopup(sw, {}, {}, {}, {}, { nas }, () => "#fff");
  assert.match(markup, /Last read failed · SNMP FDB/);
  assert.match(interfaceResults.innerHTML, /eth1.*ifIndex 101/);
  search.value = "lab 101";
  search.filter();
  assert.equal(button.hidden, false);
  assert.equal(interfaceList.open, true);
  search.value = "no such port";
  search.filter();
  assert.equal(button.hidden, true);
  assert.match(interfaceResults.innerHTML, /No matching interfaces/);
  click();
  assert.deepStrictEqual(highlighted, ["hub:sw", ["nas"], ["nas"]]);
  assert.match(info.innerHTML, /Confirmed protocol adjacency.*remote interface unknown/);
  assert.match(info.innerHTML, /MAC reachability.*NAS &lt;lab&gt;/);
  assert.match(info.innerHTML, /FDB 7 · VLAN 100 · VLAN 200 · Stale/);
  assert.match(info.innerHTML, /Admin up · Link up · full duplex.*Receive 100 b\/s \(0%\) · SNMP/s);
  assert.doesNotMatch(info.innerHTML, /plugged into/);

  delete attributes.relationship_evidence;
  click();
  assert.match(info.innerHTML, /Associated map nodes/);
  assert.match(info.innerHTML, /Connectivity unknown/);
});

test("Atlas search and source views filter device, interface, VLAN and subnet evidence", () => {
  const sensor = (key, label, attributes = {}) => ({
    state: "online", entity_id: `sensor.${key}`, attributes: { node_key: key, label, ...attributes },
  });
  const link = (kind, local, remote, context) => ({
    local_device: local, remote_device: remote, local_interface: "eth1", remote_interface: "wan",
    relationship_type: kind, classification: "confirmed", freshness: "current", context,
  });
  const adjacency = link("protocol_adjacency", "switch", "router", {});
  const learned = link("mac_reachability", "switch", "router", {});
  const entities = [
    sensor("switch", "Office switch", { fqdn: "switch.example.test", ip: "192.0.2.8",
      interfaces: [{ id: "if-name:eth1", name: "eth1", if_index: 12, alias: "Lab uplink", speed_mbps: 1000 }],
      relationship_evidence: [adjacency, learned, link("wireless_association", "switch", "router", { layer: "wireless", ssid: "<Guest>" })] }),
    sensor("router", "Router", { relationship_evidence: [
      link("route", "router", "upstream", { layer: "logical", vlan_id: 17, subnet: "198.51.100.0/24" }),
      link("monitor_copy", "tap", "capture", { layer: "monitoring" }),
      link("guest_placement", "guest", "host", { layer: "virtual" }),
      link("monitoring_problem", "router", "zabbix", { layer: "monitoring", category: "operational", severity: 4, url: "https://zabbix.example.test/event" }),
      link("security_detection", "router", null, { layer: "security", name: "Port scan", severity_label: "high", severity_rank: 3, source_ip: "203.0.113.9", destination_ip: "192.0.2.8", destination_port: 22, protocol: "TCP" }),
    ] }),
  ];
  const matching = NO.netorbitAtlasRows(entities, "overview", { query: "switch.example.test lab 12" }).rows;
  assert.equal(matching.length, 1);
  assert.equal(matching[0].kind, "interface");
  assert.equal(NO.netorbitAtlasRows(entities, "logical", { vlan: "17", subnet: "198.51.100" }).rows.length, 1);
  assert.equal(NO.netorbitAtlasRows(entities, "logical", { vlan: "18" }).rows.length, 0);
  assert.equal(NO.netorbitAtlasRows(entities, "virtual").rows[0].title, "Guest placement");
  assert.match(NO.noAtlasDetail(NO.netorbitAtlasRows(entities, "wireless").rows[0]), /&lt;Guest&gt;/);
  const security = NO.netorbitAtlasRows(entities, "security").rows;
  assert.deepEqual(security.map((item) => item.title), ["Port scan"]);
  assert.match(NO.noAtlasDetail(security[0]), /203\.0\.113\.9.*192\.0\.2\.8:22.*TCP/);
  assert.match(NO.noAtlasDetail(NO.netorbitAtlasRows(entities, "performance").rows[0]), /High.*Open in Zabbix/);
  const physical = NO.netorbitAtlasRows(entities, "physical").rows;
  const overlay = NO.noAtlasLinks(physical, { switch: { x: 0, y: 0 }, router: { x: 100, y: 100 } }, "physical");
  assert.equal(overlay, "");
  assert.equal(NO.netorbitEvidenceGraph(entities, "physical").edges[0].kind, "protocol_adjacency");
});

test("the separation pass keeps a moved device's label angle in step with where it went", () => {
  const pos = { a: { x: 100, y: 100, a: 0, r: 100 }, b: { x: 105, y: 100, a: 0, r: 105 } };
  const moved = NO.netorbitSeparate(pos, [{ k: "a", r: 15, w: 1 }, { k: "b", r: 15, w: 1 }], 6, { x: 0, y: 100 });
  assert.ok(moved.size === 2);
  assert.ok(Math.hypot(pos.a.x - pos.b.x, pos.a.y - pos.b.y) >= 36 - 0.01);
  for (const k of ["a", "b"]) {
    assert.ok(Math.abs(pos[k].r - Math.hypot(pos[k].x, pos[k].y - 100)) < 0.01);
    assert.ok(Math.abs(pos[k].a - Math.atan2(pos[k].y - 100, pos[k].x)) < 1e-9);
  }
  // Weight 0 never moves.
  const fixed = { r: { x: 0, y: 0 }, d: { x: 1, y: 0 } };
  NO.netorbitSeparate(fixed, [{ k: "r", r: 32, w: 0 }, { k: "d", r: 15, w: 1 }]);
  assert.deepStrictEqual([fixed.r.x, fixed.r.y], [0, 0]);
  assert.ok(Math.hypot(fixed.d.x, fixed.d.y) >= 53 - 0.01);
});

test("a core switch with 60 devices and 17 hubs below it stays compact in every layout", () => {
  const hubs = [["r", null], ["sw", "r"]];
  for (let i = 0; i < 17; i++) hubs.push([`h${i}`, "sw"]);
  const m = model(hubs, { sw: 60, h2: 15 });
  m.internet = { key: "internet", status: "online" };
  for (const layout of ["radial", "balloon", "tree"]) {
    const D = netorbitDraw(m, {}, { layout, aspect: 1.7 });
    assertNoOverlap(m, D, `${layout} big switch`);
  }
  // Balloon: the switch's devices sit on a few close rings, not one huge one (that sent them ~1800 units out).
  const B = NO.netorbitBalloonLayout(m, { aspect: 1.7 });
  const far = Math.max(...m.devices.filter((d) => d.link === "sw").map((d) => Math.hypot(B.pos[d.key].x - B.pos.sw.x, B.pos[d.key].y - B.pos.sw.y)));
  assert.ok(far < 650, `balloon devices within reach of their switch (furthest ${far.toFixed(0)})`);
  // Tree: the 17 hubs wrap onto rows, and the switch's devices spread wide instead of a tall column.
  const T = NO.netorbitTreeLayout(m, { aspect: 1.7 });
  const rows = new Set(hubs.slice(2).map(([k]) => T.pos[k].y));
  assert.ok(rows.size >= 2, "hubs wrap onto more than one row");
  assert.ok(T.view.w < 2600, `tree view stays about a card wide (${T.view.w.toFixed(0)})`);
  const swRows = new Set(m.devices.filter((d) => d.link === "sw").map((d) => T.pos[d.key].y));
  assert.ok(swRows.size <= 8, `switch devices in a wide grid (${swRows.size} rows)`);
  // The line down to the later rows runs in a lane no device sits in.
  const x = T.pos.sw.x;
  for (const d of m.devices.filter((d) => d.link !== "sw")) assert.ok(Math.abs(T.pos[d.key].x - x) >= 15 + 10, `${d.key} clear of the trunk`);
});


test("offline colors escalate: orange while recently gone, red once gone longer than the offline time", () => {
  const m = model([["r", null], ["sw", "r"]], { sw: 2 });
  m.devices[0].status = "offline";
  m.devices[1].status = "gone";
  const D = netorbitDraw(m, {}, {});
  const line = (k) => D.scene.links.find((l) => l.k === k).color;
  assert.strictEqual(line("sw-d0"), "#fb923c", "just went offline: orange");
  assert.strictEqual(line("sw-d1"), "#ef4444", "gone past the offline time: red");
});

test("tree layout goes by levels: hubs at one depth line up across branches, even beside a very wide branch", () => {
  // The router has three switches; the FortiSwitch has one below it, the core switch a big grid and many APs.
  const hubs = [["r", null], ["forti", "r"], ["flex", "r"], ["core", "r"], ["forti2", "forti"]];
  const aps = [];
  for (let i = 0; i < 9; i++) { hubs.push([`ap${i}`, "core"]); aps.push(`ap${i}`); }
  const devs = { forti: 18, core: 24 };
  aps.forEach((a, i) => (devs[a] = 4 + (i % 4) * 3));
  const m = model(hubs, devs);
  m.internet = { key: "internet", status: "online" };
  const L = NO.netorbitTreeLayout(m, { aspect: 1.7 });
  assert.strictEqual(L.pos.forti.y, L.pos.core.y, "FortiSwitch level with the core switch");
  assert.strictEqual(L.pos.flex.y, L.pos.core.y, "Flex Mini level with the core switch");
  // Depth two: the FortiSwitch's child lines up with the first row of access points.
  const apY = Math.min(...aps.map((a) => L.pos[a].y));
  assert.strictEqual(L.pos.forti2.y, apY);
  // The APs (end-of-line hubs) still wrap onto rows rather than one endless line.
  assert.ok(new Set(aps.map((a) => L.pos[a].y)).size >= 2, "access points wrap");
  // Every level is below the one above, and nothing overlaps.
  assert.ok(L.pos.core.y > L.pos.r.y && apY > L.pos.core.y);
  assertNoOverlap(m, netorbitDraw(m, {}, { layout: "tree", aspect: 1.7 }), "levels");
});


test("port titles: a FortiGate's named ports read by name, switch ports by number", () => {
  assert.strictEqual(NO.noPortTitle(10, "b"), "b");
  assert.strictEqual(NO.noPortTitle(9, "internal3"), "internal3");
  assert.strictEqual(NO.noPortTitle(7, "Gi1/0/7"), "7 (Gi1/0/7)");
  assert.strictEqual(NO.noPortTitle(7, "port7"), "7");
  assert.strictEqual(NO.noPortTitle(7, null), "7");
  const v = NO.netorbitPortView({ key: "hub:gateway", kind: "hub", ports: [{ port: 3, name: "internal1", label: "int1", up: true, nodes: [] }] }, {}, {});
  assert.strictEqual(v[0].label, "int1");
});

test("modular TAP graph separates cable, forwarding and capture evidence in every layout", () => {
  const tap = require("./fixtures/atlas_rc2.json");
  const chassis = `tap:${tap.id}`, management = "hub:tap-management";
  const evidence = (relationship_type, local_device, local_interface, remote_device, remote_interface, context = {}) => ({
    relationship_type, local_device, local_interface, remote_device, remote_interface, context,
    classification: "confirmed", freshness: "current", source: "manual_tap",
  });
  const row = (type, from, device, to, context) => evidence(type, chassis, from, device, to, context);
  const ports = tap.modules.flatMap((mod) => ["network_ports", "monitor_ports"].flatMap((kind) => mod[kind].map((port) =>
    row("tap_port", `${mod.id}/${port}`, null, null, {
      port_role: kind === "monitor_ports" ? "monitor_output" : "network",
      management_node_key: management, management_resolution: "resolved", model: tap.model,
      aggregation_configured: tap.aggregate_ports.includes(`${mod.id}/${port}`),
    }))));
  const links = [
    ...tap.forwarding.map(({ from, to }) => row("tap_forwarding", from, chassis, to)),
    ...tap.copies.map(({ from, to, output }) => row("monitor_copy", from, chassis, output, {
      layer: "monitoring", observed_direction: { from, to },
    })),
    ...tap.cables.map(({ local_interface, remote_device, remote_interface, tool }) => row(
      tool ? "monitor_cabling" : "physical_cabling", local_interface, remote_device, remote_interface, { tool, layer: tool ? "monitoring" : "physical" },
    )),
    evidence("protocol_adjacency", "hub:gateway", "wan1", "192.0.2.240", "if-index:24"),
    evidence("protocol_adjacency", management, "pair-a/B", "192.0.2.240", "if-index:24"),
    evidence("mac_reachability", "hub:gateway", "lan1", "other-endpoint", "eth0"),
  ];
  const entity = (node_key, attributes = {}) => ({ entity_id: `sensor.${node_key}`, attributes: { node_key, ...attributes } });
  const entities = [
    entity("hub:gateway", { label: "Lab firewall", topology_role: "firewall", relationship_evidence: [...ports, ...links] }),
    entity(management, { label: "Lab TAP management" }),
    entity("192.0.2.240", { label: "West switch" }),
    entity("192.0.2.241", { label: "East switch" }),
  ];
  const physical = NO.netorbitEvidenceGraph(entities, "physical"), monitor = NO.netorbitEvidenceGraph(entities, "monitoring");
  // One box per inline pair. Both directions of a pair share one line that keeps both records.
  assert.deepEqual(physical.nodes.filter((node) => node.chassis).map((node) => [...node.ports.keys()]), [["pair-a/A", "pair-a/B"], ["pair-b/A", "pair-b/B"]]);
  assert.equal(physical.edges.filter((e) => e.kind === "physical_cabling").length, 4);
  const inline = physical.edges.filter((e) => e.kind === "tap_forwarding");
  assert.deepEqual(inline.map((e) => [e.both, e.observations.length]), [[true, 2], [true, 2]]);
  // LLDP that passes through the TAP stays with the cable and does not bypass it.
  assert.equal(physical.edges.some((e) => e.kind === "protocol_adjacency"), false);
  assert.equal(physical.edges.reduce((sum, e) => sum + e.passed.length, 0) > 0, true);
  assert.equal(physical.nodes.find((node) => node.key === "unresolved-uplink.example").unresolved, true);
  assert.equal(physical.nodes.find((node) => node.key === "hub:gateway").role, "Firewall");
  assert.equal(physical.nodes.some((node) => node.key === management), false);
  const output = (name) => monitor.nodes.find((node) => node.label === `Output ${name}`);
  assert.equal(monitor.edges.filter((e) => e.to === output("pair-b/M1") && e.kind === "monitor_copy").length, 2);
  assert.deepEqual([...output("pair-a/M1").ports.keys()], ["pair-a/A → pair-a/B only", "Cable"]);
  assert.equal(output("pair-b/spare").unused, true);
  assert.equal(monitor.edges.filter((e) => e.kind === "monitor_cabling").length, 2);
  assert.ok(NO.netorbitEvidenceGraph(entities, "monitoring", { query: "spare" }).nodes.find((node) => node.unused));
  assert.match(NO.netorbitAtlasPanels(entities, "monitoring", {}, () => null), /Not verified/);
  for (const [view, graph] of [["physical", physical], ["monitoring", monitor]]) {
    const { boxes } = NO.netorbitEvidenceLayout(graph), all = [...boxes.values()];
    assert.equal(all.length, graph.nodes.length);
    for (const [i, a] of all.entries()) for (const b of all.slice(i + 1)) {
      assert.ok(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y, view);
    }
    const svg = NO.netorbitEvidenceSvg(graph, view);
    assert.equal((svg.match(/data-kind=/g) || []).length, graph.edges.length);
    assert.equal((svg.match(/wire-head/g) || []).length, graph.edges.reduce((sum, edge) => sum + (edge.directional ? 1 : 0) + (edge.both ? 1 : 0), 0));
  }
});

test("virtual graph shows configured bridge memberships, guests, and only verified physical uplinks", () => {
  const fixture = require("./fixtures/atlas_rc4_proxmox.json");
  const host = "proxmox:synthetic-lab:node:pve-lab";
  const row = (relationship_type, local_device, local_interface, remote_device, remote_interface, context, freshness = "current") => ({
    relationship_type, local_device, local_interface, remote_device, remote_interface, context: { layer: "virtual", cluster: "synthetic-lab", ...context },
    classification: "confirmed", freshness, source: "proxmox:synthetic-lab:hosts",
  });
  const vm = "proxmox:synthetic-lab:guest:qemu:101";
  const lxc = "proxmox:synthetic-lab:guest:lxc:102";
  const rows = [
    row("virtual_host", host, null, null, null, { name: "pve-lab", status_value: "online" }),
    ...fixture["/nodes/pve-lab/network"].map((i) => row("virtual_host_interface", host, i.iface, null, null,
      { host: "pve-lab", interface_type: i.type, bridge_ports: i.bridge_ports?.split(" ") || [], mac: i.hwaddress, speed_mbps: i.speed })),
    row("guest_placement", vm, null, host, null, { name: "Example VM", kind: "qemu", status: "running", vmid: 101 }),
    row("guest_placement", lxc, null, host, null, { name: "Example LXC", kind: "lxc", status: "stopped", vmid: 102 }),
    row("virtual_interface", vm, "net0", host, "vmbr0", { bridge: "vmbr0", vlan_id: 40 }, "stale"),
    row("virtual_interface", lxc, "net0", host, "vmbr0", { bridge: "vmbr0", vlan_id: 17, guest_name: "eth0", addresses: ["198.51.100.42/24"] }),
    row("physical_cabling", "tap:synthetic", "A", host, "eno1", { layer: "physical" }),
    row("mac_reachability", host, "eno2", "example-switch", "eth0", { layer: "physical" }),
  ];
  const entities = [{ entity_id: "sensor.synthetic", attributes: { node_key: "hub:gateway", relationship_evidence: rows } }];
  const bridgeKey = JSON.stringify([host, "vmbr0"]);
  const graph = NO.netorbitVirtualGraph(entities, {}, undefined, new Set([`!${bridgeKey}`]));
  assert.equal(graph.edges.filter((edge) => edge.kind === "bridge_membership").length, 1);
  assert.equal(graph.edges.filter((edge) => edge.kind === "guest_network").length, 2);
  assert.equal(graph.edges.filter((edge) => edge.kind === "physical_cabling").length, 1);
  assert.equal(graph.nodes.find((node) => node.label === "eno1").jump.view, "physical");
  // Guest NICs are rows of their guest. The unused NIC is listed on the host, not drawn as a loose box.
  const qemu = graph.nodes.find((node) => node.key === vm), container = graph.nodes.find((node) => node.key === lxc);
  assert.deepEqual([...qemu.ports.values()].map((p) => [p.label, p.stale]), [["net0 · Configured VLAN 40", true]]);
  assert.deepEqual([...container.ports].map(([key, port]) => [key, port.label]), [["net0", "eth0 · Configured VLAN 17 · 198.51.100.42/24"]]);
  assert.equal(graph.nodes.some((node) => node.label === "eno2"), false);
  assert.deepEqual(graph.lanes.map((lane) => [lane.label, lane.guests, lane.loose.map((i) => i.name)]), [["pve-lab", 2, ["eno2"]]]);
  const closed = NO.netorbitVirtualGraph(entities, {}, undefined, new Set([host]));
  assert.deepEqual([closed.nodes.length, closed.edges.length, closed.lanes.length], [0, 0, 1]);
  const bridge = graph.nodes.find((node) => node.label === "vmbr0");
  const folded = NO.netorbitVirtualGraph(entities);
  assert.equal(bridge.key, bridgeKey);
  assert.equal(folded.edges.filter((edge) => edge.kind === "guest_network").length, 0);
  assert.ok(folded.nodes.find((node) => node.label === "vmbr0").lines.includes("2 guests"));
  const match = NO.netorbitVirtualGraph(entities, { query: "198.51.100.42", vlan: "17" });
  assert.equal(match.edges.filter((edge) => edge.kind === "guest_network").length, 1);
  assert.ok(match.nodes.some((node) => node.label === "eno1"));
  assert.match(NO.netorbitEvidenceSvg(graph, "virtual"), /data-kind="bridge_membership".*data-classification="confirmed"/s);
});

const atlasRow = (relationship_type, local_device, local_interface, remote_device, remote_interface, context = {}, extra = {}) => ({
  relationship_type, local_device, local_interface, remote_device, remote_interface, context, classification: "confirmed", freshness: "current", source: "test", observed_at: null, ...extra,
});
const atlasState = (node_key, label, attributes = {}) => ({ entity_id: `sensor.${node_key}`, state: "online", attributes: { node_key, label, kind: "hub", ...attributes } });

test("Wireless says how each access point connects back and which devices have a weak signal", () => {
  const phone = "00:00:5e:00:53:e1", lamp = "00:00:5e:00:53:e2", old = "00:00:5e:00:53:e3";
  const joined = (mac, ap, signal_dbm, freshness = "current") => atlasRow("wireless_association", mac, null, ap, null, { layer: "wireless", ssid: "<Lab>", band: "5 GHz", signal_dbm }, { freshness });
  const report = (ap) => atlasRow("unifi_device", ap, null, null, null, { device_role: "access_point", connected: true });
  const states = [
    atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: [atlasRow("protocol_adjacency", "hub:gateway", "lan1", "hub:sw", "Port 1"),
      atlasRow("physical_cabling", "hub:gateway", "lan3", "hub:house", null)] }),
    atlasState("hub:sw", "Switch", { topology_role: "switch" }), atlasState("hub:house", "House router", { topology_role: "access_point" }),
    atlasState("hub:wired", "Wired AP", { topology_role: "access_point", relationship_evidence: [report("hub:wired"),
      atlasRow("controller_uplink", "hub:wired", "Port 1", "hub:sw", "Port 3", { layer: "physical" }), joined(phone, "hub:wired", -60), joined(lamp, "hub:wired", -82), joined(old, "hub:wired", -90, "stale")] }),
    atlasState("hub:far", "Far AP", { topology_role: "access_point", relationship_evidence: [report("hub:far"), atlasRow("controller_uplink", "hub:far", null, "hub:wired", null, { layer: "wireless" })] }),
    ...[[phone, "Phone"], [lamp, "Lamp"], [old, "Gone"]].map(([key, label]) => atlasState(key, label, { kind: "device", link: "hub:wired" })),
    atlasState("00:00:5e:00:53:e4", "Tablet", { kind: "device", link: "hub:house" }),
  ];
  const panel = (ui) => NO.netorbitAtlasPanels(states, "wireless", {}, () => null, ui), html = panel({}), table = (name, text = html) => {
    const part = text.split(`aria-label="${name}"`)[1] || "";
    return part.split("</table>")[0].split("<tr>").slice(2).map((row) => row.split("</td>").slice(0, -1).map((cell) => cell.replace(/<[^>]+>/g, "").trim()));
  };
  assert.deepEqual(table("Access points"), [
    ["Far AP", "Mesh through Wired AP", "0", "Not reported", "Not reported"],
    ["House router", "Wired to Gateway lan3", "1 behind it", "Not reported", "Not reported"],
    ["Wired AP", "Wired to Switch Port 3", "3", "-82 dBm", "1"]]);
  assert.deepEqual(table("Weak signals").map((row) => row.slice(0, 3)), [["Lamp", "Wired AP", "-82 dBm"]], "a stale reading is not a weak signal now");
  assert.ok(!html.includes("<Lab>"));
  assert.equal(table("Weak signals", panel({ wirelessLimits: { minimum_signal_dbm: -55 } })).length, 2, "the owner's limit replaces the default");
  // A wired uplink the controller reports and a mesh link do not look alike.
  const graph = NO.netorbitEvidenceGraph(states, "wireless"), svg = NO.netorbitEvidenceSvg(graph, "wireless");
  const mesh = graph.edges.find((edge) => edge.kind === "wireless_uplink");
  assert.deepEqual([mesh.p.label, mesh.q.label], ["Mesh", "Mesh uplink"]);
  assert.match(svg, /atlas-wire[^"]*\bmesh\b/);
  assert.match(svg, /atlas-wire[^"]*\buplink\b/);
});

test("Virtual lists every guest with its addresses and the switch port it depends on", () => {
  const host = "proxmox:lab:node:host1", guest = (id) => `proxmox:lab:guest:qemu:${id}`, mac = (n) => `00:00:5e:00:53:${n}`;
  const row = (kind, a, ai, b, bi, context) => atlasRow(kind, a, ai, b, bi, { layer: "virtual", ...context });
  const nic = (id, name, bridge, n, extra) => row("virtual_interface", guest(id), name, host, bridge, { bridge, mac: mac(n), ...extra });
  const eth = (name, n) => row("virtual_host_interface", host, name, null, null, { interface_type: "eth", mac: mac(n) });
  const bridge = (name, ports) => row("virtual_host_interface", host, name, null, null, { interface_type: "bridge", bridge_ports: ports });
  const heard = (sw, port, n) => atlasRow("mac_reachability", sw, port, mac(n), null, { mac: mac(n) });
  const states = [
    atlasState("hub:gateway", "Firewall", { topology_role: "gateway", ip: "192.0.2.1", relationship_evidence: [
      row("virtual_host", host, null, null, null, { name: "host1", status_value: "online" }),
      eth("eno1", "a1"), eth("eno2", "a2"), eth("eno3", "a3"), bridge("lan", ["eno1"]), bridge("dmz", ["eno2"]), bridge("spare", ["eno3"]), bridge("inside", []), bridge("odd", ["usb0"]),
      row("guest_placement", guest(1), null, host, null, { name: "Web <1>", kind: "qemu", vmid: 1, status: "running", uptime: 90000 }),
      row("guest_placement", guest(2), null, host, null, { name: "Bait", kind: "qemu", vmid: 2, status: "running" }),
      row("guest_placement", guest(3), null, host, null, { name: "Archive", kind: "lxc", vmid: 3, status: "stopped" }),
      nic(1, "net0", "lan", "b1", { vlan_id: 20 }), nic(1, "net1", "inside", "b4"), nic(2, "net0", "dmz", "b2"), nic(2, "net1", "odd", "b5"), nic(2, "net2", "odd", "b6"), nic(3, "net0", "spare", "b3", { addresses: ["192.0.2.33/24"] }),
      atlasRow("physical_cabling", "hub:core", "Port 1", host, "eno1"),
      atlasRow("ip_reachability", "hub:gateway", "dmz", mac("b2"), null, { mac: mac("b2"), ip: "198.51.100.10" }, { source: "fortigate_arp", classification: "inferred" }),
      atlasRow("ip_reachability", "hub:gateway", "lan", mac("c9"), null, { mac: mac("c9"), ip: "192.0.2.99" }, { source: "fortigate_arp", classification: "inferred" }),
      ...[["lan", "192.0.2.0/24"], ["dmz", "198.51.100.0/24"]].map(([name, subnet]) => atlasRow("interface_configuration", "hub:gateway", name, null, null, { layer: "logical", vdom: "root", subnet, admin_status: "up" }, { source: "fortigate_interface_config" })),
    ] }),
    // The guest is heard on its own port and on the uplink of the next switch, which hears more.
    atlasState("hub:core", "Core", { topology_role: "switch", relationship_evidence: [heard("hub:core", "Port 9", "b2"), heard("hub:core", "Port 9", "b1"), heard("hub:core", "Port 9", "d1")] }),
    atlasState("hub:edge", "Edge", { topology_role: "switch", relationship_evidence: [heard("hub:edge", "Port 4", "b2")] }),
    atlasState(mac("b1"), "Web", { kind: "device", mac: mac("b1"), ip: "192.0.2.20" }),
  ];
  const html = NO.netorbitAtlasPanels(states, "virtual", {}, () => null), text = html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
  assert.ok(text.includes("host1 · Online · 2 of 3 running"));
  assert.match(text, /lan · VLAN 20 · 192\.0\.2\.20 .*eno1 → Core Port 1 recorded cable .*Stays inside the host/);
  assert.match(text, /dmz · 198\.51\.100\.10 .*eno2 → Edge Port 4 likely, its guests are heard there/);
  assert.match(text, /Archive.*Stopped.*192\.0\.2\.33.*eno3 switch port not known/);
  assert.ok(text.includes("odd · no address seen × 2") && text.includes("usb0 switch port not known × 2"), "a port missing from the host's list is not called internal");
  assert.ok(!html.includes("Web <1>"));
  const found = NO.netorbitAtlasPanels(states, "virtual", { query: "198.51.100.10" }, () => null);
  assert.ok(found.includes("Bait") && !found.includes("Archive"));
  const picture = NO.netorbitVirtualGraph(states);
  assert.ok(!picture.nodes.some((node) => node.guest), "the table lists the guests");
  assert.ok(picture.edges.some((edge) => edge.to.label === "eno2" && edge.from.label === "Edge" && edge.classification === "inferred"));
  const nets = NO.noNetworks(NO.netorbitAtlasIndex(states))[0].networks, on = (name) => nets.find((net) => net.name === name).devices.map((d) => [d.label, d.ip]);
  assert.deepEqual(on("dmz"), [["Bait", "198.51.100.10"]], "a network the scan doesn't cover is filled from ARP");
  assert.ok(!on("lan").some(([, ip]) => ip === "192.0.2.99"), "a scanned network is not");
});

test("Atlas draws a MAC-named access point port once whatever its spelling", () => {
  const entities = [
    atlasState("hub:sw", "Switch", { topology_role: "switch", relationship_evidence: [
      atlasRow("protocol_adjacency", "hub:sw", "0/3", "hub:ap", "00:00:5e:00:53:0a", { remote_interface_resolution: "unresolved" }),
      atlasRow("protocol_adjacency", "hub:sw", "0/3", "hub:ap", "00:00:5E:00:53:0A"),
      atlasRow("protocol_adjacency", "hub:sw", "0/3", "hub:ap", "0000.5E00.530A"),
      atlasRow("protocol_adjacency", "hub:sw", "0/4", "hub:ap", "00:00:5e:00:53:0b"),
    ] }),
    atlasState("hub:ap", "AP", { topology_role: "access_point" }),
  ];
  for (const view of ["wireless", "physical"]) {
    const ap = NO.netorbitEvidenceGraph(entities, view).nodes.find((node) => node.key === "hub:ap");
    assert.deepEqual([...ap.ports.keys()].sort(), ["00:00:5e:00:53:0a", "00:00:5e:00:53:0b"], view);
  }
});

test("Wireless follows the wired links between switches back to the gateway", () => {
  const link = (a, ap, b, bp, extra) => atlasRow("protocol_adjacency", a, ap, b, bp, {}, extra);
  const lab = (extra) => [
    atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: [link("hub:gateway", "lan1", "hub:core", "0/1")] }),
    atlasState("hub:core", "Core", { topology_role: "switch", relationship_evidence: [
      link("hub:core", "0/4", "hub:edge", "Port 1", extra), link("hub:core", "0/7", "hub:other", "Port 1")] }),
    atlasState("hub:edge", "Edge", { topology_role: "switch", relationship_evidence: [link("hub:edge", "Port 3", "hub:ap", "Port 1")] }),
    atlasState("hub:other", "No access point here", { topology_role: "switch" }),
    atlasState("hub:ap", "AP", { topology_role: "access_point" }),
  ];
  const pairs = (graph) => graph.edges.map((edge) => [edge.from.key, edge.to.key].join(">")).sort();
  assert.deepEqual(pairs(NO.netorbitEvidenceGraph(lab(), "wireless")), ["hub:core>hub:edge", "hub:edge>hub:ap", "hub:gateway>hub:core"]);
  const disputed = NO.netorbitEvidenceGraph(lab({ classification: "conflicting" }), "wireless");
  assert.equal(disputed.edges.find((edge) => edge.to.key === "hub:edge").classification, "conflicting");
  // Without evidence of the uplink nothing is drawn in its place.
  const cut = lab(); cut[1].attributes.relationship_evidence.shift();
  assert.deepEqual(pairs(NO.netorbitEvidenceGraph(cut, "wireless")), ["hub:edge>hub:ap"]);
});

test("Physical places mesh access points and says where guests and remote sites are", () => {
  const site = (key, name) => atlasRow("site_membership", key, null, `site:${name}`, null, { layer: "logical" });
  const guest = "proxmox:lab:guest:qemu:7", waiting = { connectivity: "reachable_attachment_unresolved" };
  const entities = [
    atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: [
      site("hub:gateway", "hq"), site("hub:branch", "branch"),
      atlasRow("protocol_adjacency", "hub:gateway", "lan1", "hub:ap", "Port 1"),
      atlasRow("guest_placement", guest, null, "proxmox:lab:node:host1", null, { layer: "virtual", name: "Fixture VM", host: "host1", kind: "qemu", vmid: 7 }),
      atlasRow("identity_match", "00:00:5e:00:53:77", null, guest, null, { layer: "identity" })] }),
    atlasState("hub:ap", "AP", { topology_role: "access_point" }),
    atlasState("hub:mesh", "Mesh AP", { topology_role: "access_point", relationship_evidence: [
      atlasRow("controller_uplink", "hub:mesh", null, "hub:ap", null, { layer: "wireless" })] }),
    atlasState("hub:branch", "Branch", { topology_role: "remote_gateway", ...waiting }),
    atlasState("00:00:5e:00:53:77", "Fixture VM", { kind: "device", ...waiting }),
    atlasState("hub:lost", "Unplaced", { topology_role: "access_point", ...waiting }),
  ];
  const graph = NO.netorbitEvidenceGraph(entities, "physical");
  const lines = (label) => graph.nodes.find((node) => node.label === label).lines.join(" | ");
  assert.deepEqual(graph.edges.filter((edge) => edge.kind === "wireless_uplink").map((edge) => [edge.from.key, edge.to.key]), [["hub:ap", "hub:mesh"]]);
  assert.match(lines("Fixture VM"), /Runs on host1/);
  assert.match(lines("Branch"), /Remote site branch/);
  assert.match(lines("Unplaced"), /attachment unresolved/);
  assert.doesNotMatch(lines("Fixture VM") + lines("Branch"), /attachment unresolved/);
});

test("A switch's own local Port 9 is its fixed port 0/9", () => {
  const entities = [
    atlasState("hub:core", "Core", { topology_role: "switch", interfaces: [{ name: "0/9", if_index: 9, if_type: 6, physical: true }],
      relationship_evidence: [atlasRow("protocol_adjacency", "hub:core", "0/9", "hub:ap", "Port 1")] }),
    atlasState("hub:ap", "AP", { topology_role: "access_point", relationship_evidence: [
      atlasRow("protocol_adjacency", "hub:ap", "Port 1", "hub:core", "local Port 9")] }),
  ];
  for (const view of ["physical", "wireless"]) {
    const { edges } = NO.netorbitEvidenceGraph(entities, view);
    assert.deepEqual(edges.map((edge) => [edge.p.key, edge.q.key, edge.classification]), [["0/9", "Port 1", "confirmed"]], view);
  }
});

test("A port named by hardware address in one source is the named port in another", () => {
  const mac = "00:00:5e:00:53:0a", lab = (rows) => [
    atlasState("hub:core", "Core", { topology_role: "switch", relationship_evidence: rows }),
    atlasState("hub:ap", "AP", { topology_role: "access_point" }),
  ];
  const lldp = (near, far) => atlasRow("protocol_adjacency", "hub:core", near, "hub:ap", far);
  const seen = (rows, view) => NO.netorbitEvidenceGraph(lab(rows), view).edges.map((edge) => [edge.p.key, edge.q.key, edge.classification].join(" ")).sort();
  const own = "00:00:5e:00:53:01";
  for (const view of ["physical", "wireless"]) {
    assert.deepEqual(seen([lldp("0/3", mac), lldp("0/3", "Port 1")], view), ["0/3 Port 1 confirmed"], view);
    // Each end by address in turn, and both ends at once.
    assert.deepEqual(seen([lldp(own, mac), lldp("Port 2", "Port 1"), lldp(own, "Port 1"), lldp("Port 2", mac)], view), ["Port 2 Port 1 confirmed"], view);
    // Two cables stay two when the address could be either.
    assert.equal(seen([lldp("0/3", "Port 1"), lldp("0/4", "Port 2"), lldp(own, mac)], view).length, 3, view);
  }
  // Two different named ports on one far port are still a real disagreement.
  assert.deepEqual(seen([lldp("0/3", "Port 1"), lldp("0/3", "Port 2")], "physical"), ["0/3 Port 1 conflicting", "0/3 Port 2 conflicting"]);
});

test("A remote site runs from its provider through its own gateway", () => {
  const cable = (a, ap, b, bp) => atlasRow("physical_cabling", a, ap, b, bp);
  const entities = [
    atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: [
      atlasRow("site_membership", "hub:gateway", null, "site:hq", null, { layer: "logical" }),
      ...["hub:branch", "hub:branch_isp", "hub:branch_sw", "hub:branch_ap"].map((key) => atlasRow("site_membership", key, null, "site:branch", null, { layer: "logical" }))] }),
    atlasState("hub:branch", "Branch", { topology_role: "remote_gateway", relationship_evidence: [
      cable("hub:branch", "wan1", "hub:branch_isp", null), cable("hub:branch", "internal1", "hub:branch_sw", "Port 1")] }),
    atlasState("hub:branch_isp", "Branch provider", { topology_role: "isp" }),
    atlasState("hub:branch_sw", "Branch switch", { topology_role: "switch", relationship_evidence: [
      atlasRow("protocol_adjacency", "hub:branch_sw", "Port 2", "hub:branch_ap", "Port 1"),
      atlasRow("protocol_adjacency", "hub:branch_sw", "Port 3", "hub:branch_camera", "eth0")] }),
    atlasState("hub:branch_ap", "Branch AP", { topology_role: "access_point" }),
    atlasState("hub:branch_camera", "Branch camera", { topology_role: "endpoint" }),
  ];
  const graph = NO.netorbitEvidenceGraph(entities, "physical"), layout = NO.netorbitEvidenceLayout(graph);
  const x = (key) => layout.boxes.get(graph.nodes.find((node) => node.key === key)).x;
  assert.ok(x("hub:branch_isp") < x("hub:branch"));
  assert.ok(x("hub:branch") < x("hub:branch_sw"));
  assert.ok(x("hub:branch_sw") < x("hub:branch_ap"));
  assert.equal(NO.netorbitEvidenceGraph(entities, "wireless").edges.map((edge) => [edge.from.key, edge.to.key].join(">")).sort().join(), "hub:branch>hub:branch_sw,hub:branch_sw>hub:branch_ap");
});

test("A verified cable keeps the role the controller reports for the far device", () => {
  const sw = "unifi:00:00:5e:00:53:21", ap = "unifi:00:00:5e:00:53:22";
  const controller = [
    atlasRow("unifi_device", sw, null, null, null, { device_role: "switch", controller_name: "Branch switch" }),
    atlasRow("unifi_device", ap, null, null, null, { device_role: "access_point", controller_name: "Branch AP" }),
    atlasRow("controller_uplink", ap, "Port 1", sw, "Port 2", { layer: "physical" }),
    atlasRow("wireless_association", "00:00:5e:00:53:30", null, ap, null, { layer: "wireless", ssid: "Fixture" }),
  ];
  const entities = (cableFirst) => {
    const cable = atlasRow("physical_cabling", "hub:branch", "internal1", sw, "Port 1", { remote_declared: true, remote_reference: "00:00:5e:00:53:21" });
    return [
      atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: controller }),
      atlasState("hub:branch", "Branch", { topology_role: "remote_gateway", relationship_evidence: cableFirst ? [cable] : [] }),
      atlasState("hub:late", "Late", { relationship_evidence: cableFirst ? [] : [cable] }),
    ];
  };
  for (const cableFirst of [true, false]) {
    const graph = NO.netorbitEvidenceGraph(entities(cableFirst), "wireless");
    const links = graph.edges.map((edge) => [edge.from.key, edge.to.key].sort().join(">")).sort();
    assert.ok(links.includes(["hub:branch", sw].sort().join(">")), `branch to switch, cable first ${cableFirst}: ${links}`);
    assert.equal(graph.nodes.find((node) => node.key === sw).role, "Switch");
  }
});

test("Physical puts guests on their Proxmox host and devices behind the hub the map found", () => {
  const waiting = { connectivity: "reachable_attachment_unresolved" }, host = "proxmox:lab:node:host1", guest = (id) => `proxmox:lab:guest:qemu:${id}`;
  const runs = (id, status, name) => atlasRow("guest_placement", guest(id), null, host, null, { layer: "virtual", name, host: "host1", kind: "qemu", vmid: id, status });
  const lab = (learned, placement) => [
    atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: [
      atlasRow("protocol_adjacency", "hub:gateway", "lan1", "hub:core", "Port 1"), atlasRow("physical_cabling", "hub:gateway", "lan3", "hub:router", null),
      atlasRow("virtual_host", host, null, null, null, { layer: "virtual", name: "host1" }), runs(1, "running", "Guest one"), runs(2, "running", "Guest two"), runs(3, "stopped", "Guest off"),
      atlasRow("identity_match", "00:00:5e:00:53:70", null, host, null, { layer: "identity" })] }),
    atlasState("hub:core", "Core", { topology_role: "switch", relationship_evidence: learned ? [atlasRow("mac_reachability", "hub:core", "Port 7", "00:00:5e:00:53:70", null)] : [] }),
    atlasState("hub:router", "House router", { topology_role: "access_point" }),
    atlasState("00:00:5e:00:53:70", "Host one", { kind: "device", link: "hub:core", placement: "snmp" }),
    atlasState("00:00:5e:00:53:71", "Tablet", { kind: "device", link: "hub:router", placement, ...waiting }),
    atlasState("00:00:5e:00:53:72", "Nowhere", { kind: "device", link: "hub:gateway", placement: "none", ...waiting }),
  ];
  const draw = (learned, placement, open = []) => NO.netorbitEvidenceGraph(lab(learned, placement), "physical", {}, undefined, new Set(open));
  const pairs = (graph) => graph.edges.map((edge) => `${edge.from.label}>${edge.to.label}`).sort();
  for (const learned of [true, false]) {
    const graph = draw(learned, "fortigate"), hostNode = graph.nodes.find((node) => node.key === host);
    assert.equal(hostNode.role, "Proxmox host");
    assert.deepEqual(pairs(graph), ["Core>" + hostNode.label, "Gateway>Core", "Gateway>House router", hostNode.label + ">Virtual machines", "House router>Learned endpoints"].sort(), `learned ${learned}`);
    assert.match(graph.nodes.find((node) => node.label === "Virtual machines").lines[0], /^2 running guests/);
  }
  const open = draw(true, "fortigate", ["physical:guests:" + host, "physical:group:hub:router"]);
  assert.ok(open.nodes.some((node) => node.label === "Guest one") && !open.nodes.some((node) => node.label === "Guest off"));
  assert.match(open.nodes.find((node) => node.label === "Tablet").lines.join(" | "), /Behind House router/);
  // Without a placement, a device is not given one.
  const unplaced = draw(true, "none");
  assert.ok(!pairs(unplaced).includes("House router>Learned endpoints"));
  assert.equal(unplaced.nodes.find((node) => node.key === "physical:group:standalone").lines[0], "2 devices");
});

test("Atlas draws one device and one link when several sources report them", () => {
  const unifi = "unifi:00:00:5e:00:53:10";
  const entities = [
    atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: [
      atlasRow("identity_match", unifi, null, "hub:sw", null, { layer: "identity" }, { classification: "inferred" }),
      atlasRow("unifi_device", unifi, null, null, null, { layer: "physical", controller_name: "SW in controller", device_role: "switch" }),
      atlasRow("protocol_adjacency", "hub:gateway", "lan1", "hub:sw", "Port 1", {}),
      atlasRow("protocol_adjacency", "hub:sw", "if-index:1", "hub:gateway", "lan1", {}),
      atlasRow("controller_uplink", unifi, null, "hub:gateway", null, { layer: "physical" }, { classification: "inferred" }),
      atlasRow("identity_match", "unifi:00:00:5e:00:53:11", null, null, null, { layer: "identity", label: "Barn switch", reason: "same_name_only", candidates: ["hub:sw"] }, { classification: "unknown" }),
      atlasRow("unifi_device", "unifi:00:00:5e:00:53:11", null, null, null, { layer: "physical", controller_name: "Barn switch", device_role: "switch" }),
      // Two cables between the same devices stay two links.
      atlasRow("physical_cabling", "hub:gateway", "lan2", "hub:sw", "Port 2", {}),
      atlasRow("mac_reachability", "hub:gateway", "lan3", "hub:sw", null, {}),
    ] }),
    atlasState("hub:sw", "Core switch", { topology_role: "endpoint", interfaces: [{ name: "Port 1", if_index: 1 }, { name: "Port 2", if_index: 2 }] }),
  ];
  const graph = NO.netorbitEvidenceGraph(entities, "physical");
  assert.deepEqual(graph.nodes.map((node) => node.label).sort(), ["Barn switch", "Core switch", "Gateway"]);
  assert.equal(graph.nodes.find((node) => node.label === "Core switch").role, "Switch");
  assert.deepEqual(graph.edges.map((e) => [e.kind, e.p.label, e.q.label, e.observations.length]).sort(), [
    ["controller_uplink", "Port not reported", "Port not reported", 1], ["physical_cabling", "lan2", "Port 2", 1], ["protocol_adjacency", "lan1", "Port 1", 2],
  ]);
  const barn = graph.nodes.find((node) => node.label === "Barn switch");
  assert.equal(barn.identity, "unknown");
  assert.match(NO.netorbitAtlasPanels(entities, "physical", {}, () => null), /Barn switch.*Only the name matches a map device.*Core switch/s);
});

test("Performance tells apart problems, old data, healthy and unmonitored devices", () => {
  const host = (key, id) => atlasRow("monitoring_host", key || `zabbix:host:${id}`, null, `zabbix:host:${id}`, null, { layer: "monitoring", host_id: id, name: `Host ${id}`, mapping_reason: key ? null : "no_device_with_this_address", candidate_nodes: [] });
  const metric = (key, iface, context, extra) => atlasRow("monitoring_metric", key, iface, "zabbix:host:1", null, { layer: "monitoring", item_id: "7", name: "Item", key: "system.cpu.util", metric: "system.cpu.util", units: "%", value: 12, supported: true, ...context }, extra);
  const problem = (key, context) => atlasRow("monitoring_problem", key, null, "zabbix:host:1", null, { layer: "monitoring", event_id: "1", name: "Disk is full", severity: 4, category: "operational", ...context });
  const names = ["bad", "old", "good", "bare"];
  const entities = names.map((name) => atlasState(`hub:${name}`, name, { hub_type: "switch", interfaces: [{ name: "Port 1", if_index: 1, speed_mbps: 1000 }, { name: "vlan9", if_index: 9 }] }));
  entities[0].attributes.relationship_evidence = [
    host("hub:bad", "1"), problem("hub:bad"), problem("hub:bad", { category: "security", name: "Intrusion" }), host("hub:old", "2"), host("hub:good", "3"), host(null, "4"),
    metric("hub:bad", "Port 1", { metric: "net.if.in", key: "net.if.in[ifHCInOctets.1]", units: "bps", value: 9e8, utilization_pct: 90 }),
    metric("hub:bad", "Port 1", { item_id: "8", metric: "net.if.in.errors", key: "net.if.in.errors[ifInErrors.1]", units: "pps", value: 3 }),
    metric("hub:old", null, {}, { freshness: "stale" }), metric("hub:good", null, {}),
  ];
  const graph = NO.noPerformanceGraph(entities, {}, () => null);
  assert.deepEqual(names.map((name) => graph.nodes.find((node) => node.label === name).overlay), ["problem", "stale", "healthy", "unmonitored"]);
  const bad = graph.nodes.find((node) => node.label === "bad");
  assert.equal(bad.health.active.length, 1);
  const html = NO.noHealthInspector(NO.netorbitAtlasIndex(entities), bad, bad.health, {}, 6);
  assert.match(html, /Disk is full/);
  assert.match(html, /Physical ports.*Port 1.*900 Mb\/s.*90%.*3 pps.*1 logical interface.*vlan9/s);
  assert.match(NO.netorbitAtlasPanels(entities, "performance", {}, () => null), /Host 4.*No map device has this host.*data-map-host="4"/s);
});

test("Atlas shows reciprocal LLDP and LACP member readings once per physical link", () => {
  const a = "hub:small", b = "hub:large", alias = "00:00:5e:00:53:01";
  const metric = (id, device, port, name, value, units, extra = {}, context = {}) =>
    atlasRow("monitoring_metric", device, port, "zabbix:host:11", null, {
      item_id: id, metric: name, key: `${name}[ifIndex:101]`, value, units, supported: true, interface_resolution: "resolved", ...context,
    }, { source: "zabbix_items", observed_at: "2026-01-01T00:01:00Z", ...extra });
  const evidence = [
    atlasRow("identity_match", alias, null, a, null),
    atlasRow("management_address", a, null, null, null, { ip: "192.0.2.240" }, { source: "fortiswitch_status" }),
    atlasRow("protocol_adjacency", alias, "Port 1", b, "port1", { protocol: "lldp" }),
    atlasRow("protocol_adjacency", b, "port1", a, "port1", { protocol: "lldp" }),
    atlasRow("protocol_adjacency", a, "port2", b, "port2", { protocol: "lldp" }),
    atlasRow("protocol_adjacency", b, "port2", a, "port2", { protocol: "lldp" }),
    atlasRow("protocol_adjacency", a, "lag1", b, "lag1", { protocol: "lacp" }),
    atlasRow("protocol_adjacency", b, "lag1", a, "lag1", { protocol: "lacp" }),
    ...[a, b].flatMap((device) => ["port1", "port2"].map((port) => atlasRow("aggregate_membership", device, port, device, "lag1"))),
    metric("1", a, "port1", "net.if.in", 120e6, "bps", {}, { utilization_pct: 12 }),
    metric("2", a, "port1", "net.if.out", 30e6, "bps", { freshness: "stale" }, { utilization_pct: 3 }),
    metric("3", b, "port1", "net.if.out", 100e6, "bps", {}, { utilization_pct: 10 }),
    metric("4", a, "port1", "net.if.in.errors", 2, "pps"),
    metric("5", a, "port1", "net.if.in.discards", 5, "pps"),
    metric("6", a, "port1", "net.if.speed", 1e9, "bps"),
    metric("7", a, null, "net.if.in", 990e6, "bps", {}, { name: "Unmatched reading", interface_resolution: "unresolved" }),
    metric("8", a, "lag1", "net.if.in", 970e6, "bps", {}, { utilization_pct: 97 }),
    metric("9", a, "port1", "net.if.in", 800e6, "bps", { freshness: "stale" }, { utilization_pct: 80 }),
  ];
  const interfaces = (length) => Array.from({ length }, (_, n) => ({ name: `port${n + 1}`, physical: true }));
  const states = [atlasState(a, "Small switch", { hub_type: "switch", interfaces: interfaces(10), relationship_evidence: evidence }),
    atlasState(b, "Large switch", { hub_type: "switch", interfaces: interfaces(28) })];
  const index = NO.netorbitAtlasIndex(states, () => null);
  for (const graph of [NO.netorbitEvidenceGraph(states, "physical"), NO.noPerformanceGraph(states, {}, () => null)]) {
    assert.equal(graph.nodes.length, 2);
    assert.equal(graph.edges.length, 2);
    const aNode = graph.nodes.find((node) => node.key === a), edge = graph.edges.find((link) => link.p.key === "port1");
    assert.equal(aNode.address, "192.0.2.240");
    assert.equal(edge.observations.length, 2);
    assert.equal(edge.loadText, "Peak port utilization 12%");
    const inspector = NO.noGraphInspector(index, edge, "edge");
    assert.match(inspector, /Link speed 1 Gb\/s.*Receive 120 Mb\/s \(12%\).*Transmit 30 Mb\/s · Stale.*Receive errors 2 pps.*Receive discards 5 pps/s);
    assert.match(inspector, /Large switch · port1.*Transmit 100 Mb\/s \(10%\)/s);
    assert.doesNotMatch(inspector, /800 Mb\/s|990 Mb\/s|97%/);
    if (aNode.health) {
      assert.equal(aNode.health.ports.size, 11);
      const health = NO.noHealthInspector(index, aNode, aNode.health, {}, 6);
      assert.match(health, /Unmatched reading.*Unresolved interface/s);
      assert.match(health, /RX history.*TX history.*1 logical interface.*lag1/s);
    }
  }
});

test("Performance keeps exact logical counters and a disconnected port's configured speed", () => {
  const key = "hub:switch", at = "2026-01-01T00:01:00Z", old = "2026-01-01T00:00:00Z";
  const iface = (name, kind, extra = {}) => ({
    name, interface_id: `fortiswitch:fixture:${name}`, interface_kind: kind, physical: kind === "physical", ...extra,
  });
  const states = [atlasState(key, "Managed switch", { hub_type: "switch",
    interfaces: [iface("port1", "physical", { up: false, configured_speed: 1000 }), iface("internal", "logical")],
    relationship_evidence: [
      atlasRow("interface_counters", key, "port1", null, null, { ...iface("port1", "physical", { configured_speed: 1000 }),
        layer: "performance", counters: { rx_packets: "18446744073709551614" }, counter_observed_at: { rx_packets: old },
      }, { source: "fortiswitch_status", observed_at: old, freshness: "stale" }),
      atlasRow("interface_counters", key, "internal", null, null, { ...iface("internal", "logical"),
        layer: "performance", counters: { rx_jabbers: "12000", tx_oversize: "30" },
        counter_rates: { rx_jabbers: 23, tx_oversize: 0 }, counter_observed_at: { rx_jabbers: at, tx_oversize: at },
      }, { source: "fortiswitch_status", observed_at: at }),
    ],
  })];
  const graph = NO.noPerformanceGraph(states, {}, () => null);
  const index = NO.netorbitAtlasIndex(states, () => null);
  const node = graph.nodes.find((node) => node.key === key);
  const inspector = NO.noHealthInspector(index, node, node.health, {}, 6);
  assert.match(inspector, /Configured 1 Gb\/s.*18446744073709551614.*Last known.*Down/s);
  assert.match(inspector, /Logical interface counters.*Ingress jabbers.*12000.*23 \/s.*Egress oversize/s);
  assert.doesNotMatch(NO.netorbitAtlasPanels(states, "security", {}, () => null), /jabbers|oversize/);
});

test("Security is quiet without detections and keeps control health apart", () => {
  const entities = [atlasState("hub:gateway", "Gateway", { relationship_evidence: [
    atlasRow("monitoring_problem", "hub:gateway", null, null, null, { layer: "monitoring", category: "operational", name: "High CPU", severity: 5 }),
    atlasRow("monitoring_problem", "hub:gateway", null, null, null, { layer: "monitoring", category: "security_control", name: "Old signatures", severity: 2 }),
    atlasRow("protocol_adjacency", "hub:gateway", "lan1", "x", null, {}, { classification: "conflicting" }),
  ], topology_collections: { utmstack_alerts: { status: "failed", reasons: ["missing_loganalyzer_read"] } } })];
  const quiet = NO.netorbitAtlasPanels(entities, "security", {}, () => null);
  assert.match(quiet, /Fix first.*Old signatures.*No active security detections.*loganalyzer\.read/s);
  assert.doesNotMatch(quiet, /High CPU|atlas-threat /);
  entities[0].attributes.relationship_evidence.push(atlasRow("security_detection", "hub:gateway", null, null, null, {
    layer: "security", provider: "utmstack", record_id: "1", name: "<b>Scan</b>", severity_label: "medium", severity_rank: 2, active: true, source_ip: "203.0.113.5", destination_ip: "192.0.2.1", destination_node: "hub:gateway", destination_match: "current IP address", providers: ["utmstack"], report_count: 1, reports: [],
  }));
  const loud = NO.netorbitAtlasPanels(entities, "security", {}, () => null);
  assert.match(loud, /&lt;b&gt;Scan.*203\.0\.113\.5.*Not on the map.*Gateway.*Show a possible network path/s);
  assert.match(loud, /data-from="203\.0\.113\.5" data-to="hub:gateway" aria-expanded="false"/);
  assert.match(NO.noTraceResult(NO.netorbitAtlasIndex(entities), { status: "unknown_path", paths: [] }, "detection:utmstack:1"),
    /Communication was reported/);
});

test("Security ranks missing protections and keeps silenced ones as known", () => {
  const warn = (device, name, extra) => atlasRow("monitoring_problem", device, null, null, null, { layer: "monitoring", category: "security_control", name, severity: 3, started_at: "2026-01-01T00:00:00Z", ...extra });
  const entities = [atlasState("hub:gateway", "Edge", { relationship_evidence: [
    warn("hub:gateway", "FortiGate: Service [IPS]: License status is Expired (10)", { suppressed: true }),
    warn("hub:gateway", "FortiGate: Service [Antivirus]: License status is Expired (10)", { suppressed: true }),
    warn("hub:gateway", "FortiGate: Service [Example Cloud]: License status is Pending (17)"), warn("hub:gateway", "FortiGate: Service [SMS]: License status is Not Licensed (14)"),
    warn("pc-a", "Windows: BitLocker [C:] is not enabled on enforced volume"),
    warn("pc-b", "Windows: BitLocker [C:] is not enabled on enforced volume"), warn("pc-b", "Windows: Defender real-time protection is off"),
  ] }), atlasState("pc-a", "Laptop A"), atlasState("pc-b", "Laptop B")];
  const table = NO.netorbitAtlasPanels(entities, "security", {}, () => null).split('aria-label="Fix first"')[1].split("</table>")[0].split("<tr>").slice(2);
  assert.match(table[0], /Laptop B.*Turn on Defender.*Fix now/s);
  assert.match(table[1], /Laptop A.*Turn on BitLocker.*When you can/s);
  assert.match(table[2], /Edge.*Renew the FortiGuard services \(2 warnings\).*IPS: Expired.*Known/s);
  assert.strictEqual(table.length, 3);
  const page = NO.netorbitAtlasPanels(entities, "security", {}, () => null);
  assert.match(page, /2 FortiGuard add-ons not licensed or pending aren/);
  assert.doesNotMatch(page, /Example Cloud|SMS/);
  entities[0].attributes.relationship_evidence.push(warn("hub:gateway", "FortiGate: Service [IPS]: License status is Not Licensed (14)"));
  assert.match(NO.netorbitAtlasPanels(entities, "security", {}, () => null), /IPS: Not/, "a service the firewall needs still counts");
  assert.doesNotMatch(NO.netorbitAtlasPanels(entities, "security", { query: "defender" }, () => null), /Laptop A/);
});

test("Security joins repeated alerts and shows what the internet can reach", () => {
  const recent = new Date(Date.now() - 36e5).toISOString();
  const logical = (type, iface, context, source) => atlasRow(type, "hub:gateway", iface, null, null, { layer: "logical", vdom: "root", ...context }, { source: source || "fortigate_interface_config:root" });
  const alert = (id, context) => atlasRow("security_detection", "hub:gateway", null, null, null, { layer: "security", provider: "utmstack", record_id: id, name: "Known bad address", severity_label: "low", severity_rank: 1, active: false,
    destination_ip: "203.0.113.2", destination_scope: "external", destination_match: "Unresolved attribution at the NAT boundary", destination_nat_boundary: "hub:gateway", source_scope: "external", last_seen: recent, ...context });
  const policy = (forwards) => logical("policy_relationship", null, { policy_id: 9, policy_order: 2, name: "Web in", source_interfaces: ["wan1"], destination_interfaces: ["dmz"], policy_action: "accept", policy_status: "enable", policy_limits: ["destination"], policy_services: [], forwards }, "fortigate_policies:root");
  const states = (rule) => [atlasState("hub:gateway", "Edge", { relationship_evidence: [
    logical("interface_configuration", "wan1", { role: "wan", admin_status: "up", address: "203.0.113.2/24", admin_access: ["https"] }),
    logical("interface_configuration", "dmz", { role: "dmz", admin_status: "up", address: "192.0.2.1/24", subnet: "192.0.2.0/24" }),
    logical("route", "wan1", { subnet: "0.0.0.0/0", default_route: true, configured: false }, "fortigate_ipv4_routes:root"), rule,
    alert("1", { source_ip: "198.51.100.1", destination_port: 443 }), alert("2", { source_ip: "198.51.100.2", destination_port: 443 }), alert("3", { source_ip: "198.51.100.2", destination_port: 22 }),
    alert("4", { source_ip: "192.0.2.9", source_scope: "internal", source_node: "web", destination_ip: "198.51.100.7", destination_match: null, destination_nat_boundary: null, action_result: "denied", active: true }),
  ] }), { ...atlasState("web", "Web server", { ip: "192.0.2.9" }), state: "online" }];
  const cells = (html, name) => html.split(`aria-label="${name}"`)[1].split("</table>")[0];
  const read = NO.netorbitAtlasPanels(states(policy([{ interface: "wan1", addresses: ["192.0.2.9"], protocol: "tcp", external_port: "443", port: "8443" }])), "security", {}, () => null);
  assert.match(cells(read, "Open to the internet"), /Edge itself.*Management by HTTPS.*Web server.*TCP 443 to port 8443.*Anyone.*2 alerts from 2 addresses/s);
  assert.match(cells(read, "Open alerts"), /Web server.*Known bad address.*To 198\.51\.100\.7.*blocked.*Open/s);
  const aged = states(policy([]));
  aged[0].attributes.relationship_evidence.forEach((row) => { if (row.relationship_type === "security_detection") row.freshness = "stale"; });
  assert.match(NO.netorbitAtlasPanels(aged, "security", {}, () => null), /No open alert in the latest read.*1 open when last read.*Was open/s);
  assert.match(cells(read, "Closed alerts"), /Internet address of Edge.*From 198\.51\.100\.1, 198\.51\.100\.2.*3 alerts/s);
  assert.strictEqual(cells(read, "Closed alerts").split("<tr>").length, 3, "one line for three alerts");
  assert.match(cells(NO.netorbitAtlasPanels(states(policy(null)), "security", {}, () => null), "Open to the internet"), /Something in dmz.*port forwards weren.*Anyone/s);
  assert.doesNotMatch(cells(NO.netorbitAtlasPanels(states(policy([])), "security", {}, () => null), "Open to the internet"), /Web in/);
});

test("collapsed or superseded alert traces ignore delayed results independently", async () => {
  const card = Object.create(NO.NetOrbitCard.prototype);
  card._atlasTraces = {};
  card._atlasPathSelection = {};
  card._renderAtlas = () => {};
  const responses = [];
  card._askAtlas = () => new Promise((resolve) => responses.push(resolve));
  const first = card._traceAtlas("a", "one", "two");
  const other = card._traceAtlas("b", "two", "three");
  card._clearAtlasTrace("a");
  const reopened = card._traceAtlas("a", "one", "two");
  responses[0]({ status: "stale" });
  responses[1]({ status: "working" });
  await Promise.all([first, other]);
  assert.equal(card._atlasTraces.a.loading, true);
  assert.equal(card._atlasTraces.b.status, "working");
  card._clearAtlasTrace("a");
  responses[2]({ status: "too late" });
  await reopened;
  assert.equal(card._atlasTraces.a, undefined);
  assert.equal(card._atlasActivePath, null);
});

test("dense physical topology groups endpoints with multiple learned attachments", () => {
  const keys = Array.from({ length: 72 }, (_, i) => `endpoint:${i}`);
  const states = ["first", "second"].map((switchKey) => atlasState(switchKey, switchKey, {
    kind: "hub", topology_role: "switch", relationship_evidence: keys.map((key, i) =>
      atlasRow("mac_reachability", switchKey, `port${i}`, key, null, { layer: "logical" })),
  })).concat(keys.map((key) => atlasState(key, key, { kind: "device", topology_role: "endpoint" })));
  const overview = NO.netorbitEvidenceGraph(states, "physical", {});
  assert.ok(overview.nodes.length < 15);
  assert.equal(overview.nodes.filter((node) => node.group).length, 1);
  const focused = NO.netorbitEvidenceGraph(states, "physical", { query: "endpoint:71" });
  assert.equal(focused.edges.length, 2);
  assert.equal(focused.nodes.length, 3);
});

test("a failed collector names its UniFi entry and the Zabbix method to allow", () => {
  assert.match(NO.noAtlasCollectionMessage("unifi_ports:abc", { status: "failed", reasons: ["controller_disconnected"], label: "Default" }), /^UniFi "Default" failed · .*Other entries are not affected/);
  assert.match(NO.noAtlasCollectionMessage("zabbix_history", { status: "failed", reasons: ["method_not_allowed_by_role"] }), /history\.get/);
});

test("a client on its drawn access point gets no second line", () => {
  const wireless = (ap, freshness) => ({ row: atlasRow("wireless_association", "phone", null, ap, null, { layer: "wireless" }, { freshness }) });
  const at = { phone: { x: 0, y: 0 }, "hub:a": { x: 10, y: 0 }, "hub:b": { x: 0, y: 10 } };
  assert.equal(NO.noAtlasLinks([wireless("hub:a", "current"), wireless("hub:b", "stale")], at, "wireless", { phone: "hub:a" }), "");
  assert.equal((NO.noAtlasLinks([wireless("hub:b", "current"), wireless("hub:b", "current")], at, "wireless", { phone: "hub:a" }).match(/<path/g) || []).length, 1);
});

test("the card avoids syntax that older tablet browsers cannot read", () => {
  const source = require("node:fs").readFileSync(require.resolve("../custom_components/netorbit/frontend/netorbit-card.js"), "utf8");
  assert.deepEqual(source.split("\n").filter((line) => /\?\.[a-zA-Z[(]|\?\?|\|\|=|&&=/.test(line)), []);
});


test("Atlas history scales subsecond latency to readable units", () => {
  const { noMeasure } = require("../custom_components/netorbit/frontend/netorbit-card.js");
  assert.equal(noMeasure(.0012, "s"), "1.2 ms");
  assert.equal(noMeasure(.0004, "s"), "400 µs");
  assert.equal(noMeasure(.0004, "bps"), "0.0004 b/s");
});

test("Physical collapses even a single FDB endpoint and leaves its port evidence available", () => {
  const core = "hub:core", endpoint = "00:00:5e:00:53:03";
  const states = [
    atlasState(core, "Example core", { topology_role: "switch", interfaces: [{ name: "0/3" }], relationship_evidence: [
      atlasRow("mac_reachability", core, "0/3", endpoint, null, { mac: endpoint, fdb_id: 7 }, { classification: "inferred" }),
    ] }),
    atlasState(endpoint, "Example console", { kind: "device", topology_role: "endpoint" }),
  ];
  const graph = NO.netorbitEvidenceGraph(states, "physical");
  assert.equal(graph.nodes.some((node) => node.key === endpoint), false);
  const group = graph.nodes.find((node) => node.group);
  assert.equal(graph.edges[0].kind, "endpoint_reachability");
  assert.equal(graph.edges[0].observations[0].local_interface, "0/3");
  assert.ok(NO.netorbitEvidenceGraph(states, "physical", {}, undefined, new Set([group.key])).nodes.some((node) => node.key === endpoint));
});

test("Overview projects a legacy consumer hub as an endpoint with its existing entity", () => {
  const card = Object.create(globalThis.NetOrbitCard.prototype);
  card._hass = { entities: {} };
  card._config = {};
  card._offlineColors = () => false;
  card._entities = () => [
    atlasState("hub:gateway", "Fixture gateway", { topology_role: "gateway", link: null }),
    atlasState("hub:console", "Fixture console", { topology_role: "endpoint", endpoint_type: "gaming", link: "hub:gateway" }),
  ];
  const model = card._model();
  assert.deepEqual(Object.keys(model.hubs), ["hub:gateway"]);
  assert.equal(model.devices[0].key, "hub:console");
  assert.equal(model.devices[0].kind, "hub");
  assert.equal(model.devices[0].entity, card._entities()[1].entity_id);
  assert.equal(model.devices[0].icon, "mdi:gamepad-variant");
});

test("Monitoring separates SPAN provenance", () => {
  const a = "hub:gateway", b = "hub:branch", stamp = "2026-12-18T12:00:00+00:00";
  const states = [
    atlasState(a, "Fixture gateway"),
    atlasState(b, "Fixture branch", { topology_role: "remote_gateway", relationship_evidence: [
      atlasRow("span_observation", b, "lan1", b, "monitor0", { layer: "monitoring", direction: "rx" },
        { source: "manual_span", observed_at: stamp }),
    ] }),
  ];
  const monitoring = NO.netorbitAtlasPanels(states, "monitoring", {}, () => null);
  assert.match(monitoring, /Administrator-confirmed SPAN.*lan1.*monitor0.*FortiGate reads supply no SPAN evidence/s);
  assert.match(monitoring, /Forwarding attachment at lan1 is unverified/);
  assert.match(monitoring, /Receiving cable and packet delivery from monitor0 are unverified/);
});

test("Capture details separate missing ingress, application processing and receiver receipt", () => {
  const tap = "tap:fixture", sensor = "hub:fixture-sensor", unrelated = "hub:other-sensor";
  const stage = { layer: "monitoring", tap_id: tap, output: "M1" };
  const states = [atlasState(tap, "Lab TAP", { relationship_evidence: [
    atlasRow("tap_port", tap, "M1", null, null, { layer: "monitoring", port_role: "monitor_output" }),
    atlasRow("monitor_copy", tap, "A", tap, "M1", { layer: "monitoring", observed_direction: { from: "A", to: "B" } }),
    atlasRow("monitor_cabling", tap, "M1", sensor, "eno1", { layer: "monitoring", remote_device_resolution: "resolved" }),
    atlasRow("capture_telemetry", sensor, "eno1", null, null, { ...stage, stage: "interface_ingress", value: null }, { freshness: "unknown" }),
    atlasRow("application_ingestion", sensor, null, null, null,
      { ...stage, verification_status: "receiver_confirmation", value: null }),
    atlasRow("monitoring_metric", sensor, null, null, null,
      { ...stage, key: "corelight.zeek_processed_packets", value: 0, units: "packets" }),
    atlasRow("monitoring_metric", unrelated, null, null, null,
      { ...stage, key: "corelight.zeek_processed_packets", name: "Unrelated positive processing", value: 110, units: "packets" }),
  ], topology_collections: { zabbix_items: { status: "failed", reasons: ["request_timeout"] } } }),
  atlasState(sensor, "Lab Sensor"), atlasState(unrelated, "Other Sensor")];
  const html = NO.netorbitAtlasPanels(states, "monitoring", {}, () => null);
  assert.match(html, /No recent reading|No traffic counter/);
  assert.match(html, /RX unverified[\s\S]*No Zeek packets processed in this sample/);
  assert.match(html, /Collector availability[\s\S]*Zabbix items failed[\s\S]*Collection timed out/);
  assert.doesNotMatch(html, /No RX in this sample|Receiver receipt reported|Unrelated positive processing|Packet loss/);
});

test("Performance groups each device's trouble and says whether it is getting worse", () => {
  const row = (kind, key, context, extra) => atlasRow(kind, key, null, null, null, { layer: "monitoring", ...context }, { source: "zabbix_items", ...extra });
  const problem = (key, name, severity, started_at, context) => row("monitoring_problem", key, { name, severity, category: "operational", started_at, ...context }, { source: "zabbix_problems" });
  const use = (key, usage, k, value, past, extra) => row("monitoring_metric", key, { usage, key: k, name: k, value, units: "%", supported: true, average_1h: value, ...past }, extra);
  const nas = "00:00:5e:00:53:91", laptop = "00:00:5e:00:53:92", states = [
    atlasState("hub:gateway", "Firewall", { topology_role: "gateway", relationship_evidence: [problem("hub:gateway", "Service [IPS]: License status is Expired (10)", 3, "2026-01-01T00:00:00+00:00")] }),
    atlasState("hub:sw", "Switch", { topology_role: "switch", relationship_evidence: [
      problem("hub:sw", "ICMP Ping: Unavailable by ICMP ping", 4, "2026-01-02T00:00:00+00:00"), problem("hub:sw", "Interface Port 4: Link down", 3, "2026-01-02T00:00:05+00:00"),
      problem("hub:sw", "Memory is high <b>", 3, "2026-01-02T00:00:05+00:00", { suppressed: true })] }),
    atlasState("hub:host", "Host", { topology_role: "switch", relationship_evidence: [use("hub:host", "cpu", "system.cpu.util", 96, { average_7d_ago: 95 }), use("hub:host", "memory", "vm.memory.util", 40, { average_7d_ago: 41 })] }),
    atlasState(nas, "Store", { kind: "device", relationship_evidence: [use(nas, "disk", "vfs.fs.dependent.size[/data,pused]", 90, { average_7d_ago: 83 }), use(nas, "disk", "vfs.fs.size[/old,pused]", 99, { average_7d_ago: 50 }, { freshness: "stale" }),
      problem(nas, "FS [/data]: Space is critically low", 3, "2026-01-03T00:00:00+00:00")] }),
    atlasState(laptop, "Laptop", { kind: "device", sleepy: true, relationship_evidence: [problem(laptop, "Unavailable by ICMP ping", 4, "2026-01-04T00:00:00+00:00")] }),
  ];
  const html = NO.noPerformanceFindings(NO.netorbitAtlasIndex(states), {}), table = (name) => (html.split(`aria-label="${name}"`)[1] || "").split("</table>")[0].split("<tr>").slice(2)
    .map((item) => item.split("</td>").slice(0, -1).map((cell) => cell.replace(/<details[\s\S]*<\/details>/, "").replace(/<[^>]+>/g, "").trim()));
  assert.deepEqual(table("Performance findings").map((cells) => [cells[0], cells[1], cells[2], cells[4]]), [
    ["Switch", "Unavailable by ICMP ping", "Not responding", "—"],
    ["Host", "CPU 96% used", "CPU high", "Steady +1.0 points in 7 days"],
    ["Store", "Disk /data 90% used", "Filling up", "Getting worse +7.0 points in 7 days"]]);
  assert.deepEqual(table("Disks filling up").map((cells) => [cells[0], cells[1], cells[4]]), [["Store", "/data", "10 days"]]);
  assert.deepEqual(table("Other open warnings").map((cells) => [cells[0], cells[2]]), [["Laptop", "Asleep or off"], ["Firewall", "Average"]]);
  assert.ok(html.includes("Interface Port 4: Link down") && !html.includes("Memory is high"), "related warnings fold in, suppressed ones stay out");
});

test("Monitoring says whether each TAP output receives traffic, when a direction was proven, and what is not watched", () => {
  const tap = "tap:fixture", fw = "hub:gateway", put = (kind, a, ai, b, bi, context, extra) => atlasRow(kind, a, ai, b, bi, { layer: "monitoring", ...context }, extra);
  const at = (out) => ({ tap_id: tap, output: out }), copy = (from, to, out) => put("monitor_copy", tap, from, tap, out, { observed_direction: { from, to } });
  const cable = (out, port) => put("monitor_cabling", tap, out, "hub:sensor", port, { remote_device_resolution: "resolved" });
  const counter = (out, port, value, extra) => put("capture_telemetry", "hub:sensor", port, null, null, { ...at(out), key: `net.if.in[${port}]`, value, units: "bps", stage: "interface_ingress", observation: value ? "observed" : "no_ingress_in_sample" }, extra);
  const proof = (out, from, to, observed_at) => put("capture_delivery", tap, out, tap, from, { ...at(out), observed_direction: { from, to } }, { observed_at, freshness: "stale" });
  const states = [
    atlasState(fw, "Firewall", { topology_role: "gateway", relationship_evidence: [
      atlasRow("physical_cabling", fw, "wan1", tap, "B1"), atlasRow("physical_cabling", "hub:isp", null, tap, "A1"),
      atlasRow("protocol_adjacency", fw, "wan1", "hub:isp", null), atlasRow("protocol_adjacency", fw, "lan1", "hub:core", "Port 1")] }),
    atlasState("hub:isp", "Provider", { topology_role: "isp" }), atlasState("hub:core", "Core", { topology_role: "switch", link: fw }), atlasState("hub:sensor", "Sensor"),
    atlasState("hub:ap", "Radio", { topology_role: "access_point", link: "hub:core" }), atlasState("00:00:5e:00:53:f1", "Phone", { kind: "device", link: "hub:ap" }),
    atlasState(tap, "Lab TAP", { relationship_evidence: [
      ...["C1", "C2", "C3", "C4", "C5", "D1"].flatMap((out) => [put("tap_port", tap, out, null, null, { port_role: "monitor_output" }), copy("A1", "B1", out), copy("B1", "A1", out)]),
      cable("C1", "e1"), counter("C1", "e1", 18e6), counter("C1", "bridge0", 0, { observed_at: new Date().toISOString() }), proof("C1", "A1", "B1", "2026-01-05T12:00:00+00:00"), proof("C1", "B1", "A1", "2026-01-05T12:00:00+00:00"),
      cable("C2", "e2"), counter("C2", "e2", 0), cable("C3", "e3"), counter("C3", "e3", 5e6, { freshness: "stale" }), cable("C4", "e4"),
      cable("C5", "e5"), put("capture_telemetry", "hub:sensor", null, null, null, { ...at("C5"), key: "corelight.suricata_packets_s", value: 1383, units: "!pps", stage: "application_processing" }),
      put("capture_telemetry", "hub:sensor", null, null, null, { ...at("C4"), key: "corelight.suricata_packets", value: 9000, units: "packets", stage: "application_processing" })] }),
  ];
  const html = NO.netorbitAtlasPanels(states, "monitoring", {}, () => null), table = (name) => (html.split(`aria-label="${name}"`)[1] || "").split("</table>")[0].split("<tr>").slice(2)
    .map((row) => row.split("</td>").slice(0, -1).map((cell) => cell.replace(/<[^>]+>/g, "").trim()));
  const rows = table("TAP outputs");
  assert.equal(rows[0][1], "Provider ↔ Firewall wan1");
  assert.equal(rows[0][2], "Sensor e1");
  assert.match(rows[0][3], /^Receiving 18 Mb\/s$/);
  assert.equal(rows[0][5], `2 of 2 · ${new Date("2026-01-05T12:00:00+00:00").toLocaleDateString()}`, "a dated check stays visible after it stops being current");
  assert.deepEqual(rows.slice(1).map((row) => [row[0], row[3].replace(/ [\d.]+ .?b\/s$/, "")]), [["C2", "No traffic"], ["C3", "No recent reading"], ["C4", "No traffic counter"], ["C5", `Receiving ${(1383).toLocaleString()} pps`], ["D1", "Not connected"]],
    "a packet total alone does not prove traffic now");
  assert.deepEqual(table("Links the TAP does not watch"), [["Core", "lan1", "1"]]);
  const sensor = NO.netorbitEvidenceGraph(states, "monitoring").nodes.find((node) => node.label === "Sensor" && node.lines.some((line) => line.startsWith("Receiving")));
  assert.ok(sensor.lines.includes("Receiving · 18 Mb/s"));
});

test("Monitoring separates current omissions, prior carry-forward gaps and live collection", () => {
  const states = [atlasState("hub:gateway", "Fixture gateway", {
    topology_collections: { zabbix_items: { status: "success", reasons: [] } },
    snapshot_retention: { status: "partial", omitted: { capture: 2, other: 40 }, previous_omitted: { reachability: 5 } },
  })];
  const html = NO.netorbitAtlasPanels(states, "monitoring", {}, () => null);
  assert.match(html, /Collector availability[\s\S]*Zabbix items success[\s\S]*Snapshot retention · evidence omitted/);
  assert.match(html, /Evidence omitted from the current snapshot[\s\S]*2 capture records[\s\S]*40 other evidence records/);
  assert.match(html, /prior snapshot was unavailable to carry forward after restart[\s\S]*5 learned reachability records/);
  assert.doesNotMatch(html, /Zabbix items partial|Packet loss|RX observed/);
  states[0].attributes.snapshot_retention.omitted = {};
  const historical = NO.netorbitAtlasPanels(states, "monitoring", {}, () => null);
  assert.match(historical, /Snapshot retention · prior omissions[\s\S]*5 learned reachability records/);
  assert.doesNotMatch(historical, /Evidence omitted from the current snapshot/);
});

test("One sensor receipt appears once when two TAP outputs share the sensor", () => {
  const tap = "tap:fixture", sensor = "hub:fixture-sensor", stamp = "2026-01-01T12:00:00+00:00";
  const key = "corelight.export.last_received[utmstack]", value = Date.parse(stamp) / 1000;
  const tapRows = ["M1", "M2"].flatMap((output, i) => {
    const nic = `eno${i}`;
    return [
      atlasRow("tap_port", tap, output, null, null, { layer: "monitoring", port_role: "monitor_output" }),
      atlasRow("monitor_cabling", tap, output, sensor, nic, { layer: "monitoring", remote_device_resolution: "resolved" }),
      atlasRow("application_ingestion", sensor, nic, "zabbix:host:1", null, {
        layer: "monitoring", tap_id: tap, output, key, value, receipt_scope: "sensor", verification_status: "receiver_confirmation",
      }, { observed_at: stamp }),
    ];
  });
  const states = [atlasState(tap, "Lab TAP", { relationship_evidence: tapRows }),
    atlasState(sensor, "Lab Sensor", { relationship_evidence: [
      atlasRow("monitoring_metric", sensor, null, "zabbix:host:1", null, { key, value, host_id: "1", supported: true }, { observed_at: stamp }),
    ] })];
  const html = NO.netorbitAtlasPanels(states, "monitoring", {}, () => null);
  assert.match(html, /Lab TAP · M1[\s\S]*Lab TAP · M2[\s\S]*Corelight sensor: Lab Sensor[\s\S]*Corelight receivers/);
  assert.equal((html.match(/<td>UTMStack<\/td>/g) || []).length, 1);
  assert.doesNotMatch(html, /Receiver receipt reported|\>Receiver ingestion\</);
  assert.ok(NO.netorbitAtlasRows(states, "monitoring").rows.every(({ row }) => row?.relationship_type !== "application_ingestion"));
  assert.ok(NO.netorbitAtlasRows(states, "overview", { query: "receiver" }).rows.every(({ row }) =>
    row?.relationship_type !== "application_ingestion"));
});

test("Corelight badges require supported evidence and publication cadence is independent", () => {
  const sensor = "hub:fixture-sensor", stamp = "2026-01-01T12:00:00+00:00";
  const metric = (key, value, status_value, supported, fresh = "current") => atlasRow(
    "monitoring_metric", sensor, null, "zabbix:host:1",
    null, { key, value, status_value, supported, sample_state: supported ? undefined : "unsupported" },
    { freshness: fresh, classification: supported ? "confirmed" : "unknown", observed_at: stamp });
  const states = [atlasState(sensor, "Lab Sensor", { relationship_evidence: [
    metric("corelight.source.zeek.state", 1, null, false),
    metric("corelight.publication.zeek.state", null, "on_schedule", true),
    metric("corelight.source.suricata.state", 1, null, true),
    metric("corelight.publication.suricata.state", null, "on_schedule", false),
    metric("corelight.suricata_drop_percent", 0, null, true),
    metric("corelight.zeek_drop_percent", null, null, true, "unknown"),
    metric("corelight.collector.execution_ms", 10, null, false),
  ] })];
  const html = NO.netorbitAtlasPanels(states, "monitoring", {}, () => null);
  assert.match(html, /Zeek workers<\/b> <span class="atlas-pill warn">Unsupported/);
  assert.equal((html.match(/atlas-pill good">On schedule/g) || []).length, 1);
  assert.match(html, /On schedule · last known · Unsupported/);
  assert.match(html, /Suricata<\/b> <span class="atlas-pill good">Fresh/);
  assert.match(html, /<dd>0<\/dd>/);
  assert.match(html, /No value reported/);
  assert.doesNotMatch(html, /atlas-pill good">Collector reporting/);
});

test("the tree draws the provider between the Internet and the gateway, and a branch provider stays in its branch", () => {
  const m = model([["r", null], ["isp", "r"], ["sw", "r"], ["branch", "r"], ["bisp", "branch"]], { sw: 3 });
  for (const k of ["isp", "bisp"]) m.hubs[k].topology_role = "isp";
  for (const h of Object.values(m.hubs)) h.kind = "hub";
  m.internet = { key: "internet", status: "online" };
  const D = netorbitDraw(m, {}, { layout: "tree", aspect: 1.7 });
  const at = (k) => D.scene.nodes.find((n) => n.k === k);
  assert.ok(at("internet").y < at("isp").y && at("isp").y < at("r").y, "Internet, provider, gateway from the top");
  assert.strictEqual(D.scene.nodes.filter((n) => n.k === "isp").length, 1);
  assert.ok(at("bisp").y > at("branch").y);
  assert.ok(D.gfx.includes('data-key="isp"') || JSON.stringify(D).includes('data-key=\\"isp\\"'), "the provider can still be opened");
  assert.strictEqual(D.scene.hubLabels.find((l) => l.k === "bisp").sub, "Internet provider");
  assertNoOverlap(m, D, "provider");
  // Without the Internet node, or with something behind it, the provider stays where the settings put it.
  m.devices.push({ key: "x", link: "isp", label: "x" });
  const E = netorbitDraw(m, {}, { layout: "tree", aspect: 1.7 });
  assert.ok(E.scene.nodes.find((n) => n.k === "isp").y > E.scene.nodes.find((n) => n.k === "r").y);
});


test("Physical groups a device behind the switch it is plugged into, not one that heard it pass through", () => {
  const pc = "00:00:5e:00:53:80", far = "00:00:5e:00:53:81";
  const lab = (controller) => [
    atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: [
      atlasRow("protocol_adjacency", "hub:gateway", "lan1", "hub:a", "port11"), atlasRow("physical_cabling", "hub:gateway", "lan4", "hub:z", "Port 1")] }),
    atlasState("hub:a", "Aggregation", { topology_role: "switch", relationship_evidence: [
      atlasRow("mac_reachability", "hub:a", "port11", pc, null), atlasRow("mac_reachability", "hub:a", "port4", far, null)] }),
    atlasState("hub:z", "Office", { topology_role: "switch", relationship_evidence: controller
      ? [atlasRow("controller_client_port", "hub:z", "Port 2", pc, null)] : [atlasRow("mac_reachability", "hub:z", "Port 2", pc, null)] }),
    atlasState(pc, "Desk PC", { kind: "device", topology_role: "endpoint", link: "hub:z" }),
    atlasState(far, "Server", { kind: "device", topology_role: "endpoint", link: "hub:a" }),
  ];
  for (const controller of [true, false]) {
    const graph = NO.netorbitEvidenceGraph(lab(controller), "physical");
    const members = (hub) => (graph.nodes.find((node) => node.key === "physical:group:" + hub) || { details: [] }).details;
    assert.deepEqual([members("hub:z"), members("hub:a")], [["Desk PC"], ["Server"]], `controller ${controller}`);
  }
  // A host whose cable is recorded is drawn on that cable only. Without one, the pass-through report is all there is.
  const host = "00:00:5e:00:53:82";
  for (const cabled of [true, false]) {
    const states = lab(true);
    states.push(atlasState(host, "Host", { kind: "device", topology_role: "server", link: "hub:gateway", relationship_evidence: cabled
      ? [atlasRow("physical_cabling", host, "eth0", "hub:gateway", "lan2")] : [] }));
    states[1].attributes.relationship_evidence.push(atlasRow("mac_reachability", "hub:a", "port11", host, null));
    const graph = NO.netorbitEvidenceGraph(states, "physical");
    const from = graph.edges.filter((edge) => edge.from.key === host || edge.to.key === host).map((edge) => edge.kind);
    if (cabled) assert.deepEqual(from, ["physical_cabling"]);
  }
});

test("a switch that names its uplink two ways does not claim what it hears there", () => {
  // The access switch hears everything on port 25, which its neighbor report calls 0/25. The core hears the phone towards the access point.
  const phone = "00:00:5e:00:53:90", printer = "00:00:5e:00:53:91";
  const heard = (hub, port, mac) => atlasRow("mac_reachability", hub, port, mac, null);
  for (const uplink of ["25", 25, "Port 25"]) {
    const graph = NO.netorbitEvidenceGraph([
      atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: [atlasRow("protocol_adjacency", "hub:gateway", "lan1", "hub:m", "0/1")] }),
      atlasState("hub:m", "Core", { topology_role: "switch", relationship_evidence: [
        atlasRow("protocol_adjacency", "hub:m", "0/24", "hub:b", "0/25"), atlasRow("protocol_adjacency", "hub:m", "0/12", "hub:w", "Port 1"),
        heard("hub:m", "0/12", phone), heard("hub:m", "0/7", printer)] }),
      atlasState("hub:b", "Access", { topology_role: "switch", relationship_evidence: [heard("hub:b", uplink, phone), heard("hub:b", uplink, printer), heard("hub:b", "2", "00:00:5e:00:53:92")] }),
      atlasState("hub:w", "Radio", { topology_role: "access_point" }),
      atlasState(printer, "Printer", { kind: "device", topology_role: "endpoint", link: "hub:m" }),
      atlasState("00:00:5e:00:53:92", "Scanner", { kind: "device", topology_role: "endpoint", link: "hub:b" }),
    ], "physical");
    const members = (hub) => (graph.nodes.find((node) => node.key === "physical:group:" + hub) || { details: [] }).details;
    assert.ok(members("hub:m").includes("Printer") && !members("hub:b").includes("Printer"), `uplink ${uplink}`);
    assert.deepEqual(members("hub:b").filter((label) => label === "Scanner"), ["Scanner"]);
  }
});

test("Physical puts Wi-Fi clients under their access point, not under the switch that hears them behind it", () => {
  const phone = "00:00:5e:00:53:a0", plug = "00:00:5e:00:53:a1", tv = "00:00:5e:00:53:a2", heard = (mac) => atlasRow("mac_reachability", "hub:m", "0/12", mac, null);
  const joined = (mac, ap, at, freshness = "current") => atlasRow("wireless_association", mac, null, ap, null, { layer: "wireless", ssid: "Fixture" }, { observed_at: at, freshness });
  const wifi = (rows, expanded) => NO.netorbitEvidenceGraph([
    atlasState("hub:gateway", "Gateway", { topology_role: "gateway", relationship_evidence: [atlasRow("protocol_adjacency", "hub:gateway", "lan1", "hub:m", "0/1")] }),
    atlasState("hub:m", "Core", { topology_role: "switch", relationship_evidence: [atlasRow("protocol_adjacency", "hub:m", "0/12", "hub:w", "Port 1"),
      heard(phone), heard(plug), atlasRow("mac_reachability", "hub:m", "0/7", tv, null), ...rows] }),
    atlasState("hub:w", "Radio", { topology_role: "access_point" }), atlasState("hub:x", "Other radio", { topology_role: "access_point" }),
    ...[[phone, "Phone"], [plug, "Plug"], [tv, "Wired TV"]].map(([key, label]) => atlasState(key, label, { kind: "device", topology_role: "endpoint", link: "hub:m" })),
  ], "physical", {}, () => null, new Set(expanded || []));
  const t = (s) => `2026-01-01T00:00:0${s}+00:00`;
  const graph = wifi([joined(phone, "hub:x", t(1)), joined(phone, "hub:w", t(2)), joined(plug, "hub:w", t(1))]);
  const at = (g, key) => g.nodes.find((node) => node.key === key), labels = (g) => g.nodes.map((node) => node.label);
  assert.ok(at(graph, "hub:w").lines.includes("2 Wi-Fi clients") && graph.collapsed.has("hub:w"));
  assert.ok(!labels(graph).some((label) => ["Phone", "Plug", "Wi-Fi clients"].includes(label)), "closed, the access point's box stands for them");
  assert.ok(!at(graph, "hub:x").group, "an access point without clients has nothing to open");
  assert.deepEqual(at(graph, "physical:group:hub:m").details, ["Wired TV"]);
  const open = wifi([joined(phone, "hub:w", t(2)), joined(plug, "hub:w", t(1))], ["hub:w"]);
  assert.deepEqual(at(open, "hub:w").lines.slice(-3), ["2 Wi-Fi clients", "– Phone", "– Plug"]);
  assert.ok(!open.collapsed.has("hub:w") && !labels(open).includes("Phone"), "open, the box lists them");
  // A last known association is not where the client is now.
  assert.ok(!at(wifi([joined(phone, "hub:w", t(1), "stale")]), "hub:w").group);
});

test("Logical shows each network, what is on it, and which networks the firewall's rules let it reach", () => {
  const fw = "hub:gateway", put = (kind, iface, context, source = "fortigate_interface_config") => atlasRow(kind, fw, iface, null, null, { layer: "logical", vdom: "root", ...context }, { source, classification: "confirmed" });
  const net = (name, subnet, extra) => put("interface_configuration", name, { subnet, admin_status: "up", interface_type: "vlan", ...extra });
  const rule = (id, order, from, to, action, limits, services = []) => put("policy_relationship", null, { policy_id: id, policy_order: order, name: `Rule <${id}>`, source_interfaces: from, destination_interfaces: to,
    policy_action: action, policy_status: "enable", policy_limits: limits, policy_services: services }, "fortigate_policies");
  const states = (rules) => [
    atlasState(fw, "Firewall", { topology_role: "gateway", ip: "192.0.2.1", relationship_evidence: [
      net("lan", "192.0.2.0/24", { description: "Office" }), net("iot", "198.51.100.0/25", { vlan_id: 20, description: "Things" }), net("guest", "198.51.100.128/25"),
      net("wan1", "203.0.113.0/30", { role: "wan" }), net("unused", "0.0.0.0/0"), net("off", "203.0.113.64/28", { admin_status: "down" }),
      net("private", null, { admin_status: "down", vlan_id: 80 }), net("nac", null, { admin_status: "down", vlan_id: 4089 }), net("quarantine", "203.0.113.16/28", { vlan_id: 4093 }),
      net("branch", null, { interface_type: "tunnel" }),
      put("route", "wan1", { subnet: "0.0.0.0/0", default_route: true, configured: false }, "fortigate_ipv4_routes"),
      put("route", "branch", { subnet: "203.0.113.128/25", configured: false }, "fortigate_ipv4_routes"),
      put("vpn_tunnel", "branch", { operational_state: "up", bound_interface: "wan1" }, "fortigate_ipsec_config"), ...rules] }),
    atlasState("00:00:5e:00:53:c1", "Desk PC", { kind: "device", ip: "192.0.2.10" }), atlasState("00:00:5e:00:53:c2", "Camera", { kind: "device", ip: "198.51.100.5" }),
    atlasState("00:00:5e:00:53:c3", "Visitor", { kind: "device", ip: "198.51.100.200" }), atlasState("00:00:5e:00:53:c4", "Branch PC", { kind: "device", ip: "203.0.113.200" }),
    atlasState("00:00:5e:00:53:c5", "Elsewhere", { kind: "device", ip: "203.0.113.40" }),
  ];
  const read = (rules) => NO.noNetworks(NO.netorbitAtlasIndex(states(rules)))[0];
  const all = read([
    rule(9, 0, ["lan"], ["iot"], "accept", ["service"], ["HTTPS"]), rule(1, 1, ["lan"], ["any"], "accept", []),
    rule(2, 2, ["iot"], ["lan"], "deny", []), rule(3, 3, ["any"], ["lan"], "accept", []),
    rule(4, 4, ["guest"], ["wan1"], "deny", ["destination"]), rule(5, 5, ["guest"], ["wan1"], "accept", []),
    rule(6, 6, ["iot"], ["wan1"], "accept", ["destination", "service"]), rule(7, 7, ["iot"], ["branch"], "accept", null),
  ]);
  assert.deepEqual(all.networks.map((n) => [n.name, n.kind, n.subnets.map((s) => s.text), n.devices.map((d) => d.label)]), [
    ["guest", "network", ["198.51.100.128/25"], ["Visitor"]], ["Office", "network", ["192.0.2.0/24"], ["Desk PC", "Firewall"]], ["quarantine", "network", ["203.0.113.16/28"], []], ["Things", "network", ["198.51.100.0/25"], ["Camera"]],
    ["branch", "tunnel", ["203.0.113.128/25"], ["Branch PC"]], ["Internet", "internet", [], []]]);
  const by = Object.fromEntries(all.networks.map((n) => [n.name, n])), can = (a, b) => all.access(by[a], by[b]).state;
  assert.equal(can("Office", "Things"), "open", "a limited rule above an open one adds nothing");
  assert.equal(can("Things", "Office"), "blocked", "the deny comes first, whatever the rule below allows");
  assert.equal(can("guest", "Office"), "open");
  assert.equal(can("guest", "Internet"), "exceptions");
  assert.equal(can("Things", "Internet"), "limited");
  assert.equal(can("Things", "branch"), "allowed", "limits that weren't read are not called open");
  assert.equal(can("Internet", "Things"), "blocked", "no rule means no access");
  assert.equal(by.branch.tunnel, "up");
  assert.deepEqual(all.disabled, ["off · 203.0.113.64/28", "private · VLAN 80 · no address"]);
  const html = NO.noNetworkPanels(NO.netorbitAtlasIndex(states([rule(1, 0, ["lan"], ["iot"], "accept", [])])), {});
  assert.ok(html.includes("Rule &lt;1&gt;") && !html.includes("Rule <1>") && html.includes("Traffic was not tested"));
  assert.ok(html.includes("Switched off on the firewall: off"));
  assert.ok(html.includes("no devices on the map: quarantine · 203.0.113.16/28.") && !html.includes("<b>quarantine</b>"), "an empty FortiSwitch network takes no row or column");
  assert.ok(NO.noNetworkPanels(NO.netorbitAtlasIndex(states([])), { query: "quarantine" }).includes("<b>quarantine</b>"));
  assert.match(NO.noNetworkPanels(NO.netorbitAtlasIndex(states([])), { vlan: "20" }), /Things[^]*rules weren/);
  assert.ok(!NO.noNetworkPanels(NO.netorbitAtlasIndex(states([])), { vlan: "20" }).includes("Office"));
});
