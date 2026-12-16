/* NetOrbit card for Home Assistant
 * Draws a live radial map from the NetOrbit integration's sensors.
 * https://github.com/the-scott-davis/netorbit  (MIT)
 */
const NETORBIT_VERSION = "2026.12.0rc6";

const NO_STATUS = {
  online: { color: "#34d399", label: "Online" },
  recent: { color: "#fbbf24", label: "Seen recently" },
  stale: { color: "#f87171", label: "Not seen" },
  // With offline colors on (the default), a device that stops answering is orange ("offline") and turns red
  // ("gone") once it hasn't been seen for offline_minutes (60 by default): a warning that escalates. See
  // netorbitLiveStatus.
  offline: { color: "#fb923c", label: "Offline" },
  gone: { color: "#ef4444", label: "Offline 1 h+" },
  new: { color: "#c084fc", label: "New" },
  unknown: { color: "#64748b", label: "Unknown" },
};

// Icon name -> SVG path data, shared by every card on the page (see _resolveIcons).
const NO_ICON_PATHS = new Map();
const NO_ICON_PENDING = new Set();
// Cards waiting on icons. Any card can start a lookup, so a finished lookup fills every card, not only the one
// that asked (a second card, or the card editor's preview, would otherwise keep blank icons).
const NO_ICON_CARDS = new Set();

// Where the drag ghost waits between drags: far outside any map, radial or balloon (which runs into negative
// coordinates, so the old -500 showed as a stray circle).
const NO_PARK = -100000;

// mdi:pin, drawn on pinned devices in edit mode.
const NO_PIN_PATH = "M16,12V4H17V2H7V4H8V12L6,14V16H11.2V22H12.8V16H18V14L16,12Z";
// mdi:orbit, the NetOrbit mark on shared images and videos.
const NO_ORBIT_PATH = "M8.11,1.75C9.3,1.25 10.62,1 12,1C18.08,1 23,5.92 23,12C23,18.08 18.08,23 12,23C5.92,23 1,18.08 1,12C1,10.62 1.25,9.3 1.72,8.08C2.24,8.61 2.83,8.96 3.45,9.18C3.16,10.07 3,11 3,12A9,9 0 0,0 12,21A9,9 0 0,0 21,12A9,9 0 0,0 12,3C11,3 10.07,3.16 9.18,3.45C8.96,2.83 8.61,2.24 8.11,1.75M4.93,2.93C6.03,2.93 6.93,3.82 6.93,4.93A2,2 0 0,1 4.93,6.93C3.82,6.93 2.93,6.03 2.93,4.93C2.93,3.82 3.82,2.93 4.93,2.93M12,7A5,5 0 0,1 17,12A5,5 0 0,1 12,17A5,5 0 0,1 7,12A5,5 0 0,1 12,7Z";

// Possible hubs get a color of their own, so they never look like "seen recently".
const NO_SUGGEST = { color: "#f472b6", light: "#f9a8d4", soft: "rgba(244,114,182,.5)" };

const NO_HUB_TYPE = {
  router: "Router",
  switch: "Switch",
  access_point: "Access point",
  mesh_node: "Mesh node",
  other: "Hub",
};

const NO_NAME_MAX = 64;

/** The status a hub or device is drawn with. NetOrbit's sensors say online, recent (seen within the stale window)
 * or stale; with offline colors on, anything not answering is "offline" (orange) until it has been gone `minutes`,
 * then "gone" (red). Other states (new, unknown, group) pass through. Pure; exported for tests. */
function netorbitLiveStatus(status, lastSeen, firstSeen, now, minutes) {
  if (status !== "recent" && status !== "stale") return status;
  const t = new Date(lastSeen || firstSeen || 0).getTime();
  if (!t || isNaN(t)) return "gone";
  return now - t < Math.max(1, Number(minutes) || 60) * 60000 ? "offline" : "gone";
}

/** "1 h", "90 min", "2 h": how a number of minutes reads in the legend and chips. */
function noMinutes(m) {
  m = Math.max(1, Math.round(Number(m) || 60));
  return m % 60 === 0 ? `${m / 60} h` : `${m} min`;
}

/** Link speed buckets for the lines, in Mb/s. Distinct from the status colors on purpose. */
const NO_SPEEDS = [
  { min: 10000, color: "#e2e8f0", label: "10 Gb/s+" },
  { min: 2500, color: "#818cf8", label: "2.5–5 Gb/s" },
  { min: 1000, color: "#38bdf8", label: "1 Gb/s" },
  { min: 100, color: "#2dd4bf", label: "100 Mb/s" },
  { min: 0, color: "#94a3b8", label: "10 Mb/s" },
];

/** The speed bucket for a link speed in Mb/s, or null when unknown. Pure; exported for tests. */
function noSpeed(mbps) {
  const v = Number(mbps);
  if (!v || !isFinite(v) || v <= 0) return null;
  for (const b of NO_SPEEDS) if (v >= b.min) return b;
  return null;
}

/** A speed in Mb/s as people say it: "100 Mb/s", "1 Gb/s", "2.5 Gb/s". */
function noSpeedText(mbps) {
  const v = Number(mbps);
  if (!v || v <= 0) return "";
  return v >= 1000 ? `${+(v / 1000).toFixed(1)} Gb/s` : `${v} Mb/s`;
}

function noEsc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function noRel(iso) {
  if (!iso) return "never";
  const t = new Date(iso).getTime();
  if (isNaN(t)) return "never";
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 90) return "just now";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  if (s < 86400) return Math.round(s / 3600) + " h ago";
  return Math.round(s / 86400) + " d ago";
}

/** True for a locally administered ("private" or random) MAC address: phones and laptops use these, and may change them. */
function noPrivateMac(mac) {
  const hex = String(mac || "").replace(/[^0-9a-f]/gi, "");
  return hex.length === 12 && "26ae".indexOf(hex.charAt(1).toLowerCase()) >= 0;
}

function noTrunc(s, n) {
  s = String(s || "");
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

/** The map's max height: pixels, or a CSS length like "calc(100vh - 180px)". Anything else is 900px.
 * It lands in a <style> block, so only characters a length needs get through (no ; : { } < > or quotes). */
function noHeight(v) {
  if (typeof v === "boolean") return "900px";
  const n = Number(v);
  if (v !== "" && v != null && Number.isFinite(n)) return n > 0 ? `${n}px` : "900px";
  const s = String(v == null ? "" : v).trim();
  if (!/^[a-z0-9\s.,%()+*/-]+$/i.test(s)) return "900px";
  if (s.indexOf("/*") !== -1 || s.indexOf("*/") !== -1) return "900px";
  if (typeof CSS !== "undefined" && CSS.supports && !CSS.supports("max-height", s)) return "900px";
  return s;
}

/** What a "Managed by" text points at: a web link, a node on the map, or just words. Exported for tests. */
function noLink(text, nodes) {
  const t = String(text || "").trim();
  if (!t) return { kind: "none" };
  if (/^https?:\/\/\S+$/i.test(t)) return { kind: "url", href: t };
  const low = t.toLowerCase();
  const hit = Object.values(nodes || {}).find((n) => n && (n.kind === "hub" || n.kind === "device") &&
    [n.label, n.key, n.key && n.key.replace(/^hub:/, ""), n.ip, n.mac, n.hostname, n.fqdn].some((v) => v && String(v).toLowerCase() === low));
  return hit ? { kind: "node", key: hit.key } : { kind: "text" };
}

/** "Label: value" per line -> {label: value}; a line without a colon is an error. Exported for tests. */
function noParseFields(text) {
  const out = {};
  for (const raw of String(text || "").split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const i = line.indexOf(":");
    if (i < 1) throw new Error(`Write each field as "Label: value" (not "${noTrunc(line, 30)}")`);
    out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}

/** Pure layout: returns positions for hubs and leaves. Exported for tests. */
function netorbitLayout(model, opts) {
  const o = Object.assign({ cx: 500, cy: 500, rDev: 370, rHub1: 135, hubStep: 125, rHubMax: 290, rGroup: 245 }, opts || {});
  const { hubs, root, devices } = model;
  const kidsHub = {};
  const kidsDev = {};
  Object.keys(hubs).forEach((k) => { kidsHub[k] = []; kidsDev[k] = []; });
  Object.values(hubs).forEach((h) => {
    if (h.key === root) return;
    const p = hubs[h.parent] ? h.parent : root;
    kidsHub[p].push(h.key);
  });
  devices.forEach((d) => {
    const p = hubs[d.link] ? d.link : root;
    kidsDev[p].push(d);
  });
  // By label, or by "sort" where a node has one (a shared map keeps the card's order with generic names).
  const lab = (n) => String(n.sort != null ? n.sort : n.label);
  const byLabel = (a, b) => lab(a).localeCompare(lab(b));
  Object.values(kidsDev).forEach((a) => a.sort(byLabel));
  Object.values(kidsHub).forEach((a) => a.sort((x, y) => {
    // keep the "new devices" bubble last
    if (x === "__new") return 1;
    if (y === "__new") return -1;
    return lab(hubs[x]).localeCompare(lab(hubs[y]));
  }));

  // DFS producing slots
  const slots = []; // {type:'dev', d, hub} or {type:'gap', hub}
  const range = {};
  const depth = {};
  const guard = new Set();
  const walk = (h, dep) => {
    if (guard.has(h)) return;
    guard.add(h);
    depth[h] = dep;
    const start = slots.length;
    kidsDev[h].forEach((d) => slots.push({ type: "dev", d, hub: h }));
    kidsHub[h].forEach((c) => walk(c, dep + 1));
    if (slots.length === start && h !== root) slots.push({ type: "gap", hub: h });
    range[h] = [start, slots.length - 1];
  };
  walk(root, 0);
  // orphans (cycles) hang off root
  Object.keys(hubs).forEach((h) => { if (!guard.has(h)) { kidsHub[root].push(h); walk(h, 1); } });

  const N = Math.max(slots.length, 1);
  const step = (Math.PI * 2) / N;
  const start = -Math.PI / 2 - (N > 1 ? step * (range[root] ? 0 : 0) : 0);
  const angle = (i) => start + step * i + step / 2;
  const pos = {};
  pos[root] = { x: o.cx, y: o.cy, a: -Math.PI / 2, depth: 0 };
  // A busy ring is split into tiers a step apart, every tier-th slot on the same tier, so neighbours on one tier
  // are at least a disc apart. Two tiers from 65 devices (as before), up to four for very large maps.
  const tiers = N > 64 ? Math.min(4, Math.max(2, Math.ceil((N * 34) / (2 * Math.PI * o.rDev)))) : 1;
  const rIn = o.rDev - (tiers - 1) * 36;
  o.rHubMax = Math.min(o.rHubMax, rIn - 52);
  slots.forEach((s, i) => {
    if (s.type !== "dev") return;
    const a = angle(i);
    const r = o.rDev - (i % tiers) * 36;
    pos[s.d.key] = { x: o.cx + r * Math.cos(a), y: o.cy + r * Math.sin(a), a, r, hub: s.hub };
  });
  const maxDepth = Math.max(1, ...Object.keys(depth).map((k) => depth[k]));
  const hubStep = Math.min(o.hubStep, (o.rHubMax - o.rHub1) / Math.max(1, maxDepth - 1));
  Object.keys(hubs).forEach((h) => {
    if (h === root || !range[h]) return;
    const [a0, a1] = range[h];
    const a = (angle(a0) + angle(a1)) / 2;
    const r = hubs[h].kind === "group" ? o.rGroup : Math.min(o.rHubMax, o.rHub1 + (depth[h] - 1) * hubStep);
    pos[h] = { x: o.cx + r * Math.cos(a), y: o.cy + r * Math.sin(a), a, r, depth: depth[h] };
  });
  netorbitSpreadHubs(pos, Object.keys(hubs).filter((h) => h !== root && pos[h]), o);
  return { pos, slots, N, arc: (Math.PI * 2 * o.rDev) / N, kidsHub, depth };
}

/** Push apart hubs that ended up on top of each other, keeping them between the router and the device ring. */
function netorbitSpreadHubs(pos, keys, o) {
  const minD = 88;
  const rMin = 105, rMax = Math.min(o.rDev - 60, o.rHubMax + 20);
  for (let iter = 0; iter < 120; iter++) {
    let moved = false;
    for (let i = 0; i < keys.length; i++) {
      for (let j = i + 1; j < keys.length; j++) {
        const p = pos[keys[i]], q = pos[keys[j]];
        const d = Math.hypot(p.x - q.x, p.y - q.y);
        if (d >= minD) continue;
        moved = true;
        if (Math.abs(p.r - q.r) < 30) {
          // Same ring: open up the angle between them.
          let da = q.a - p.a;
          while (da > Math.PI) da -= 2 * Math.PI;
          while (da < -Math.PI) da += 2 * Math.PI;
          const need = (minD - d) / Math.max(p.r, 60) / 2 + 0.01;
          const s = da >= 0 ? 1 : -1;
          p.a -= s * need; q.a += s * need;
          // On a crowded ring, also step one of them outward.
          if (iter > 40) q.r = Math.min(rMax, q.r + 6);
        } else {
          const s = p.r < q.r ? -1 : 1;
          p.r = Math.max(rMin, Math.min(rMax, p.r + s * 4));
          q.r = Math.max(rMin, Math.min(rMax, q.r - s * 4));
        }
        for (const z of [p, q]) { z.x = o.cx + z.r * Math.cos(z.a); z.y = o.cy + z.r * Math.sin(z.a); }
      }
    }
    if (!moved) break;
  }
}

/** Discs [x, y, r] on a coarse grid, to ask quickly whether another disc touches any of them (with `gap` to spare). */
function noGrid(discs) {
  const cell = 48;
  const cells = new Map();
  const span = (v, r) => [Math.floor((v - r) / cell), Math.floor((v + r) / cell)];
  discs.forEach((b) => {
    const [i0, i1] = span(b[0], b[2]), [j0, j1] = span(b[1], b[2]);
    for (let i = i0; i <= i1; i++) for (let j = j0; j <= j1; j++) {
      const k = i + "," + j;
      if (!cells.has(k)) cells.set(k, []);
      cells.get(k).push(b);
    }
  });
  return {
    hits(b, gap) {
      const [i0, i1] = span(b[0], b[2] + gap), [j0, j1] = span(b[1], b[2] + gap);
      for (let i = i0; i <= i1; i++) for (let j = j0; j <= j1; j++) {
        const list = cells.get(i + "," + j);
        if (list && list.some((q) => Math.hypot(q[0] - b[0], q[1] - b[1]) < q[2] + b[2] + gap)) return true;
      }
      return false;
    },
  };
}

/** Balloon layout: every hub sits in the middle of its own ring of devices, and child hubs branch away from their
 * parent, each in a wedge wide enough for everything below it. A chain of switches becomes a line of hubs instead of
 * piling up beside the router, and a busy access point gets a circle of its own. Returns what netorbitLayout does,
 * plus the centre each device's ring is drawn around (ox, oy) and the part of the map to show (view). The map is
 * turned to suit the card's shape (opts.aspect, width over height). Pure; exported for tests. */
function netorbitBalloonLayout(model, opts) {
  const o = Object.assign({ gap: 38, ring: 72, maxRing: 240, maxTiers: 4, tierStep: 40, clear: 78, link: 110, pad: 16, back: 1.25, chars: 22, charW: 7, aspect: 1.5, margin: 34 }, opts || {});
  const { hubs, root, devices } = model;
  const kidsHub = {};
  const kidsDev = {};
  Object.keys(hubs).forEach((k) => { kidsHub[k] = []; kidsDev[k] = []; });
  Object.values(hubs).forEach((h) => { if (h.key !== root) kidsHub[hubs[h.parent] ? h.parent : root].push(h.key); });
  devices.forEach((d) => kidsDev[hubs[d.link] ? d.link : root].push(d));
  const lab = (n) => String(n.sort != null ? n.sort : n.label);
  Object.values(kidsDev).forEach((a) => a.sort((x, y) => lab(x).localeCompare(lab(y))));
  Object.values(kidsHub).forEach((a) => a.sort((x, y) => (x === "__new") - (y === "__new") || lab(hubs[x]).localeCompare(lab(hubs[y]))));

  // The tree actually drawn: each hub once, and hubs caught in a loop (or under a missing parent) off the root.
  const children = {};
  const depth = {};
  const visit = (h, dep) => {
    depth[h] = dep;
    children[h] = [];
    kidsHub[h].forEach((c) => { if (!(c in depth)) { children[h].push(c); visit(c, dep + 1); } });
  };
  visit(root, 0);
  Object.keys(hubs).forEach((h) => { if (!(h in depth)) { children[root].push(h); visit(h, 1); } });

  const labLen = (d) => Math.min(String(d.label == null ? "" : d.label).length, o.chars) * o.charW;
  // Bottom up, each hub in a frame of its own: the hub at 0,0 and its parent off to the left (-x), so everything
  // below it fans out to the right. A branch is summed up as the discs it covers in that frame (hubs, devices and
  // the ends of their labels). Its parent puts it far enough out that none of it reaches back past the parent, in a
  // wedge as wide as the branch looks from there. Branches never overlap, and a chain of switches grows by about a
  // hub per step.
  const plan = {};
  const size = (h) => {
    const devs = kidsDev[h];
    const kids = children[h];
    const B = {};
    kids.forEach((c) => (B[c] = size(c)));
    const A = h === root ? Math.PI * 2 : Math.PI * 2 - o.back;
    // The closest a child can sit: all of it ahead of this hub, clear of this hub's own disc.
    const near = {};
    kids.forEach((c) => (near[c] = Math.max(...B[c].map((b) => b[2] - b[0])) + o.clear));
    // How wide a child looks from here at a distance, either side of the line to it.
    const wedge = (c, d) => {
      let up = 0, lo = 0;
      B[c].forEach(([x, y, r]) => {
        up = Math.max(up, Math.atan2(y + r + o.pad, d + x));
        lo = Math.max(lo, Math.atan2(r + o.pad - y, d + x));
      });
      return { up, lo, need: up + lo };
    };
    // Child hubs take the angle they need as close in as they fit; the devices share what's left, on a ring as wide
    // as that takes. Only when the devices would need a very wide ring do the child hubs move further out (each
    // further out needs a narrower wedge). Widening the ring is cheap, while pushing a whole branch out is not.
    // The middle hub is bigger and has no gap towards a parent for its label, so its ring sits a little wider.
    const minRing = h === root ? o.ring + 26 : o.ring;
    let ring = minRing;
    let far = 1;
    // More devices than one ring of the widest size holds, even with the whole circle: they go on several close
    // rings (tiers) instead of one huge one, each device a step further out than its neighbour.
    let tiers = 1;
    const tooMany = devs.length * o.gap > A * o.maxRing;
    const inTiers = (room) => {
      const r0 = Math.max(A * 0.25, room);
      tiers = Math.min(o.maxTiers, Math.max(1, Math.ceil((devs.length * o.gap) / (r0 * o.maxRing))));
      ring = Math.max(minRing, (devs.length * o.gap) / (tiers * r0));
    };
    const kidNeed = (c) => wedge(c, near[c] * far).need;
    let kidsNeed = 0;
    for (let i = 0; i < 400; i++) {
      kidsNeed = kids.reduce((n, c) => n + kidNeed(c), 0);
      const room = A - kidsNeed;
      if (!devs.length) { if (room >= 0) break; }
      else {
        const want = room > 0 ? (devs.length * o.gap) / room : Infinity;
        if (want <= o.maxRing) { ring = Math.max(minRing, want); break; }
        // Too many for one ring however far the child hubs go: once they leave half the circle (or straight away
        // with none), the devices go on tiers of rings.
        if (tooMany && (room >= A * 0.5 || !kids.length)) { inTiers(room); break; }
        if (!kids.length && want < Infinity) { ring = Math.max(minRing, want); break; }
        // Pushing a branch further out stops helping long before 400 steps (which put it millions of units away and
        // ran the page out of memory). Past four times out, the devices go on tiers.
        if (far > 4) { inTiers(room); break; }
      }
      far *= 1.04;
    }
    const devNeed = devs.length ? (devs.length * o.gap) / (ring * tiers) : 0;
    // Spare angle is shared out in proportion, so nothing bunches up at one end.
    const total = devNeed + kidsNeed;
    const stretch = total > 0 ? A / total : 1;
    const items = [];
    const half = Math.ceil(devs.length / 2);
    // Devices either side, child hubs in the middle: straight on, away from the parent.
    const per = (o.gap / (ring * tiers)) * stretch;
    let nth = 0;
    const devItem = (d) => ({ d, need: per, rr: ring + (nth++ % tiers) * o.tierStep });
    devs.slice(0, half).forEach((d) => items.push(devItem(d)));
    kids.forEach((c) => { const dist = near[c] * far; const w = wedge(c, dist); items.push({ c, dist, need: w.need * stretch, up: w.up, lo: w.lo }); });
    devs.slice(half).forEach((d) => items.push(devItem(d)));
    // Angles in this hub's frame: round from just past the parent's direction (pi) to just before it again. A child
    // whose branch is lopsided is turned so the branch sits in the middle of its wedge.
    let at = h === root ? -Math.PI / 2 : Math.PI + o.back / 2;
    items.forEach((it) => { it.a = at + it.need / 2 - (it.c ? (it.up - it.lo) / 2 : 0); at += it.need; });
    // What a device covers here: its disc, and its label as a row of small discs out to the end of the text.
    const devBits = (it) => {
      const cx = Math.cos(it.a), cy = Math.sin(it.a);
      const out = [[it.rr * cx, it.rr * cy, 20]];
      const end = it.rr + 24 + labLen(it.d);
      for (let t = it.rr + 30; t < end + 7; t += 14) out.push([Math.min(t, end) * cx, Math.min(t, end) * cy, 8]);
      return out;
    };
    // A child branch turned and moved to where it goes in this hub's frame.
    const kidBits = (it) => {
      const cx = Math.cos(it.a), cy = Math.sin(it.a);
      return B[it.c].map(([x, y, r]) => [it.dist * cx + x * cx - y * cy, it.dist * cy + x * cy + y * cx, r]);
    };
    // Tighten: wedges assume each neighbour fills its own right in to this hub, which it rarely does. Pull each child
    // branch in along its line, furthest first, for as long as it stays clear of everything else here.
    // The line from this hub out to a child, so a branch pulled in doesn't end up across another's link.
    const linkBits = (it) => {
      const out = [];
      // From just outside this hub's own disc (56) to just short of the child's.
      for (let t = 72; t < it.dist - 30; t += 16) out.push([t * Math.cos(it.a), t * Math.sin(it.a), 3]);
      return out;
    };
    // A branch may also turn a little round this hub into a gap, then come in further, so branches settle into the
    // space near the middle instead of all waiting at the same distance. They can't pass each other: every link is
    // in the way, including the one coming in from this hub's parent.
    const kidItems = items.filter((it) => it.c);
    const inLink = [];
    if (h !== root) for (let t = 72; t < 260; t += 16) inLink.push([-t, 0, 3]);
    const clearOf = (it) => {
      const others = [[0, 0, 56]].concat(inLink);
      items.forEach((jt) => { if (jt !== it) others.push(...(jt.d ? devBits(jt) : kidBits(jt).concat(linkBits(jt)))); });
      return noGrid(others);
    };
    const fits = (it, grid) => !kidBits(it).concat(linkBits(it)).some((b) => grid.hits(b, o.pad / 2));
    // Big steps first, so a branch far out comes in quickly, then smaller ones to settle it.
    for (let round = 0, moved = true; moved && round < 40; round++) {
      moved = false;
      kidItems.slice().sort((p, q) => q.dist - p.dist).forEach((it) => {
        if (it.dist - 12 < o.link) return;
        const grid = clearOf(it);
        const was = { a: it.a, dist: it.dist };
        for (const step of [96, 48, 24, 12]) {
          if (was.dist - step < o.link) continue;
          for (const turn of [0, 0.03, -0.03, 0.07, -0.07]) {
            it.a = was.a + turn;
            it.dist = was.dist - step;
            if (fits(it, grid)) { moved = true; return; }
          }
        }
        it.a = was.a;
        it.dist = was.dist;
      });
    }
    // What this branch covers, in this hub's frame: the hub and its label, each device and its label, and every
    // child branch where it goes.
    const bits = [[0, 0, 56]];
    items.forEach((it) => bits.push(...(it.d ? devBits(it) : kidBits(it))));
    plan[h] = { ring, items };
    return bits;
  };
  size(root);

  // Top down: place each hub, its ring of devices and its children. `turn` turns the hub's own frame onto the map.
  const pos = {};
  const place = (h, x, y, turn) => {
    const P = plan[h];
    pos[h] = { x, y, a: turn, r: 0, depth: depth[h] };
    P.items.forEach((it) => {
      const a = turn + it.a;
      if (it.d) pos[it.d.key] = { x: x + it.rr * Math.cos(a), y: y + it.rr * Math.sin(a), a, r: it.rr, ox: x, oy: y, hub: h };
      else place(it.c, x + it.dist * Math.cos(a), y + it.dist * Math.sin(a), a);
    });
  };
  place(root, 0, 0, 0);

  // Everything a node and its label cover, for fitting the map to the card.
  const extent = (rot) => {
    const c = Math.cos(rot), s = Math.sin(rot);
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    const take = (x, y, l, r, t, b) => { x0 = Math.min(x0, x - l); x1 = Math.max(x1, x + r); y0 = Math.min(y0, y - t); y1 = Math.max(y1, y + b); };
    Object.keys(hubs).forEach((k) => {
      const p = pos[k];
      if (p) take(p.x * c - p.y * s, p.x * s + p.y * c, 70, 70, 60, 64);
    });
    devices.forEach((d) => {
      const p = pos[d.key];
      if (!p) return;
      const x = p.x * c - p.y * s, y = p.x * s + p.y * c;
      const a = p.a + rot, far = p.r + 24 + labLen(d);
      const ox = p.ox * c - p.oy * s, oy = p.ox * s + p.oy * c;
      take(x, y, 22, 22, 22, 22);
      take(ox + far * Math.cos(a), oy + far * Math.sin(a), 6, 6, 8, 8);
    });
    return { x0, y0, x1, y1 };
  };
  // Turn the map so it fills the card best: the largest scale that fits a box of the card's shape.
  let best = null;
  for (let i = 0; i < 24; i++) {
    const rot = (i * Math.PI) / 12;
    const e = extent(rot);
    const fit = Math.min(o.aspect / (e.x1 - e.x0), 1 / (e.y1 - e.y0));
    if (!best || fit > best.fit + 1e-9) best = { rot, e, fit };
  }
  const c = Math.cos(best.rot), s = Math.sin(best.rot);
  Object.values(pos).forEach((p) => {
    const x = p.x, y = p.y;
    p.x = +(x * c - y * s).toFixed(2); p.y = +(x * s + y * c).toFixed(2);
    p.a += best.rot;
    if (p.ox != null) { const ox = p.ox; p.ox = +(ox * c - p.oy * s).toFixed(2); p.oy = +(ox * s + p.oy * c).toFixed(2); }
  });
  const e = best.e;
  // At least the radial map's size, so a small network isn't blown up past the size things are drawn at.
  let w = e.x1 - e.x0 + 2 * o.margin, h = e.y1 - e.y0 + 2 * o.margin;
  const minH = 620, minW = minH * o.aspect;
  const view = { x: e.x0 - o.margin - Math.max(0, minW - w) / 2, y: e.y0 - o.margin - Math.max(0, minH - h) / 2, w: Math.max(w, minW), h: Math.max(h, minH) };
  // Keep the shape of the card where the map is longer one way, so it never comes out as a thin strip.
  if (view.w / view.h < o.aspect) { const nw = view.h * o.aspect; view.x -= (nw - view.w) / 2; view.w = nw; }
  return { pos, slots: [], N: devices.length, arc: o.gap, kidsHub, depth, view, balloon: true, maxChars: o.chars };
}

/** Tree layout: the router at the top and each level of hubs below the one it connects through, like an org
 * chart. A hub's devices sit in a small grid right under it, and its child hubs on the next level down. Every
 * hub's branch gets a band of its own across the map, wide enough for its devices, its label and everything below
 * it, so nothing can overlap. Returns what netorbitBalloonLayout does, plus the lines' routing (trunk and bus
 * points) for the elbow links. Pure; exported for tests. */
function netorbitTreeLayout(model, opts) {
  const o = Object.assign({ cellW: 104, cellH: 70, maxCols: 3, hubGap: 36, levelGap: 70, trunkGap: 28, chars: 14, labW: 8.6, aspect: 1.5, margin: 36 }, opts || {});
  const { hubs, root, devices } = model;
  const kidsHub = {};
  const kidsDev = {};
  Object.keys(hubs).forEach((k) => { kidsHub[k] = []; kidsDev[k] = []; });
  Object.values(hubs).forEach((h) => { if (h.key !== root) kidsHub[hubs[h.parent] ? h.parent : root].push(h.key); });
  devices.forEach((d) => kidsDev[hubs[d.link] ? d.link : root].push(d));
  const lab = (n) => String(n.sort != null ? n.sort : n.label);
  Object.values(kidsDev).forEach((a) => a.sort((x, y) => lab(x).localeCompare(lab(y))));
  Object.values(kidsHub).forEach((a) => a.sort((x, y) => (x === "__new") - (y === "__new") || lab(hubs[x]).localeCompare(lab(hubs[y]))));
  const children = {};
  const depth = {};
  const visit = (h, dep) => {
    depth[h] = dep;
    children[h] = [];
    kidsHub[h].forEach((c) => { if (!(c in depth)) { children[h].push(c); visit(c, dep + 1); } });
  };
  visit(root, 0);
  Object.keys(hubs).forEach((h) => { if (!(h in depth)) { children[root].push(h); visit(h, 1); } });

  const R = 32; // every hub's centre sits as far below its level's top as the router's, so a level lines up
  const radius = (h) => (h === root ? 32 : hubs[h].kind === "group" ? 19 : 25);
  const labelW = (h) => Math.min(String(hubs[h].label == null ? "" : hubs[h].label).length, 26) * o.labW + 10;
  // The tree goes by levels: every hub at one depth sits at the same height across the whole map. A hub whose hubs
  // below are all end-of-line hubs (access points, say) may put them on several rows, each no wider than about a
  // card's worth, with a lane in the middle for the line down; a hub with a branch of its own never wraps, so it stays
  // on its level.
  const wrapW = Math.max(1000, 900 * o.aspect);
  const lane = o.trunkGap;
  const M = {};
  const span = (c) => M[c].left + M[c].right;
  const rowW = (a) => a.reduce((n, c) => n + span(c), 0) + Math.max(0, a.length - 1) * o.hubGap;
  // The device grid under a hub: a few columns for a hub on its own; under a hub with hubs below it, as wide as the
  // rows below (up to wrapW), so a busy switch doesn't become a tall tower. With hubs below, the grid splits either
  // side of a clear gap for the line down to them.
  const grid = (h, wide) => {
    const n = kidsDev[h].length;
    if (!n) return { cols: 0, rows: 0, h: 0, L: 0, gap: 0, left: 0, right: 0 };
    const kids = children[h].length > 0;
    const base = Math.min(n, o.maxCols, Math.max(1, Math.ceil(Math.sqrt(n * 0.6))));
    const cols = kids ? Math.min(n, Math.max(base, Math.floor((Math.min(wrapW, wide) - lane) / o.cellW))) : base;
    const rows = Math.ceil(n / cols);
    if (!kids) return { cols, rows, h: rows * o.cellH, L: 0, gap: 0, left: (cols * o.cellW) / 2, right: (cols * o.cellW) / 2 };
    const L = Math.floor(cols / 2);
    return { cols, rows, h: rows * o.cellH, L, gap: lane, left: lane / 2 + L * o.cellW, right: lane / 2 + (cols - L) * o.cellW };
  };
  const measure = (h) => {
    children[h].forEach(measure);
    const rows = [];
    let cur = [];
    const canWrap = children[h].every((c) => !children[c].length);
    children[h].forEach((c) => {
      if (canWrap && cur.length && rowW(cur) + o.hubGap + span(c) > wrapW) { rows.push(cur); cur = []; }
      cur.push(c);
    });
    if (cur.length) rows.push(cur);
    const multi = rows.length > 1;
    const R2 = rows.map((r) => {
      // A row is as tall as its tallest hub with its devices; what hangs below them goes on the next level.
      const hgt = Math.max.apply(null, r.map((c) => M[c].own));
      if (!multi) return { L: r, R: [], split: false, lw: rowW(r) / 2, rw: rowW(r) / 2, h: hgt };
      // Split the row about evenly by width either side of the lane.
      const total = rowW(r);
      let k = 0, acc = 0;
      while (k < r.length && acc + span(r[k]) / 2 < total / 2) { acc += span(r[k]) + o.hubGap; k++; }
      const Lr = r.slice(0, k), Rr = r.slice(k);
      return { L: Lr, R: Rr, split: true, lw: rowW(Lr) + lane / 2, rw: rowW(Rr) + lane / 2, h: hgt };
    });
    const wide = R2.reduce((n, r) => Math.max(n, r.lw + r.rw), 0);
    const g = grid(h, wide);
    const own = 2 * R + (g.rows ? 30 + g.h : 0);
    M[h] = {
      g, rows: R2, own,
      left: Math.max(g.left, radius(h) + 14, R2.reduce((n, r) => Math.max(n, r.lw), 0)),
      right: Math.max(g.right, radius(h) + 14 + labelW(h), R2.reduce((n, r) => Math.max(n, r.rw), 0)),
      height: own + R2.reduce((n, r) => n + o.levelGap + r.h, 0),
    };
  };
  measure(root);
  // Each level's height: the tallest stack of rows any hub one level up puts there.
  const band = { 0: M[root].own };
  Object.keys(M).forEach((h) => {
    const rows = M[h].rows;
    if (!rows.length) return;
    const d = depth[h] + 1;
    const stack = rows.reduce((n, r) => n + r.h, 0) + (rows.length - 1) * o.levelGap;
    band[d] = Math.max(band[d] || 0, stack);
  });
  const levelTop = { 0: 0 };
  for (let d = 1; band[d] != null; d++) levelTop[d] = levelTop[d - 1] + band[d - 1] + o.levelGap;

  const pos = {};
  const place = (h, cx, top, elbow) => {
    const m = M[h], g = m.g;
    const cy = top + R;
    pos[h] = { x: cx, y: cy, a: Math.PI / 2, r: 0, depth: depth[h], tree: true };
    if (elbow != null) pos[h].elbow = elbow;
    const gtop = cy + R + 30;
    kidsDev[h].forEach((d, i) => {
      const col = i % g.cols, row = Math.floor(i / g.cols);
      const cellLeft = !g.gap ? cx - g.left + col * o.cellW
        : col < g.L ? cx - g.gap / 2 - (g.L - col) * o.cellW : cx + g.gap / 2 + (col - g.L) * o.cellW;
      pos[d.key] = {
        x: cellLeft + o.cellW / 2, y: gtop + row * o.cellH + 16, a: Math.PI / 2, r: 0, hub: h, tree: true,
        // The device's line: down from the hub to a bus, along it to this column's gutter, down, then in.
        bus: { y: cy + R + 14, gutter: cellLeft + 4 },
      };
    });
    let y = levelTop[depth[h] + 1];
    m.rows.forEach((r) => {
      // The line from the parent turns halfway down the gap above the row.
      const turn = y - o.levelGap / 2;
      let x = r.split ? cx - lane / 2 - rowW(r.L) : cx - r.lw;
      r.L.forEach((c) => { place(c, x + M[c].left, y, turn); x += span(c) + o.hubGap; });
      x = cx + lane / 2;
      r.R.forEach((c) => { place(c, x + M[c].left, y, turn); x += span(c) + o.hubGap; });
      y += r.h + o.levelGap;
    });
  };
  place(root, 0, 0, null);

  // The part of the map to show, with room for labels and the Internet above the router.
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  Object.keys(hubs).forEach((h) => {
    const p = pos[h];
    if (!p) return;
    x0 = Math.min(x0, p.x - radius(h) - 10); x1 = Math.max(x1, p.x + radius(h) + 14 + labelW(h));
    y0 = Math.min(y0, p.y - radius(h) - 20); y1 = Math.max(y1, p.y + radius(h) + 30);
  });
  devices.forEach((d) => {
    const p = pos[d.key];
    if (!p) return;
    x0 = Math.min(x0, p.x - o.cellW / 2); x1 = Math.max(x1, p.x + o.cellW / 2);
    y1 = Math.max(y1, p.y + 36);
  });
  if (model.internet) y0 = Math.min(y0, pos[root].y - 62 - 30);
  const w = x1 - x0 + 2 * o.margin, hh = y1 - y0 + 2 * o.margin;
  const minH = 620, minW = minH * o.aspect;
  const view = { x: x0 - o.margin - Math.max(0, minW - w) / 2, y: y0 - o.margin, w: Math.max(w, minW), h: Math.max(hh, minH) };
  if (view.w / view.h < o.aspect) { const nw = view.h * o.aspect; view.x -= (nw - view.w) / 2; view.w = nw; }
  return { pos, slots: [], N: devices.length, arc: o.cellW, kidsHub, depth, view, tree: true, maxChars: o.chars };
}

/** Push apart any discs that touch: items are {k, r, w} with a key into pos, a radius and a weight (0 = never
 * moves). Hubs are heavier than devices, so devices give way. A device that moves keeps its angle and distance
 * (a, r) in step with its new place, so its label follows it. Returns the keys that moved. Pure apart from
 * updating pos; exported for tests. */
function netorbitSeparate(pos, items, gap, centre) {
  gap = gap == null ? 6 : gap;
  const list = items.filter((it) => pos[it.k]);
  const moved = new Set();
  const cell = 72;
  for (let iter = 0; iter < 400; iter++) {
    const cells = new Map();
    list.forEach((it, i) => {
      const p = pos[it.k];
      const key = Math.floor(p.x / cell) + "," + Math.floor(p.y / cell);
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push(i);
    });
    let any = false;
    list.forEach((a, i) => {
      const p = pos[a.k];
      const ci = Math.floor(p.x / cell), cj = Math.floor(p.y / cell);
      for (let di = -1; di <= 1; di++) for (let dj = -1; dj <= 1; dj++) {
        const near = cells.get((ci + di) + "," + (cj + dj));
        if (!near) continue;
        near.forEach((j) => {
          if (j <= i) return;
          const b = list[j];
          const q = pos[b.k];
          const need = a.r + b.r + gap;
          let dx = q.x - p.x, dy = q.y - p.y;
          let d = Math.hypot(dx, dy);
          if (d >= need - 0.01) return;
          if (!a.w && !b.w) return;
          if (d < 0.01) { dx = Math.cos(i * 2.39996 + j); dy = Math.sin(i * 2.39996 + j); d = 1; }
          else { dx /= d; dy /= d; }
          const push = (need - d) * 1.02 + 0.2;
          const sa = !a.w ? 0 : !b.w ? 1 : b.w / (a.w + b.w);
          const sb = 1 - sa;
          if (sa) { p.x -= dx * push * sa; p.y -= dy * push * sa; moved.add(a.k); }
          if (sb) { q.x += dx * push * sb; q.y += dy * push * sb; moved.add(b.k); }
          any = true;
        });
      }
    });
    if (!any) break;
  }
  // Keep each moved disc's angle and distance from the centre of its ring in step with where it is now.
  moved.forEach((k) => {
    const p = pos[k];
    p.x = +p.x.toFixed(2); p.y = +p.y.toFixed(2);
    if (p.tree) return;
    const ox = p.ox != null ? p.ox : centre ? centre.x : null, oy = p.oy != null ? p.oy : centre ? centre.y : null;
    if (ox == null || p.r == null) return;
    p.a = Math.atan2(p.y - oy, p.x - ox);
    p.r = Math.hypot(p.x - ox, p.y - oy);
  });
  return moved;
}

/** One hub's branch on its own: that hub as the root, with every hub and device below it, and the hub above it as a
 * grey "up" hub (kind "uphub") hanging off it, without its devices, as the way back up. `path` runs from the whole
 * map's root down to the hub, for the row of links back. Anything else (no such hub, or the root itself) is the
 * whole map. Pure; exported for tests. */
function netorbitFocus(model, key) {
  const { hubs, devices, root } = model;
  if (!key || key === root || !hubs[key]) return model;
  const keep = new Set([key]);
  for (let grew = true; grew;) {
    grew = false;
    Object.values(hubs).forEach((h) => { if (!keep.has(h.key) && keep.has(h.parent) && h.key !== root) { keep.add(h.key); grew = true; } });
  }
  const sub = {};
  keep.forEach((k) => (sub[k] = k === key ? Object.assign({}, hubs[k], { parent: null }) : hubs[k]));
  const path = [];
  for (let k = key, guard = 0; k && hubs[k] && guard < 50; k = hubs[k].parent, guard++) {
    path.unshift(k);
    if (k === root) break;
  }
  if (path[0] !== root) path.unshift(root);
  const up = path.length > 1 ? path[path.length - 2] : null;
  if (up && hubs[up] && !keep.has(up)) sub[up] = Object.assign({}, hubs[up], { parent: key, kind: "uphub" });
  return Object.assign({}, model, { hubs: sub, root: key, devices: devices.filter((d) => keep.has(d.link)), internet: null, focus: key, path, up });
}

/** True for a hub with a port view: a switch, or any hub whose ports NetOrbit could read. */
function netorbitHasPorts(n) {
  return !!n && n.kind === "hub" && ((Array.isArray(n.ports) && n.ports.length > 0) || n.hub_type === "switch");
}

/** A port's own name when it says more than its number: "Gi1/0/7" yes, "7", "Port 7" or "port7" no. */
function noPortName(port, name) {
  const s = String(name == null ? "" : name).trim();
  if (!s) return "";
  return s.replace(/[\s_-]+/g, "").toLowerCase().replace(/^(port|p)/, "") === String(port) ? "" : s;
}

/** How a port reads: its name alone when the number is only a position in a list (a FortiGate's "b" or
 * "internal3"), "7 (Gi1/0/7)" when the name carries the number, plain "7" when the name adds nothing. */
function noPortTitle(port, name) {
  const nm = noPortName(port, name);
  if (!nm) return String(port);
  return /\d+$/.test(nm) && nm.replace(/^.*?(\d+)$/, "$1") === String(port) ? `${port} (${nm})` : nm;
}

/** "7 (Gi1/0/7) · 1 Gb/s" for a node with an associated switch port. */
function noPortText(n) {
  if (!n || !n.port) return "";
  return `${noPortTitle(n.port, n.port_name)}${n.port_speed ? ` · ${noSpeedText(n.port_speed)}` : ""}`;
}

/** The port view of a switch: one entry per port with its state ("used", "learned": addresses but nothing
 * tracked, "idle": link up and empty, "down", "unknown"), what to light up on the map (targets) and which lines
 * (each line is keyed by the node at its far end). The uplink lights the hub above and the switch's own line.
 * Pure; exported for tests. */
function netorbitPortView(sw, all, hubs) {
  const list = Array.isArray(sw && sw.ports) ? sw.ports : [];
  return list.slice().sort((a, b) => a.port - b.port).map((q) => {
    const nodes = (q.nodes || []).slice();
    let targets = nodes, lines = nodes;
    if (q.uplink) {
      const up = hubs[sw.parent] ? sw.parent : null;
      targets = up ? [up] : [];
      lines = [sw.key];
    }
    const state = q.up === false ? "down" : nodes.length || q.uplink ? "used" : q.macs ? "learned" : q.up === true ? "idle" : "unknown";
    return { port: q.port, name: q.name || null, label: q.label || null, alias: q.alias || null, speed: q.speed || null, up: q.up, uplink: !!q.uplink, macs: q.macs || 0, nodes, targets, lines, state, node: nodes[0] || (q.uplink ? sw.parent : null) };
  });
}

const NO_TOPOLOGY_SOURCE = {
  snmp_fdb: "SNMP FDB", snmp_interfaces: "SNMP interfaces", snmp_lldp: "SNMP LLDP",
  fortigate_interfaces: "FortiGate interfaces", fortigate_lldp: "FortiGate LLDP",
  fortigate_arp: "FortiGate ARP", fortiswitch_status: "FortiSwitch status",
  fortiswitch_detected_device: "FortiSwitch detected devices", manual_cabling: "Manual verification",
};

const NO_ATLAS_VIEWS = {
  overview: "Overview", physical: "Physical", logical: "Logical", virtual: "Virtual",
  wireless: "Wireless", monitoring: "TAP/Monitoring", performance: "Performance", security: "Security",
};
const NO_ATLAS_GRAPHS = ["physical", "monitoring", "virtual", "performance", "security"];
const NO_ATLAS_LABELS = {
  protocol_adjacency: "Protocol adjacency", physical_cabling: "Verified cabling",
  mac_reachability: "MAC reachability", ip_reachability: "IP reachability", unknown: "Connectivity unknown",
  aggregate_membership: "Aggregate membership", interface_configuration: "Configured interface",
  zone_membership: "Zone membership", route: "Route", wan_next_hop: "Candidate WAN next hop",
  virtual_host: "Proxmox host", guest_placement: "Guest placement", virtual_host_interface: "Host interface",
  virtual_interface: "Configured guest interface", wireless_association: "Wireless association",
  tap_port: "TAP port", tap_forwarding: "Inline forwarding", monitor_copy: "Monitor copy",
  interface_inventory: "Reported physical interface",
  monitor_cabling: "Capture cabling", visibility_gap: "Visibility gap", monitoring_host: "Zabbix host",
  monitoring_problem: "Zabbix problem", monitoring_event: "Zabbix event", monitoring_map: "Zabbix map",
  monitoring_metric: "Zabbix metric", interface_counters: "Interface counters",
  virtual_bridge_membership: "Configured virtual membership", capture_path: "Configured capture path",
  capture_delivery: "Observed packet delivery", application_ingestion: "Receiver ingestion",
  capture_telemetry: "Capture telemetry", unifi_port: "UniFi port", unifi_device: "UniFi device",
};
const NO_ZABBIX_SEVERITY = ["Unclassified", "Information", "Warning", "Average", "High", "Disaster"];

function noAtlasSource(source) {
  if (!source) return "";
  if (source.startsWith("proxmox:")) return "Proxmox";
  if (source.startsWith("unifi_wireless:") || source.startsWith("unifi_ports:")) return "UniFi";
  if (source.startsWith("zabbix_")) return "Zabbix";
  if (source.startsWith("tap:") || source === "manual_tap") return "TAP verification";
  return NO_TOPOLOGY_SOURCE[source] || source.replaceAll("_", " ");
}

function noAtlasEvidenceKey(row) {
  const c = row.context || {};
  return JSON.stringify([row.source, row.relationship_type, row.local_device, row.local_interface,
    row.remote_device, row.remote_interface, c.event_id, c.item_id, c.map_id, c.subnet,
    c.bssid, c.observed_direction, c.fdb_id, c.output, c.port, c.key]);
}

function netorbitAtlasRows(entities, view, filters = {}, friendlyName = () => null) {
  const nodes = new Map(entities.filter((s) => s.attributes.node_key).map((s) => [s.attributes.node_key, s]));
  const virtualLabels = new Map();
  for (const state of nodes.values()) {
    for (const row of state.attributes.relationship_evidence || []) {
      if (row.relationship_type === "virtual_host" || row.relationship_type === "guest_placement") {
        virtualLabels.set(row.local_device, row.context?.name || row.local_device.split(":").at(-1));
      }
    }
  }
  const name = (key) => {
    const state = nodes.get(key);
    return state ? friendlyName(state.entity_id) || state.attributes.label || state.attributes.friendly_name || key : virtualLabels.get(key) || key;
  };
  const query = (filters.query || "").trim().toLowerCase().split(/\s+/).filter(Boolean);
  const vlan = (filters.vlan || "").trim();
  const subnet = (filters.subnet || "").trim().toLowerCase();
  const category = filters.category || "";
  const rows = [];
  const failures = new Map();
  function matches(fields, vlans = [], subnets = []) {
    const text = fields.filter((v) => v != null).join(" ").toLowerCase();
    return query.every((term) => text.includes(term)) && (!vlan || vlans.map(String).includes(vlan))
      && (!subnet || subnets.some((value) => typeof value === "string" && value.toLowerCase().includes(subnet)));
  }
  function includes(row) {
    const layer = row.context?.layer || "physical";
    if (view === "overview") return query.length > 0;
    const monitoringIssue = ["monitoring_problem", "monitoring_event"].includes(row.relationship_type);
    if (category && category !== (row.context?.category || (row.classification === "conflicting" ? "security" : ""))) return false;
    if (view === "security") return row.classification === "conflicting" || monitoringIssue && row.context?.category === "security";
    if (view === "performance") return layer === "performance" || row.relationship_type === "monitoring_metric"
      || monitoringIssue && row.context?.category !== "security" || row.relationship_type === "monitoring_map";
    if (view === "monitoring") return layer === "monitoring" || row.relationship_type === "tap_port";
    return layer === view;
  }
  for (const [key, state] of nodes) {
    const a = state.attributes;
    const device = [name(key), a.hostname, a.fqdn, a.ip, a.mac, a.topology_role, key];
    if (view === "overview" && matches(device)) {
      rows.push({ id: key, kind: "device", title: name(key), node: key, detail: [a.fqdn || a.hostname, a.ip].filter(Boolean).join(" · "), state });
    }
    if (view === "overview" || view === "physical" || view === "performance") {
      const interfaces = a.interfaces?.length ? a.interfaces : a.ports || [];
      for (const iface of interfaces) {
        if (view === "overview" && !query.length || category) continue;
        if (view === "performance" && !iface.traffic && !iface.speed_mbps && !iface.speed) continue;
        if (!matches([...device, iface.name, iface.description, iface.alias, iface.if_index, iface.port, iface.id, ...(iface.bridge_ports || [])])) continue;
        const label = iface.name || (iface.if_index != null ? `ifIndex ${iface.if_index}` : `Port ${iface.port}`);
        rows.push({ id: `${key}:${iface.id || iface.port}`, kind: "interface", title: `${name(key)} · ${label}`, node: key, iface, state });
      }
    }
    for (const [source, observation] of Object.entries(a.topology_collections || {})) {
      if (["failed", "partial", "stale"].includes(observation.status)) failures.set(source, observation);
    }
    for (const row of a.relationship_evidence || []) {
      if (!includes(row)) continue;
      const c = row.context || {};
      const local = [name(row.local_device), row.local_interface].filter((x) => x != null).join(" · ");
      const remote = [name(row.remote_device), row.remote_interface].filter((x) => x != null).join(" · ");
      const label = NO_ATLAS_LABELS[row.relationship_type] || row.relationship_type;
      const vlans = [c.vlan_id, c.native_vlan, ...(c.vlan_indices || []), ...(c.trunk_vlans || []), ...(c.allowed_vlans || [])].filter((x) => x != null);
      const subnets = [c.subnet, c.address, ...(c.addresses || [])].filter(Boolean);
      if (!matches([...device, local, remote, label, c.name, c.description, c.ssid, c.zone, c.model, c.if_index, c.mac, c.ip, c.device_label, c.management_reference, c.remote_reference, c.remote_interface_reference, row.local_device, row.remote_device, c.cluster, c.host,
        c.status, c.status_value, c.category, c.sample_state, c.reported_interface, c.guest_name, c.bridge, c.area_id, ...(c.bridge_ports || []), ...(c.altnames || []), ...subnets], vlans, subnets)) continue;
      rows.push({
        id: noAtlasEvidenceKey(row), kind: "evidence",
        title: c.name && row.relationship_type !== "interface_configuration" ? c.name : label,
        detail: [local, remote].filter(Boolean).join(" → "), node: nodes.has(row.local_device) ? row.local_device : nodes.has(row.remote_device) ? row.remote_device : null,
        row, state, vlans, subnets,
      });
    }
  }
  rows.sort((a, b) => {
    const severity = (item) => item.row?.relationship_type === "monitoring_problem" ? (item.row.context.severity || 0) + 1 : 0;
    return severity(b) - severity(a) || a.title.localeCompare(b.title) || a.id.localeCompare(b.id);
  });
  return { rows, failures };
}

function noAtlasDetail(item) {
  if (item.kind === "device") return noEsc(item.state.state);
  if (item.kind === "interface") {
    const info = item.iface;
    return info.if_index != null ? noInterfaceDetails(info)
      : noEsc([info.alias, info.up === true ? "Link up" : info.up === false ? "Link down" : "", noSpeedText(info.speed)].filter(Boolean).join(" · "));
  }
  const row = item.row, c = row.context || {};
  if (c.layer === "virtual") return noEsc(noVirtualDetails(row).join(" · "));
  const fields = [
    row.classification, row.freshness === "stale" ? "Stale" : "", noAtlasSource(row.source),
    c.capture_link && `Capture link ${c.capture_link}`, c.capture_delivery && `Delivery ${c.capture_delivery}`,
    c.verification_status?.replaceAll("_", " "), c.verification_reference, c.category, c.event_value,
    c.sample_state?.replaceAll("_", " "), c.trigger_mapping_freshness === "unresolved" ? "Trigger host unresolved" : "",
    c.map_elements == null ? "" : `${c.map_elements} map elements`, c.map_links == null ? "" : `${c.map_links} map links`,
    c.interface_resolution === "unresolved" && c.reported_interface ? `Unmatched monitored interface ${c.reported_interface}` : "",
    c.capture_interface?.speed_mbps && noSpeedText(c.capture_interface.speed_mbps),
    c.capture_interface?.traffic?.rx_bps != null ? `Receive ${c.capture_interface.traffic.rx_bps.toLocaleString()} b/s` : "",
    c.area_id, c.poe_enabled == null ? "" : c.poe_enabled ? "PoE enabled" : "PoE disabled",
    c.poe_watts == null ? "" : `${c.poe_watts.toLocaleString()} W PoE`,
    row.observed_at ? new Date(row.observed_at).toLocaleString() : "", c.vdom, c.zone, c.ssid, c.description,
    ...item.vlans.map((vlan) => `VLAN ${vlan}`), ...item.subnets, c.detail,
    c.severity == null ? "" : NO_ZABBIX_SEVERITY[c.severity],
    c.signal_dbm == null ? "" : `${c.signal_dbm} dBm`,
    c.rx_rate_kbps == null ? "" : `Receive ${c.rx_rate_kbps.toLocaleString()} kb/s`,
    c.tx_rate_kbps == null ? "" : `Transmit ${c.tx_rate_kbps.toLocaleString()} kb/s`,
    c.previous_ap_mac ? `Previous AP ${c.previous_ap_mac}` : "", c.previous_host ? `Previous host ${c.previous_host}` : "",
    c.value == null ? "" : `${c.value.toLocaleString()} ${c.units || ""}`,
    c.utilization_pct == null ? "" : `${c.utilization_pct}% utilization`,
    c.monitoring_enabled == null ? "" : c.monitoring_enabled ? "Monitoring enabled" : "Monitoring disabled",
    ...(c.interfaces || []).map((i) => `${i.ip || i.dns || i.id} ${i.availability}`),
    c.acknowledged ? "Acknowledged" : "", c.suppressed ? "Suppressed" : "",
    ...["rx_bytes", "tx_bytes", "rx_errors", "tx_errors", "rx_dropped", "tx_dropped"]
      .filter((key) => c[key] != null).map((key) => `${key.replaceAll("_", " ")} ${c[key].toLocaleString()}`),
    c.status ? String(c.status) : "", c.route_type, c.configured != null ? (c.configured ? "Configured" : "Active table") : "",
    c.parent_interface ? `Parent ${c.parent_interface}` : "", c.bridge ? `Bridge ${c.bridge}` : "",
    c.parallel_interfaces > 1 ? `${c.parallel_interfaces} reported interfaces to peer` : "",
    c.aggregation_configured ? "Aggregation configured" : "",
  ].filter(Boolean).join(" · ");
  const href = typeof c.url === "string" && c.url.startsWith("https://") ? c.url : null;
  return noEsc(fields) + noAtlasTrend(c.history, c.units) + (href ? ` <a href="${noEsc(href)}" target="_blank" rel="noopener noreferrer">Open in Zabbix</a>` : "");
}

function noAtlasCollectionMessage(source, result) {
  const hints = {
    authentication_or_role_denied: "Check the read-only token and method permissions",
    tls_verification_failed: "Check the trusted certificate and server name",
    api_method_or_parameters_rejected: "Check the server version and role permissions",
    invalid_or_unsupported_response: "Check API availability, method permissions and response size",
    request_timeout: "Collection timed out. Check server response time",
    connection_failed: "Check collector connectivity",
    invalid_response: "The collector returned an invalid response",
    inventory_sweep_in_progress: "Collecting the next inventory batches on scheduled polls",
    event_sweep_in_progress: "Collecting the remaining event pages",
    trigger_sweep_in_progress: "Resolving the next trigger batch",
    inventory_id_limit: "Inventory exceeds the collection limit. Narrow the Zabbix token's host groups",
    event_inventory_limit: "Event coverage is capped. Narrow the Zabbix token's host groups",
    host_inventory_partial: "Item coverage depends on the incomplete host inventory",
    trigger_host_mappings_missing: "Trigger host associations are missing or hidden by permissions",
    rotating_selected_history: "Selected history series rotate between polls",
    history_window_limit: "Only the newest samples in the history window are shown",
    controller_observations_stale: "Check the Home Assistant UniFi connection and device timestamps",
    controller_port_table_missing: "The Home Assistant UniFi cache did not provide port tables",
    capture_path_limit: "Some configured capture paths exceed the diagram collection limit",
  };
  const reasons = (result.reasons || []).map((reason) => hints[reason] || reason.replaceAll("_", " "));
  const label = source.startsWith("zabbix_") ? `Zabbix ${source.slice(7)}` : noAtlasSource(source);
  return [`${label} ${result.status}`, ...new Set(reasons)].join(" · ");
}

function noAtlasTrend(points, units) {
  const samples = Array.isArray(points) ? points.slice(-24).filter((p) => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1])) : [];
  if (samples.length < 2) return "";
  const since = samples[0][0], end = samples.at(-1)[0], values = samples.map((p) => p[1]);
  const low = Math.min(...values), high = Math.max(...values);
  const path = samples.map(([clock, value], i) => `${i ? "L" : "M"}${(4 + 132 * (clock - since) / (end - since || 1)).toFixed(1)},${(28 - 24 * (value - low) / (high - low || 1)).toFixed(1)}`).join(" ");
  const title = `${samples.length} samples, ${low.toLocaleString()} to ${high.toLocaleString()} ${units || ""}`;
  return `<svg class="atlas-trend" role="img" aria-label="${noEsc(title)}" viewBox="0 0 140 32"><title>${noEsc(title)}</title><path d="${path}"/></svg>`;
}

function noAtlasMonitoringGraph(entities, view, rows, names) {
  const physical = netorbitEvidenceGraph(entities, "physical", {}, names);
  const nodes = new Map(physical.nodes.map((node) => [node.key, node])), groups = new Map();
  for (const item of rows) {
    const row = item.row;
    const key = row?.local_device || item.node;
    if (!key || row?.relationship_type === "monitoring_map") continue;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  const displayed = [...groups].slice(0, 60);
  const selected = new Map();
  for (const [key, records] of displayed) {
    const state = records[0].state;
    const matching = state.attributes.node_key === key;
    const node = nodes.get(key) || {
      key, label: matching ? names(state.entity_id) || state.attributes.label || key : records[0].detail.split(" · ")[0] || key,
      ports: new Map(), unresolved: !matching && !key.startsWith("proxmox:"),
    };
    const active = records.filter((item) => item.row?.relationship_type === "monitoring_problem" && !item.row.context.suppressed);
    const uncertain = records.filter((item) => item.row?.classification === "conflicting");
    const utilizations = records.flatMap((item) => {
      if (item.row?.freshness === "current" && item.row.context.utilization_pct != null) return [item.row.context.utilization_pct];
      return [item.iface?.traffic?.rx_utilization_pct, item.iface?.traffic?.tx_utilization_pct].filter(Number.isFinite);
    });
    const metrics = records.filter((item) => item.row?.relationship_type === "monitoring_metric");
    node.details = [`${records.length} matching records`];
    node.records = records.slice(0, 8).map((item) => item.id);
    node.role = view === "security" ? "Security evidence" : "Performance";
    node.summary = [active.length ? `${active.length} open problems` : "", uncertain.length ? `${uncertain.length} conflicts` : "",
      utilizations.length ? `Peak utilization ${Math.max(...utilizations)}%` : "",
      metrics.length ? `${metrics.length} metrics` : ""].filter(Boolean).join(" · ");
    node.conflict = uncertain.length > 0;
    node.overlay = view === "security" ? "security" : utilizations.some((p) => p >= 90) || active.length ? "warning" : "performance";
    node.stale = records.every((item) => item.row?.freshness === "stale");
    selected.set(key, node);
  }
  const edges = physical.edges.filter((edge) => selected.has(edge.from.key) && selected.has(edge.to.key));
  const portsUsed = new Map([...selected.values()].map((node) => [node, new Set()]));
  for (const edge of edges) {
    portsUsed.get(edge.from).add(edge.p);
    portsUsed.get(edge.to).add(edge.q);
  }
  for (const node of selected.values()) node.ports = new Map([...node.ports].filter(([, port]) => portsUsed.get(node).has(port)));
  return { nodes: [...selected.values()], edges, truncated: groups.size > displayed.length || physical.truncated };
}

function noAtlasLinks(rows, positions, view) {
  if (view !== "wireless") return "";
  const pairs = new Map();
  return rows.filter((item) => {
    const row = item.row;
    return row && ["protocol_adjacency", "physical_cabling", "wireless_association"].includes(row.relationship_type)
      && Object.hasOwn(positions, row.local_device) && Object.hasOwn(positions, row.remote_device) && row.local_device !== row.remote_device;
  }).slice(0, 40).map(({ row }) => {
    const key = [row.local_device, row.remote_device].sort().join("|");
    const step = (pairs.get(key) || 0) + 1;
    pairs.set(key, step);
    const a = positions[row.local_device], b = positions[row.remote_device];
    const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
    const shift = Math.min(90, 18 * step) * (row.local_device < row.remote_device ? 1 : -1);
    const x = (a.x + b.x) / 2 + (b.y - a.y) / length * shift;
    const y = (a.y + b.y) / 2 - (b.x - a.x) / length * shift;
    const cls = row.freshness === "stale" ? "stale" : row.classification === "conflicting" ? "conflict" : row.relationship_type === "physical_cabling" ? "cable" : "";
    return `<path class="${cls}" d="M${a.x},${a.y} Q${x.toFixed(1)},${y.toFixed(1)} ${b.x},${b.y}"><title>${noEsc(NO_ATLAS_LABELS[row.relationship_type])}</title></path>`;
  }).join("");
}

function netorbitEvidenceGraph(entities, view, filters = {}, names = () => null) {
  const physical = view === "physical";
  const states = new Map(entities.filter((s) => s.attributes.node_key).map((s) => [s.attributes.node_key, s]));
  const all = [...states.values()].flatMap((s) => s.attributes.relationship_evidence || []);
  const filtered = Object.values(filters).some((value) => value?.trim());
  const visible = filtered ? new Set(netorbitAtlasRows(entities, view, filters, names).rows.map((item) => item.row)) : null;
  const aliases = new Map(), chassis = new Map(), inventory = new Map();
  const types = physical ? ["physical_cabling", "protocol_adjacency", "tap_forwarding"] : ["monitor_copy", "monitor_cabling", "capture_path"];
  for (const row of all) {
    if (row.relationship_type === "tap_port") {
      const c = row.context || {};
      if (c.management_node_key) aliases.set(c.management_node_key, row.local_device);
      if (!chassis.has(row.local_device)) chassis.set(row.local_device, []);
      chassis.get(row.local_device).push(row);
    } else if (["interface_inventory", "virtual_host", "virtual_host_interface", "guest_placement"].includes(row.relationship_type)) {
      if (!inventory.has(row.local_device)) inventory.set(row.local_device, []);
      inventory.get(row.local_device).push(row);
    }
  }
  const keyOf = (key) => aliases.get(key) || key;
  const models = new Map();
  const ports = (node, port, unresolved = false) => {
    const label = port == null ? "Unreported port" : String(port);
    const key = port == null ? null : String(port);
    if (!node.ports.has(key)) node.ports.set(key, { key, label, unresolved, used: false });
    else if (unresolved) node.ports.get(key).unresolved = true;
    return node.ports.get(key);
  };
  const device = (key, edge = null, remote = false) => {
    if (models.has(key)) return models.get(key);
    const tap = chassis.get(key);
    const binding = tap?.[0].context || {};
    const state = states.get(key) || states.get(binding.management_node_key);
    const attrs = state?.attributes || {};
    const records = inventory.get(key) || [];
    const reported = records.find((r) => r.relationship_type === "virtual_host")?.context || records[0]?.context || {};
    const virtual = records.some((r) => ["virtual_host", "virtual_host_interface", "guest_placement"].includes(r.relationship_type));
    const capture = remote ? edge?.context?.tool : null;
    const resolution = remote ? edge?.context?.remote_device_resolution : null;
    const unresolved = ["ambiguous", "unresolved"].includes(resolution) || (!tap && !state && !reported.device_role && !virtual);
    const label = tap ? key.replace(/^tap:/, "") :
      (state && names(state.entity_id)) || attrs.label || reported.device_label || (virtual && (reported.host || reported.name)) || key;
    const role = tap ? "TAP chassis" : capture === "corelight" ? "Corelight capture" : capture === "netmon" ? "NetMon capture" :
      (virtual ? "Proxmox hypervisor" : { gateway: "Configured gateway", firewall: "Firewall", router: "Router", switch: "Switch",
        access_point: "Access point", endpoint: "Endpoint", isp: "ISP" }[attrs.topology_role] || (reported.device_role ? "Firewall" : ""));
    const node = { key, label, role, unresolved, ports: new Map(), chassis: !!tap,
      state, management: binding.management_resolution, model: binding.model,
      jump: virtual ? { view: "virtual", query: key } : null };
    models.set(key, node);
    if (tap) {
      for (const row of tap) {
        if (physical && row.context.port_role === "monitor_output") continue;
        Object.assign(ports(node, row.local_interface), {
          output: row.context.port_role === "monitor_output", aggregate: row.context.aggregation_configured, usage: row.context.output_usage, observation: row,
        });
      }
    } else if (physical) {
      for (const row of records) if (row.local_interface != null) ports(node, row.local_interface);
    }
    return node;
  };
  const terminal = (deviceKey, port) => JSON.stringify([deviceKey, port == null ? null : String(port)]);
  const cablePeers = new Map();
  for (const row of all) {
    if (row.relationship_type !== "physical_cabling" || row.classification !== "confirmed" || row.freshness !== "current") continue;
    for (const [here, port, peer] of [
      [row.local_device, row.local_interface, row.remote_device], [row.remote_device, row.remote_interface, row.local_device],
    ]) {
      if (here == null || port == null || peer == null) continue;
      const key = terminal(keyOf(here), port);
      if (!cablePeers.has(key)) cablePeers.set(key, new Set());
      cablePeers.get(key).add(keyOf(peer));
    }
  }
  const records = new Map();
  const captureRecords = new Map();
  const captureKey = (tap, output) => JSON.stringify([tap, output]);
  if (!physical) for (const row of all) {
    if (!["capture_delivery", "capture_telemetry", "application_ingestion"].includes(row.relationship_type)) continue;
    const c = row.context || {};
    const key = captureKey(c.tap_id, c.output ?? row.local_interface);
    if (!captureRecords.has(key)) captureRecords.set(key, []);
    captureRecords.get(key).push(row);
  }
  const executable = all.filter((row) => types.includes(row.relationship_type))
    .sort((a, b) => types.indexOf(a.relationship_type) - types.indexOf(b.relationship_type));
  let truncated = false;
  for (const row of executable) {
    if (visible && !visible.has(row)) continue;
    const kind = row.relationship_type, a = keyOf(row.local_device);
    if (!a) continue;
    if (row.remote_device == null && kind !== "protocol_adjacency") continue;
    const b = keyOf(row.remote_device) || `Unresolved peer of ${a}/${row.local_interface ?? "unknown port"}`;
    const ai = terminal(a, row.local_interface), bi = terminal(b, row.remote_interface);
    if (kind === "protocol_adjacency" &&
      ((cablePeers.has(ai) && !cablePeers.get(ai).has(b)) || (cablePeers.has(bi) && !cablePeers.get(bi).has(a)))) continue;
    if (kind === "protocol_adjacency") {
      const cable = records.get(JSON.stringify(["physical_cabling", ...[ai, bi].sort()]));
      if (cable?.classification === "confirmed" && !cable.stale) continue;
    }
    const directional = ["tap_forwarding", "monitor_copy", "monitor_cabling", "capture_path"].includes(kind);
    const pair = directional ? [ai, bi, row.context?.observed_direction] : [ai, bi].sort();
    const id = JSON.stringify([kind, ...pair]);
    const prior = records.get(id);
    if (prior) {
      prior.observations.push(row);
      if (row.classification === "conflicting") prior.classification = "conflicting";
      prior.stale &&= row.freshness === "stale";
      continue;
    }
    if (records.size >= 160) { truncated = true; break; }
    const from = device(a, row), to = device(b, row, true);
    const p = ports(from, row.local_interface, ["unresolved", "ambiguous"].includes(row.context?.local_interface_resolution));
    const q = ports(to, row.remote_interface, ["unresolved", "ambiguous"].includes(row.context?.remote_interface_resolution));
    p.used = q.used = true;
    if (kind === "monitor_copy") q.copied = true;
    const context = row.context || {};
    const capture = captureRecords.get(captureKey(context.tap_id,
      kind === "monitor_copy" ? row.remote_interface : context.output ?? row.local_interface)) || [];
    const related = capture.filter((observation) => kind === "monitor_copy"
      ? observation.relationship_type === "capture_delivery" &&
        JSON.stringify(observation.context.observed_direction) === JSON.stringify(context.observed_direction)
      : observation.relationship_type !== "capture_delivery" && observation.local_device === row.remote_device
        && observation.local_interface === row.remote_interface);
    records.set(id, { from, to, p, q, kind, directional, classification: row.classification,
      stale: row.freshness === "stale", observations: [row, ...related] });
  }
  for (const [key, rows] of chassis) if (!visible || rows.some((row) => visible.has(row))) device(key);
  if (physical) {
    if (!visible && states.has("hub:gateway")) device("hub:gateway");
    for (const [key, rows] of inventory) {
      if (rows.some((row) => row.relationship_type === "interface_inventory" && (!visible || visible.has(row)))) device(keyOf(key));
    }
  }
  return { nodes: [...models.values()], edges: [...records.values()], truncated };
}

function noVirtualDetails(row) {
  const c = row.context || {};
  const link = c.up == null ? "" : c.up ? "Link up" : "Link down";
  const active = c.active == null ? "" : c.active ? "Active in Proxmox" : "Inactive in Proxmox";
  return [row.classification, row.freshness === "stale" ? "Stale" : "", noAtlasSource(row.source),
    row.observed_at && new Date(row.observed_at).toLocaleString(), c.status_value, c.status,
    c.uptime != null ? `Uptime ${Math.floor(c.uptime / 3600)} h` : "", c.template ? "Template" : "",
    c.mac && `MAC ${c.mac}`, c.altnames?.length ? `Alternate names ${c.altnames.join(", ")}` : "", c.ip, ...(c.addresses || []), link, active,
    c.link_down ? "Administratively disconnected" : "", noSpeedText(c.speed_mbps),
    c.bridge && `Bridge ${c.bridge}`, c.bridge_resolution === "unresolved" ? "Bridge not resolved in host inventory" : "",
    c.member_resolution === "unresolved" ? "Member not resolved in host inventory" : "", c.vlan_id != null ? `VLAN ${c.vlan_id}` : "",
    c.vlan_aware ? "VLAN-aware" : "", c.bridge_vids && `Bridge VLANs ${c.bridge_vids}`,
    c.trunk_vlans?.length ? `Trunk VLANs ${c.trunk_vlans.join(", ")}` : "",
    c.bridge_ports?.length ? `Members ${c.bridge_ports.join(", ")}` : "",
    c.bond_members?.length ? `Bond members ${c.bond_members.join(", ")}` : "",
    c.physical_reachability?.length ? "Learned MAC reachability available in relationship records" : "",
  ].filter(Boolean);
}

function netorbitVirtualGraph(entities, filters = {}, names = () => null, collapsed = new Set()) {
  const reported = entities.flatMap((state) => state.attributes.relationship_evidence || []);
  const inventory = reported.filter((row) => ["virtual_host", "virtual_host_interface", "guest_placement", "virtual_interface"].includes(row.relationship_type));
  const matching = Object.values(filters).some((v) => v?.trim())
    ? new Set(netorbitAtlasRows(entities, "virtual", filters, names).rows.map((item) => item.row)) : null;
  const states = new Map(entities.map((s) => [s.attributes.node_key, s]));
  const nodes = new Map(), edges = [], matches = new Set();
  const port = (node, label, id = label) => {
    if (!node.ports.has(id)) node.ports.set(id, { key: id, label });
    return node.ports.get(id);
  };
  const add = (key, label, role, row, parent = null) => {
    if (!nodes.has(key)) {
      nodes.set(key, { key, label, role, parent, ports: new Map(), details: [], stale: false, unresolved: false });
    }
    const node = nodes.get(key);
    if (row) {
      node.details.push(...noVirtualDetails(row));
      node.stale ||= row.freshness === "stale";
      node.conflict ||= row.classification === "conflicting";
      if (matching?.has(row)) matches.add(node);
    }
    return node;
  };
  const wire = (from, to, p, q, kind, row, classification = row.classification) => {
    edges.push({ from, to, p, q, kind, directional: false, classification,
      stale: row.freshness === "stale" || from.stale || to.stale, observations: [row] });
  };
  const host = (key, c) => {
    const cluster = add(`cluster:${c.cluster}`, c.cluster, "Proxmox cluster");
    cluster.group = true;
    if (!matching && collapsed.has(cluster.key)) return null;
    return add(key, c.host || c.name || key.split(":").at(-1), "Hypervisor", null, cluster);
  };
  const ifaceKey = (hostKey, name) => JSON.stringify([hostKey, name]);
  const hostRows = inventory.filter((row) => row.relationship_type === "virtual_host");
  for (const row of hostRows) {
    const node = host(row.local_device, row.context);
    if (!node) continue;
    add(node.key, node.label, node.role, row);
    node.group = true;
    node.summary = row.context.status_value || "Status unknown";
    wire(node.parent, node, port(node.parent, "Hosts"), port(node, "Cluster"), "virtual_group", row);
  }
  const interfaces = new Map();
  for (const row of inventory.filter((item) => item.relationship_type === "virtual_host_interface")) {
    const c = row.context;
    const server = nodes.get(row.local_device) || host(row.local_device, { ...c, name: undefined });
    if (!server) continue;
    server.group = true;
    if (!matching && collapsed.has(server.key)) continue;
    const key = ifaceKey(row.local_device, row.local_interface);
    const role = { bridge: "Bridge", OVSBridge: "Bridge", bond: "Bond", OVSBond: "Bond",
      eth: "Physical NIC", vlan: "VLAN interface" }[c.interface_type] || "Host interface";
    const node = add(key, row.local_interface, role, row, server);
    node.group = role === "Bridge" || role === "Bond";
    node.summary = c.up === undefined || c.up === null
      ? c.active == null ? "Link unknown" : c.active ? "Active" : "Inactive"
      : c.up ? "Link up" : "Link down";
    interfaces.set(key, { node, row });
    wire(server, node, port(server, "Interfaces"), port(node, "Host"), "virtual_group", row);
  }
  for (const { node, row } of interfaces.values()) {
    if (!matching && collapsed.has(node.key)) continue;
    const c = row.context;
    const members = [...(c.bridge_ports || []), ...(c.bond_members || [])];
    if (c.parent_interface) members.push(c.parent_interface);
    for (const label of new Set(members)) {
      const key = ifaceKey(row.local_device, label);
      if (key === node.key) continue;
      const member = interfaces.get(key)?.node || add(key, label, "Unreported interface", null, node.parent);
      if (!interfaces.has(key)) member.unresolved = true;
      const membership = reported.find((r) => r.relationship_type === "virtual_bridge_membership"
        && r.local_device === row.local_device && r.local_interface === label && r.remote_interface === row.local_interface);
      wire(member, node, port(member, "Membership"), port(node, "Members"), "bridge_membership", membership || row,
        interfaces.has(key) ? (membership || row).classification : "unknown");
    }
  }
  for (const row of inventory.filter((item) => item.relationship_type === "guest_placement")) {
    const c = row.context;
    const server = nodes.get(row.remote_device) || host(row.remote_device, c);
    if (!server) continue;
    server.group = true;
    if (!matching && collapsed.has(server.key)) continue;
    const label = c.name || `${c.kind === "lxc" ? "LXC" : "VM"} ${c.vmid}`;
    const guest = add(row.local_device, label, c.kind === "lxc" ? "LXC" : "VM", row, server);
    guest.group = true;
    guest.summary = [c.name && c.vmid, c.status || "Status unknown"].filter(Boolean).join(" · ");
    wire(server, guest, port(server, "Guests"), port(guest, "Runs on"), "virtual_group", row);
  }
  for (const row of inventory.filter((item) => item.relationship_type === "virtual_interface")) {
    const guest = nodes.get(row.local_device);
    if (!guest || (!matching && collapsed.has(guest.key))) continue;
    const c = row.context, label = c.guest_name || row.local_interface;
    const nic = add(ifaceKey(guest.key, row.local_interface), label, "Guest NIC", row, guest);
    nic.summary = c.vlan_id == null ? c.bridge || "Bridge unspecified" : `VLAN ${c.vlan_id}`;
    wire(guest, nic, port(guest, "Interfaces"), port(nic, "Guest"), "virtual_group", row);
    if (!row.remote_interface) continue;
    const key = ifaceKey(row.remote_device, row.remote_interface);
    const bridge = interfaces.get(key)?.node || add(key, row.remote_interface, "Unreported bridge", null, nodes.get(row.remote_device));
    if (!interfaces.has(key)) bridge.unresolved = true;
    if (!matching && collapsed.has(bridge.key)) continue;
    wire(nic, bridge, port(nic, "Bridge"), port(bridge, "Guests"), "guest_network", row,
      interfaces.has(key) ? row.classification : "unknown");
  }
  for (const row of reported.filter((item) => item.relationship_type === "monitoring_metric")) {
    const hostNode = nodes.get(row.local_device);
    const node = interfaces.get(ifaceKey(row.local_device, row.local_interface))?.node || (row.local_interface == null ? hostNode : null);
    const c = row.context || {};
    if (!node || c.value == null) continue;
    if (node.details.length < 48) node.details.push(`${c.name || c.metric}: ${c.value.toLocaleString()} ${c.units || ""}${row.freshness === "stale" ? " (stale)" : ""}`);
    if (c.utilization_pct != null && row.freshness === "current") node.summary += ` · ${c.utilization_pct}% utilization`;
  }
  for (const row of reported.filter((item) => item.relationship_type === "physical_cabling")) {
    for (const [hostKey, iface, peer, peerPort] of [
      [row.local_device, row.local_interface, row.remote_device, row.remote_interface],
      [row.remote_device, row.remote_interface, row.local_device, row.local_interface],
    ]) {
      const nic = interfaces.get(ifaceKey(hostKey, iface))?.node;
      if (!nic || !peer) continue;
      const state = states.get(peer);
      const label = (state && (names(state.entity_id) || state.attributes.label)) || nodes.get(peer)?.label || peer.replace(/^tap:/, "");
      const external = add(`uplink:${peer}`, label, peer.startsWith("tap:") ? "TAP chassis" : "Physical peer");
      external.jump = { view: "physical", query: peer };
      nic.jump = { view: "physical", query: hostKey };
      // Represent only the operator-verified cable in Virtual. FDB rows remain reachability details.
      wire(nic, external, port(nic, "Physical uplink"), port(external, peerPort || "Unreported port"), "physical_cabling", row);
      nic.details.push(...[noAtlasSource(row.source), row.observed_at, row.classification].filter(Boolean));
    }
  }
  let selected = [...nodes.values()];
  if (matching) {
    const keep = new Set(matches);
    for (const edge of edges) {
      if (matches.has(edge.from) || matches.has(edge.to)) keep.add(edge.from).add(edge.to);
    }
    for (const node of [...keep]) for (let parent = node.parent; parent; parent = parent.parent) keep.add(parent);
    selected = selected.filter((node) => keep.has(node));
  }
  const visible = new Set(selected.slice(0, 150));
  const filtered = edges.filter(({ from, to }) => visible.has(from) && visible.has(to));
  return { nodes: [...visible], edges: filtered.slice(0, 160), truncated: selected.length > 150 || filtered.length > 160,
    collapsed, searching: !!matching, virtual: true };
}

const NO_GRAPH_WIDTH = 350;
const NO_GRAPH_EDGE = {
  physical_cabling: ["cable", "Verified cable"],
  protocol_adjacency: ["adjacency", "Protocol adjacency"],
  tap_forwarding: ["inline", "Inline forwarding"],
  monitor_copy: ["copy", "Replicated traffic"],
  monitor_cabling: ["capture", "Capture cable"],
  capture_path: ["capture-path", "Configured virtual path"],
  virtual_group: ["group-edge", "Inventory membership"],
  bridge_membership: ["bridge-edge", "Configured membership"],
  guest_network: ["guest-edge", "Guest bridge attachment"],
};

function netorbitEvidenceLayout(graph, layout) {
  const boxes = new Map(), neighbors = new Map(), attached = new Map();
  const boxWidth = graph.virtual ? 250 : NO_GRAPH_WIDTH;
  for (const node of graph.nodes) {
    neighbors.set(node, new Set());
    attached.set(node, new Map());
  }
  for (const { from, to, p, q } of graph.edges) {
    if (from === to) continue;
    for (const [node, port, peer] of [[from, p, to], [to, q, from]]) {
      neighbors.get(node).add(peer);
      const byPort = attached.get(node);
      if (!byPort.has(port)) byPort.set(port, []);
      byPort.get(port).push(peer);
    }
  }
  const nodes = graph.nodes.slice().sort((a, b) =>
    Number(b.chassis || b.role === "Proxmox cluster") - Number(a.chassis || a.role === "Proxmox cluster") || neighbors.get(b).size - neighbors.get(a).size || a.key.localeCompare(b.key));
  const gateway = nodes.find((node) => node.key === "hub:gateway");
  if (gateway) nodes.unshift(...nodes.splice(nodes.indexOf(gateway), 1));

  let width = 0, top = 40;
  for (const anchor of nodes) {
    if (boxes.has(anchor)) continue;
    const levels = [[anchor]], seen = new Set([anchor]);
    for (let i = 0; i < levels.length; i++) {
      const next = [];
      for (const node of levels[i]) {
        for (const peer of neighbors.get(node)) {
          if (seen.has(peer)) continue;
          seen.add(peer);
          next.push(peer);
        }
      }
      if (next.length) levels.push(next);
    }
    const cellW = boxWidth + (graph.virtual ? 96 : 134);
    const cellH = Math.max(158, ...[...seen].map((node) => 110 + 27 * node.ports.size));
    const pos = new Map([[anchor, { x: 0, y: 0 }]]);
    if (layout === "tree") {
      levels.forEach((level, depth) => level.forEach((node, i) => pos.set(node, {
        x: depth * cellW, y: (i - (level.length - 1) / 2) * cellH,
      })));
    } else {
      const groups = layout === "balloon" ? levels.slice(1) : [levels.slice(1).flat()];
      let ring = 0;
      for (const group of groups) {
        for (let start = 0; start < group.length;) {
          ring++;
          const count = Math.min(group.length - start, ring * 6);
          // Scale the ring in each dimension by the node box and surrounding gutter.
          for (let i = 0; i < count; i++) {
            const angle = 2 * Math.PI * i / count + (gateway === anchor ? 0 : Math.PI);
            pos.set(group[start + i], { x: ring * cellW * Math.cos(angle), y: ring * cellH * Math.sin(angle) });
          }
          start += count;
        }
      }
    }
    const left = Math.min(...[...pos.values()].map(({ x }) => x));
    const upper = Math.min(...[...pos.values()].map(({ y }) => y));
    let bottom = top;
    for (const [node, point] of pos) {
      const x = Math.round(point.x - left + 46), y = Math.round(point.y - upper + top);
      const bySide = { left: [], right: [] }, paired = new Set();
      const ownEdges = graph.edges.filter((edge) => edge.from === node && edge.to === node);
      const lean = (port) => (attached.get(node).get(port) || [])
        .reduce((sum, peer) => sum + pos.get(peer).x - point.x, 0);
      for (const { p, q, kind } of ownEdges) {
        if (kind !== "tap_forwarding" || paired.has(p) || paired.has(q)) continue;
        const [left, right] = lean(p) <= lean(q) ? [p, q] : [q, p];
        bySide.left.push(left);
        bySide.right.push(right);
        paired.add(p).add(q);
      }
      const internalInputs = new Set(ownEdges.filter((edge) => edge.kind === "monitor_copy").map((edge) => edge.p));
      for (const [i, port] of [...node.ports.values()].entries()) {
        if (paired.has(port)) continue;
        const dx = lean(port);
        let side = dx < 0 ? "left" : "right";
        if (node.chassis && Math.abs(dx) < 1) {
          side = port.output ? "right" : internalInputs.has(port) || i % 2 === 0 ? "left" : "right";
        }
        bySide[side].push(port);
      }
      const h = 72 + Math.max(1, bySide.left.length, bySide.right.length) * 27;
      const terminals = new Map();
      Object.entries(bySide).forEach(([side, ports]) => ports.forEach((p, i) => terminals.set(p, {
        x: side === "left" ? x : x + boxWidth, y: y + 65 + 27 * i, side,
      })));
      boxes.set(node, { x, y, w: boxWidth, h, terminals });
      bottom = Math.max(bottom, y + h);
      width = Math.max(width, x + boxWidth + 46);
    }
    top = bottom + 70;
  }
  return { boxes, width, height: top - 30 };
}

function noGraphRoute(a, b, obstacles, lane, occupied) {
  const clear = (p, q) => obstacles.every(({ x, y, w, h }) => {
    if (p.x === q.x) return p.x <= x || p.x >= x + w || Math.max(p.y, q.y) <= y || Math.min(p.y, q.y) >= y + h;
    return p.y <= y || p.y >= y + h || Math.max(p.x, q.x) <= x || Math.min(p.x, q.x) >= x + w;
  });
  const offset = 14 + 4 * (lane % 6);
  const start = { x: a.x + (a.side === "left" ? -offset : offset), y: a.y };
  const end = { x: b.x + (b.side === "left" ? -offset : offset), y: b.y };
  const offsets = [0, 6, -6, 12, -12, 18, -18];
  const xs = [...offsets.map((n) => (start.x + end.x) / 2 + n), start.x, end.x];
  const ys = offsets.map((n) => (start.y + end.y) / 2 + n);
  for (const { x, y, w, h } of obstacles) {
    xs.push(x - offset, x + w + offset);
    ys.push(y - offset, y + h + offset);
  }
  const candidates = [
    ...xs.map((x) => [start, { x, y: start.y }, { x, y: end.y }, end]),
    ...ys.map((y) => [start, { x: start.x, y }, { x: end.x, y }, end]),
  ];
  const score = (points) => points.slice(1).reduce((cost, p, i) => {
    const q = points[i];
    const span = noGraphSpan(p, q);
    const overlap = (occupied.get(span.axis) || []).reduce((sum, wire) =>
      sum + Math.max(0, Math.min(span.end, wire.end) - Math.max(span.start, wire.start)), 0);
    return cost + span.end - span.start + overlap * 5 + (clear(p, q) ? 0 : 100000);
  }, 0);
  let best = candidates[0], cost = score(best);
  for (const points of candidates.slice(1)) {
    const other = score(points);
    if (other < cost) { best = points; cost = other; }
  }
  for (let i = 1; i < best.length; i++) {
    const span = noGraphSpan(best[i - 1], best[i]);
    if (span.end === span.start) continue;
    if (!occupied.has(span.axis)) occupied.set(span.axis, []);
    occupied.get(span.axis).push(span);
  }
  return [a, ...best, b];
}

function noGraphSpan(p, q) {
  return p.x === q.x ? { axis: `x${p.x}`, start: Math.min(p.y, q.y), end: Math.max(p.y, q.y) }
    : { axis: `y${p.y}`, start: Math.min(p.x, q.x), end: Math.max(p.x, q.x) };
}

function noGraphEdgeDescription(edge) {
  const { from, to, p, q, kind, directional, classification, stale, observations } = edge;
  const evidence = observations.map((row) => [noAtlasSource(row.source), row.context?.observed_direction && `Copied ${row.context.observed_direction.from} → ${row.context.observed_direction.to}`,
    row.observed_at && new Date(row.observed_at).toLocaleString(), row.context?.remote_reference,
    row.context?.remote_interface_reference, row.context?.capture_link && `Capture link ${row.context.capture_link}`,
    row.context?.capture_delivery && `Delivery ${row.context.capture_delivery}`,
    row.context?.verification_status?.replaceAll("_", " ")].filter(Boolean).join(" · "));
  return [`${from.label} · ${p.label}${directional ? " → " : " ↔ "}${to.label} · ${q.label}`,
    NO_GRAPH_EDGE[kind][1], classification, stale ? "Stale" : "", ...new Set(evidence)].filter(Boolean).join(" · ");
}

function netorbitEvidenceSvg(graph, layout, view) {
  if (!graph.nodes.length) return '<div class="atlas-meta">No matching topology evidence.</div>';
  const { boxes, width, height } = netorbitEvidenceLayout(graph, layout);
  const lanes = new Map(), occupied = new Map(), internalPorts = new Map(), boxesList = [...boxes.values()];
  const edges = graph.edges.map((edge, i) => {
    const { from, to, p, q, kind, directional, stale, classification } = edge;
    const box = boxes.get(from), peer = boxes.get(to);
    const a = box.terminals.get(p), b = peer.terminals.get(q);
    const key = JSON.stringify([from.key, to.key].sort());
    const lane = lanes.get(key) || 0;
    lanes.set(key, lane + 1);
    let route;
    if (box === peer) {
      const x = box.x + box.w / 2 - 42 + (lane % 13) * 7;
      const offset = a.y === b.y && a.side === "right" ? 16 : 8;
      const inward = (end, port) => {
        const uses = internalPorts.get(port) || 0;
        internalPorts.set(port, uses + 1);
        const delta = kind === "monitor_copy" ? 5 + (uses % 4) * 5 : offset;
        return { x: box.x + (end.side === "left" ? 13 : box.w - 13), y: end.y + delta };
      };
      const start = inward(a, p), end = inward(b, q);
      route = [start, { x, y: start.y }, { x, y: end.y }, end];
    } else {
      route = noGraphRoute(a, b, boxesList, lane, occupied);
    }
    const path = route.map(({ x, y }, j) => `${j ? "L" : "M"}${x},${y}`).join(" ");
    const [style] = NO_GRAPH_EDGE[kind];
    const down = kind === "monitor_cabling" && edge.observations.some((row) => row.context?.capture_link === "down");
    const cls = [classification === "conflicting" ? " conflict" : classification !== "confirmed" ? " uncertain" : "",
      down ? " link-down" : ""].join("");
    const details = noEsc(noGraphEdgeDescription(edge));
    return { internal: box === peer, markup: `<g class="atlas-wire ${style}${cls}${stale ? " stale" : ""}" role="button" tabindex="0"
      data-edge="${i}" data-kind="${kind}" data-classification="${noEsc(classification)}" aria-label="${details}">
      <title>${details}</title><path class="wire-hit" d="${path}"/><path class="wire-line" d="${path}"${directional ? ' marker-end="url(#atlas-arrow)"' : ""}/></g>` };
  });
  const nodes = graph.nodes.map((node, i) => {
    const { x, y, w, h } = boxes.get(node);
    const info = [node.role, node.summary, node.stale ? "Stale" : "", node.conflict ? "Conflicting" : "", node.model, node.unresolved ? "Unresolved device" : "",
      node.management && node.management !== "unconfigured" ? `Management ${node.management}` : ""].filter(Boolean).join(" · ");
    const ports = [...boxes.get(node).terminals].map(([p, point]) => {
      const left = point.side === "left";
      const unused = p.usage === "unused" || (!p.usage && p.output && !p.used);
      const label = [p.label, p.aggregate ? "aggregate" : "", unused ? "unused" :
        p.usage === "link_reported_without_configuration" ? "link up, configuration unknown" :
        p.output && (p.usage === "cabled_without_replication" || (!p.usage && !p.copied)) ? "no copy configured" : "", p.unresolved ? "unresolved" : ""].filter(Boolean).join(" · ");
      return `<g class="atlas-port${p.unresolved ? " unresolved" : ""}${unused ? " unused" : ""}" data-port="${noEsc(p.label)}">
        <title>${noEsc(label)}</title><circle cx="${point.x}" cy="${point.y}" r="4"/>
        <text x="${point.x + (left ? 10 : -10)}" y="${point.y}" text-anchor="${left ? "start" : "end"}">${noEsc(noTrunc(label, 26))}</text></g>`;
    }).join("");
    const closed = graph.collapsed?.has(node.key);
    const action = closed ? "Expand" : "Collapse";
    const toggle = node.group && !graph.searching ? `<g class="atlas-group-toggle" role="button" tabindex="0" data-group="${i}"
      aria-expanded="${!closed}" aria-label="${action} ${noEsc(node.label)}"><rect x="${x + w - 38}" y="${y + 8}" width="28" height="24" rx="5"/>
      <text x="${x + w - 24}" y="${y + 24}" text-anchor="middle">${closed ? "+" : "−"}</text></g>` : "";
    return {
      box: `<rect class="atlas-box${node.chassis ? " chassis" : ""}${node.unresolved ? " unresolved" : ""}${node.stale ? " stale" : ""}${node.overlay ? ` overlay-${node.overlay}` : ""}" x="${x}" y="${y}" width="${w}" height="${h}" rx="12"/>`,
      content: `<g class="atlas-node" data-node="${noEsc(node.key)}"><g class="atlas-node-label" tabindex="0" role="button" data-device="${i}" aria-label="${noEsc([node.label, info].filter(Boolean).join(" · "))}">
        <title>${noEsc([node.label, info].filter(Boolean).join(" · "))}</title>
        <text x="${x + 14}" y="${y + 23}">${noEsc(noTrunc(node.label, graph.virtual ? (node.group ? 26 : 31) : 44))}</text>
        <text class="atlas-node-info" x="${x + 14}" y="${y + 43}">${noEsc(noTrunc(info, graph.virtual ? 38 : 53))}</text></g>${toggle}${ports}</g>`,
    };
  });
  const kinds = view === "physical" ? ["physical_cabling", "protocol_adjacency", "tap_forwarding"] : view === "virtual"
    ? ["virtual_group", "bridge_membership", "guest_network", "physical_cabling"] : ["monitor_copy", "monitor_cabling"];
  const legend = kinds.map((kind) => {
    const [style, label] = NO_GRAPH_EDGE[kind];
    return `<span><i class="${style}"></i>${label}${kind === "tap_forwarding" || kind.startsWith("monitor_") ? " →" : ""}</span>`;
  }).join("");
  const center = boxes.get(graph.nodes.find((node) => node.chassis) || graph.nodes[0]);
  return `<div class="atlas-key">${legend}<span><i class="conflict"></i>Conflicting</span><span><i class="uncertain"></i>Uncertain</span><span><i class="stale"></i>Stale</span>${view === "monitoring" && graph.edges.some((e) =>
      e.observations.some((r) => r.context?.capture_link === "down")) ? '<span><i class="link-down"></i>Capture link down</span>' : ""}<button type="button" class="atlas-fit" aria-pressed="false">Fit diagram</button></div>
    ${graph.truncated ? '<div class="atlas-meta">Graph display limit reached. Search to narrow the graph.</div>' : ""}
    <div class="atlas-graph-scroll" tabindex="0" aria-label="Scrollable topology diagram"><svg data-layout="${layout}"
      width="${width}" height="${height}" style="--atlas-width:${width}px;--atlas-height:${height}px" data-center-x="${center.x + center.w / 2}" data-center-y="${center.y + center.h / 2}" viewBox="0 0 ${width} ${height}" role="group" aria-label="${NO_ATLAS_VIEWS[view]} topology">
      <defs><marker id="atlas-arrow" orient="auto" markerWidth="7" markerHeight="7" refX="5" refY="3" viewBox="0 0 6 6"><path fill="context-stroke" d="M0 0 L6 3 L0 6 Z"/></marker></defs>
      ${edges.filter((e) => !e.internal).map((e) => e.markup).join("")}
      ${nodes.map((n) => n.box).join("")}${edges.filter((e) => e.internal).map((e) => e.markup).join("")}
      ${nodes.map((n) => n.content).join("")}</svg></div><div class="atlas-graph-detail" aria-live="polite"></div>`;
}

function noInterfaceMatches(iface, query) {
  const fields = [iface.name, iface.alias, iface.description, iface.id, iface.if_index,
    iface.port, ...(iface.bridge_ports || [])];
  const text = fields.filter((v) => v != null).join(" ").toLowerCase();
  return query.trim().toLowerCase().split(/\s+/).every((word) => text.includes(word));
}

function noInterfaceDetails(iface) {
  const admin = { 1: "Admin up", 2: "Admin down", 3: "Admin testing" }[iface.admin_status];
  const oper = { 1: "Link up", 2: "Link down", 3: "Testing", 4: "Link unknown", 5: "Dormant",
    6: "Hardware absent", 7: "Lower layer down" }[iface.oper_status];
  const fields = [`ifIndex ${iface.if_index}`, iface.description, iface.alias, admin, oper,
    iface.speed_mbps ? noSpeedText(iface.speed_mbps) : "",
    iface.duplex && iface.duplex !== "unknown" ? `${iface.duplex} duplex` : "",
    iface.freshness === "stale" ? "Stale · last known" : ""];
  for (const [direction, label] of [["rx", "Receive"], ["tx", "Transmit"]]) {
    const rate = iface.traffic?.[`${direction}_bps`];
    const utilization = iface.traffic?.[`${direction}_utilization_pct`];
    if (rate != null) {
      fields.push(`${label} ${rate.toLocaleString()} b/s${utilization == null ? "" : ` (${utilization}%)`}`);
    }
  }
  return noEsc(fields.filter(Boolean).join(" · "));
}

function noPortEvidence(rows, all, showLocal = false) {
  const labels = {
    protocol_adjacency: "Protocol adjacency", physical_cabling: "Manually verified cabling",
    mac_reachability: "MAC reachability", ip_reachability: "IP reachability", aggregate_membership: "Aggregate membership",
  };
  return rows.map((r) => {
    let label = labels[r.relationship_type] || "Connectivity unknown";
    if (r.classification === "confirmed" && r.relationship_type === "protocol_adjacency") label = "Confirmed protocol adjacency";
    if (r.classification === "conflicting") label = `Conflicting evidence · ${label}`;
    if (r.classification === "unknown" && r.relationship_type !== "unknown") label += " · peer unknown";
    const c = r.context || {};
    const remote = r.remote_device && all[r.remote_device];
    const peer = remote ? remote.label : (c.system_name || r.remote_device);
    const endpoint = r.remote_interface == null
      ? (r.relationship_type === "protocol_adjacency" || r.relationship_type === "physical_cabling" ? "remote interface unknown" : "")
      : `remote interface ${r.remote_interface}`;
    const context = [];
    if (c.fdb_id != null) context.push(`FDB ${c.fdb_id}`);
    if (c.vlan_id != null) context.push(`VLAN ${c.vlan_id}`);
    if (c.parallel_interfaces > 1) context.push(`${c.parallel_interfaces} reported interfaces to peer`);
    for (const index of c.vlan_indices || []) context.push(index > 4094 ? `VLAN index ${index}` : `VLAN ${index}`);
    if (r.freshness === "stale") context.push("Stale · last known");
    if (r.observed_at) context.push(new Date(r.observed_at).toLocaleString());
    const local = showLocal && r.local_interface != null ? `Interface ${r.local_interface} · `
      : showLocal && c.lldp_local_port_number != null ? `LLDP port ${c.lldp_local_port_number} · ` : "";
    return `<div><b>${noEsc(local + label)}</b>${peer ? ` · ${noEsc(peer)}` : ""}${endpoint ? ` · ${noEsc(endpoint)}` : ""}` +
      `<div class="muted">${noEsc([NO_TOPOLOGY_SOURCE[r.source], ...context].filter(Boolean).join(" · "))}</div></div>`;
  }).join("");
}

const NO_PLACEMENT = {
  manual: "You placed it",
  controller: "Reported by your Wi-Fi system",
  snmp: "Seen in a switch's MAC table",
  fortigate: "Reported by FortiGate",
  none: "Not known yet",
};

// Groups used when nothing reports which hub a device uses.
const NO_GROUPS = [
  { id: "media", label: "TV & media", icon: "mdi:television-classic", match: /television|speaker|soundbar|gamepad|nintendo|playstation|xbox|virtual-reality|apple|cast|music|movie|play/ },
  { id: "computers", label: "Computers & phones", icon: "mdi:laptop", match: /laptop|monitor|desktop|cellphone|tablet|watch|server|printer|nas|book/ },
  { id: "cameras", label: "Cameras & security", icon: "mdi:cctv", match: /cctv|camera|doorbell|smoke|alarm|lock|shield/ },
  { id: "home", label: "Smart home", icon: "mdi:home-automation", match: /chip|thermostat|robot|garage|light|bulb|power|socket|plug|home|fan|purifier|kettle|fridge|sprinkler|pool|ev-|car|bowl|cat|dog|weather|blind|switch/ },
];

function noGroupFor(icon) {
  const s = String(icon || "");
  for (const g of NO_GROUPS) if (g.match.test(s)) return g.id;
  return "other";
}

/** Builds the map's SVG markup for a model. Pure apart from reading cached icon paths, so the card, the share
 * image and the share video all draw the same map. Besides the markup it returns a plain description of what
 * was drawn (scene), which the share video paints on a canvas frame by frame. */
function netorbitDraw(model, cfg, opts) {
  cfg = cfg || {};
  opts = opts || {};
  const { hubs, devices, root } = model;
  const L = opts.layout === "balloon" ? netorbitBalloonLayout(model, { aspect: opts.aspect })
    : opts.layout === "tree" ? netorbitTreeLayout(model, { aspect: opts.aspect })
    : netorbitLayout(model, {});
  const pos = L.pos;
  const C = pos[root];
  const col = (s) => (s === "group" ? "#64748b" : (NO_STATUS[s] || NO_STATUS.unknown).color);
  const live = (s) => s === "online";
  // A line takes the color of its link speed where the switch reports one and the far end is answering; otherwise
  // the status color. Set speed_colors: false to always use the status color.
  const speeds = {};
  const lineColor = (n, s) => {
    const b = cfg.speed_colors !== false && live(s) ? noSpeed(n.port_speed) : null;
    if (!b) return col(s);
    speeds[b.label] = b;
    return b.color;
  };
  const fs = L.tree ? 11.5 : Math.max(9, Math.min(12.5, L.arc * 0.42));
  const maxChars = L.maxChars || (L.N > 60 ? 16 : 22);
  const edit = !!opts.edit;
  const scene = { C, links: [], nodes: [], hubLabels: [], devLabels: [] };

  const curve = (p, q, bend) => {
    const mx = (p.x + q.x) / 2, my = (p.y + q.y) / 2;
    const k = bend == null ? 0.18 : bend;
    const cx = mx + (C.x - mx) * k, cy = my + (C.y - my) * k;
    return `M${p.x.toFixed(1)},${p.y.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${q.x.toFixed(1)},${q.y.toFixed(1)}`;
  };
  // The internet sits just above the router: green when public DNS servers answer, red when they
  // don't but the router does, grey when NetOrbit can't tell.
  const inet = model.internet;
  if (inet) {
    // Straight up, unless a link from the router already runs there; then the nearest clear diagonal.
    const out = Object.values(hubs).filter((h) => h.key !== root && pos[h.key] && (hubs[h.parent] ? h.parent : root) === root)
      .map((h) => Math.atan2(pos[h.key].y - C.y, pos[h.key].x - C.x));
    const gap = (a) => Math.min(Math.PI, ...out.map((b) => Math.abs(Math.atan2(Math.sin(a - b), Math.cos(a - b)))));
    const clear = [-90, -125, -55].map((d) => (d * Math.PI) / 180).find((x) => gap(x) > 0.35);
    const a = clear === undefined ? -Math.PI / 2 : clear;
    pos.internet = { x: +(C.x + 62 * Math.cos(a)).toFixed(1), y: +(C.y + 62 * Math.sin(a)).toFixed(1) };
  }
  // No icon may cover another, in any layout: push apart anything that touches. The router stays put, hubs give
  // way less than devices.
  const discs = [];
  Object.values(hubs).forEach((h) => discs.push({ k: h.key, r: h.key === root ? 32 : h.kind === "group" ? 19 : 25, w: h.key === root ? 0 : 3 }));
  devices.forEach((d) => discs.push({ k: d.key, r: 15, w: 1 }));
  if (inet) discs.push({ k: "internet", r: 16, w: 2 });
  netorbitSeparate(pos, discs, 6, L.balloon || L.tree ? null : C);

  let links = "";
  const link = (k, cls, d, color) => {
    links += `<path class="lk ${cls}" data-k="${noEsc(k)}" d="${d}" stroke="${color}"/>`;
    scene.links.push({ k, cls, d, color });
  };
  const f1 = (v) => v.toFixed(1);
  // Tree lines: square elbows, between levels for hubs and along a bus and a gutter for devices.
  const elbowHub = (p, q, rp, rq) => `M${f1(p.x)},${f1(p.y + rp)} V${f1(q.elbow)} H${f1(q.x)} V${f1(q.y - rq)}`;
  const elbowDev = (p, q) => `M${f1(p.x)},${f1(p.y)} V${f1(q.bus.y)} H${f1(q.bus.gutter)} V${f1(q.y)} H${f1(q.x - 15)}`;
  const hubR = (k) => (k === root ? 32 : hubs[k] && hubs[k].kind === "group" ? 19 : 25);
  Object.values(hubs).forEach((h) => {
    if (h.key === root || !pos[h.key]) return;
    const p = pos[hubs[h.parent] ? h.parent : root];
    // The way back up from a branch is grey and dashed, whatever the state of the hub above.
    const s = h.kind === "newhub" ? "new" : h.kind === "uphub" ? "group" : h.status;
    const faint = h.kind === "group" ? "faint" : "strong";
    const pk = hubs[h.parent] ? h.parent : root;
    const d = L.tree && pos[h.key].elbow != null ? elbowHub(p, pos[h.key], hubR(pk), hubR(h.key)) : curve(p, pos[h.key], 0);
    link(h.key, `${faint} ${live(s) ? "live" : ""} ${h.kind === "newhub" || h.kind === "uphub" ? "dashed" : ""}`, d, h.kind === "hub" ? lineColor(h, s) : col(s));
  });
  if (inet) {
    link("internet", `strong ${live(inet.status) ? "live" : ""} ${inet.status === "unknown" ? "dashed" : ""}`, `M${C.x},${C.y} L${pos.internet.x},${pos.internet.y}`, col(inet.status));
  }
  devices.forEach((d) => {
    const p = pos[d.key];
    if (!p || !pos[p.hub]) return;
    // In the balloon layout a device's link is a straight spoke from its own hub.
    const path = L.tree && p.bus ? elbowDev(pos[p.hub], p) : curve(pos[p.hub], p, L.balloon ? 0 : undefined);
    link(d.key, `${live(d.status) ? "live" : ""} ${d.kind === "new" ? "dashed" : ""} ${d.suggested ? "sug" : ""}`, path, d.suggested ? NO_SUGGEST.color : lineColor(d, d.status));
  });

  // Icons are drawn as SVG paths, not <ha-icon> in a <foreignObject>: WebKit (Safari, the iOS/iPadOS companion
  // app) ignores the SVG's viewBox scaling for positioned elements inside a foreignObject, and ha-svg-icon is
  // position:relative, so every icon was drawn away from its circle. The path data comes from hidden <ha-icon>
  // elements outside the SVG (_resolveIcons).
  const iconFO = (p, r, icon, color) => {
    const size = r * 1.05;
    const d = NO_ICON_PATHS.get(icon);
    return `<g class="ic" data-icon="${noEsc(icon)}" transform="translate(${(p.x - size / 2).toFixed(1)} ${(p.y - size / 2).toFixed(1)}) scale(${(size / 24).toFixed(4)})" fill="${color}" pointer-events="none"><path d="${d ? noEsc(d) : ""}"/></g>`;
  };

  let gfx = "";
  let labels = "";
  // Text boxes of hub labels placed so far; on the radial map the router's label always sits right below it. In the
  // balloon layout the middle hub has devices round it, so its label picks a side like any other hub's.
  const rootBelow = !L.balloon && !L.tree;
  const placedLabels = rootBelow ? [{ x0: C.x - 45, y0: C.y + 32 + 5, x1: C.x + 45, y1: C.y + 32 + 30 }] : [];
  // There the Internet node and its label (to its right) count as taken too, so the router's label goes elsewhere.
  if (!rootBelow && pos.internet) placedLabels.push({ x0: pos.internet.x - 20, y0: pos.internet.y - 20, x1: pos.internet.x + 100, y1: pos.internet.y + 14 });
  Object.values(hubs).forEach((h) => {
    const p = pos[h.key];
    if (!p) return;
    const isRoot = h.key === root;
    const isNew = h.kind === "newhub";
    const isGroup = h.kind === "group";
    const isUp = h.kind === "uphub";
    const r = isRoot ? 32 : isGroup ? 19 : 25;
    const c = col(isNew ? "new" : isUp ? "group" : h.status);
    let sub = isNew
      ? `${devices.filter((d) => d.kind === "new").length} waiting`
      : isUp ? "Up a level"
      : isGroup ? `${h.count} devices`
      : (cfg.show_ip && h.ip) ? h.ip : (NO_HUB_TYPE[h.hub_type] || "");
    if (String(sub).toLowerCase() === String(h.label).toLowerCase()) sub = "";
    // Label below, above, right or left: the first side whose text box doesn't touch another
    // label, a hub or a nearby device. Otherwise the side that overlaps least.
    const shown = noTrunc(h.label, 26);
    const w = Math.max(String(shown).length * (isGroup ? 7.4 : 8.6), String(sub).length * 6.8) + 10;
    const hgt = sub ? 38 : 22;
    const box = (s) => {
      const x0 = s.anchor === "middle" ? s.x - w / 2 : s.anchor === "start" ? s.x : s.x - w;
      return { x0, y0: s.y1 - 16, x1: x0 + w, y1: s.y1 - 16 + hgt };
    };
    const overlap = (a, b) => Math.max(0, Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)) * Math.max(0, Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0));
    const square = (q, rr) => ({ x0: q.x - rr, y0: q.y - rr, x1: q.x + rr, y1: q.y + rr });
    const discs = Object.values(hubs).filter((o) => o.key !== h.key && pos[o.key])
      .map((o) => square(pos[o.key], (o.key === root ? 32 : o.kind === "group" ? 19 : 25) + 6));
    const near = devices.map((d) => pos[d.key]).filter((q) => q && Math.abs(q.x - p.x) < 220 && Math.abs(q.y - p.y) < 120).map((q) => square(q, 19));
    // In the balloon layout device labels run out from right beside the hub, so they count too.
    if (L.balloon) {
      devices.forEach((d) => {
        const q = pos[d.key];
        if (!q || q.ox == null) return;
        const len = noTrunc(d.label, maxChars).length * fs * 0.56;
        for (let t = q.r + 24; t < q.r + 24 + len; t += 12) {
          const lx = q.ox + t * Math.cos(q.a), ly = q.oy + t * Math.sin(q.a);
          if (Math.abs(lx - p.x) < 220 && Math.abs(ly - p.y) < 120) near.push(square({ x: lx, y: ly }, 7));
        }
      });
    }
    const cost = (s) => {
      const b = box(s);
      return placedLabels.reduce((n, o) => n + 4 * overlap(b, o), 0)
        + discs.reduce((n, o) => n + 3 * overlap(b, o), 0)
        + near.reduce((n, o) => n + overlap(b, o), 0);
    };
    const sides = [
      { side: "below", x: p.x, y1: p.y + r + 21, anchor: "middle" },
      { side: "above", x: p.x, y1: p.y - r - 27, anchor: "middle" },
      { side: "right", x: p.x + r + 10, y1: p.y - 2, anchor: "start" },
      { side: "left", x: p.x - r - 10, y1: p.y - 2, anchor: "end" },
    ];
    if (L.tree) {
      // Devices hang below and the line from the parent comes in from above: right, then left.
      const order = { right: 0, left: 1, above: 2, below: 3 };
      sides.sort((s, t) => order[s.side] - order[t.side]);
    } else if (L.balloon) {
      // Try the side facing the parent first: devices leave a gap there, and only the link to the parent crosses it.
      const back = p.a + Math.PI;
      const dir = { below: Math.PI / 2, above: -Math.PI / 2, right: 0, left: Math.PI };
      sides.sort((s, t) => Math.cos(dir[t.side] - back) - Math.cos(dir[s.side] - back));
    } else if (!(isRoot || p.y >= C.y - 4)) sides.unshift(sides.splice(1, 1)[0]);
    const fixed = isRoot && rootBelow;
    const pick = fixed ? sides[0] : (sides.find((s) => cost(s) === 0) || sides.reduce((a, s) => (cost(s) < cost(a) ? s : a)));
    if (!fixed) placedLabels.push(box(pick));
    const ly1 = pick.y1;
    const ly2 = ly1 + 16;
    const lx = pick.x;
    const anchor = pick.anchor;
    const target = edit && h.kind === "hub" ? "target" : "";
    gfx += `<g class="node hub ${isGroup ? "group" : ""} ${isUp ? "up" : ""} ${target}" data-key="${noEsc(h.key)}">` +
      (isGroup || isUp ? "" : `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${r + 9}" class="halo" fill="${c}"/>`) +
      `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${r}" class="disc ${isNew || isGroup || isUp ? "dashed" : ""} ${(h.status === "stale" || h.status === "offline") && !isUp ? "pulse" : ""}" stroke="${c}"/>` +
      iconFO(p, r, h.icon, c) + `</g>`;
    scene.nodes.push({ k: h.key, x: p.x, y: p.y, r, color: c, icon: h.icon, hub: true, root: isRoot, halo: !isGroup && !isUp, dashed: isNew || isGroup || isUp });
    // Hub labels go in their own layer, drawn after devices so nothing covers them.
    labels += `<g class="hlabels" data-k="${noEsc(h.key)}" pointer-events="none">` +
      `<text x="${lx.toFixed(1)}" y="${ly1.toFixed(1)}" class="hlab ${isGroup || isUp ? "glab" : ""}" style="text-anchor:${anchor}">${noEsc(shown)}</text>` +
      (sub ? `<text x="${lx.toFixed(1)}" y="${ly2.toFixed(1)}" class="hsub" style="text-anchor:${anchor}">${noEsc(sub)}</text>` : "") +
      `</g>`;
    scene.hubLabels.push({ k: h.key, x: lx, y: ly1, y2: ly2, text: shown, sub, anchor, group: isGroup });
  });

  devices.forEach((d) => {
    const p = pos[d.key];
    if (!p) return;
    const c = d.suggested ? NO_SUGGEST.color : col(d.status);
    const deg = (p.a * 180) / Math.PI;
    const nd = ((deg % 360) + 360) % 360;
    const flip = nd > 90 && nd < 270;
    // Labels point away from the centre of the device's ring: the router, or in the balloon layout its own hub.
    const tr = p.r + 24;
    const ox = p.ox != null ? p.ox : C.x, oy = p.oy != null ? p.oy : C.y;
    // In the tree a label sits flat, centred under its device.
    const tx = L.tree ? p.x : ox + tr * Math.cos(p.a), ty = L.tree ? p.y + 28 : oy + tr * Math.sin(p.a);
    const rot = L.tree ? 0 : flip ? deg + 180 : deg;
    const anchor = L.tree ? "middle" : flip ? "end" : "start";
    const pinned = edit && d.placement === "manual";
    const text = noTrunc(d.label, maxChars);
    gfx += `<g class="node dev ${d.status} ${d.sleepy ? "sleepy" : ""} ${d.pending ? "pending" : ""} ${pinned ? "pinned" : ""} ${edit && d.kind === "device" ? "draggable" : ""}" data-key="${noEsc(d.key)}">` +
      (d.pending ? `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="21" class="pendring"/>` : "") +
      (live(d.status) ? `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="21" class="halo" fill="${c}"/>` : "") +
      (d.suggested ? `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="21" class="sugring"/>` : "") +
      `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="15" class="disc ${d.status === "stale" || d.status === "offline" ? "pulse" : ""} ${d.kind === "new" ? "dashed" : ""}" stroke="${c}"/>` +
      iconFO(p, 15, d.icon, c) +
      (d.sleepy ? `<circle cx="${(p.x + 11).toFixed(1)}" cy="${(p.y - 11).toFixed(1)}" r="5" class="zz"/>` : "") +
      // Pinned by hand (edit mode): blue fill, the outline keeps its status color, plus a pin badge.
      (pinned ? `<g class="pin" pointer-events="none"><circle cx="${(p.x - 13).toFixed(1)}" cy="${(p.y - 13).toFixed(1)}" r="8.5"/>` +
        `<path d="${NO_PIN_PATH}" transform="translate(${(p.x - 19).toFixed(1)} ${(p.y - 19).toFixed(1)}) scale(0.5) rotate(30 12 12)"/></g>` : "") +
      `<text x="${tx.toFixed(1)}" y="${ty.toFixed(1)}" transform="rotate(${rot.toFixed(1)} ${tx.toFixed(1)} ${ty.toFixed(1)})" text-anchor="${anchor}" dominant-baseline="middle" class="dlab" style="font-size:${fs.toFixed(1)}px${d.suggested ? `;fill:${NO_SUGGEST.light}` : ""}">${noEsc(text)}</text></g>`;
    scene.nodes.push({ k: d.key, x: p.x, y: p.y, r: 15, color: c, icon: d.icon, halo: live(d.status), dashed: d.kind === "new", sleepy: d.sleepy });
    scene.devLabels.push({ k: d.key, x: tx, y: ty, rot, anchor, size: fs, text,
      color: d.suggested ? NO_SUGGEST.light : ({ recent: "#fde68a", stale: "#fecaca", offline: "#fed7aa", gone: "#fecaca", new: "#e9d5ff" }[d.status] || "#cbd5e1") });
  });

  if (inet) {
    const ip = pos.internet, c = col(inet.status);
    gfx += `<g class="node inet ${inet.status}" data-key="internet">` +
      (live(inet.status) ? `<circle cx="${ip.x}" cy="${ip.y}" r="21" class="halo" fill="${c}"/>` : "") +
      `<circle cx="${ip.x}" cy="${ip.y}" r="16" class="disc ${inet.status === "stale" ? "pulse" : ""}" stroke="${c}"/>` +
      iconFO(ip, 16, "mdi:web", c) + `</g>`;
    const text = inet.status === "stale" ? "Internet down" : "Internet";
    labels += `<g class="hlabels" data-k="internet" pointer-events="none"><text x="${ip.x + 24}" y="${ip.y + 5}" class="hlab ilab" style="text-anchor:start${inet.status === "stale" ? `;fill:${c}` : ""}">${text}</text></g>`;
    scene.nodes.push({ k: "internet", x: ip.x, y: ip.y, r: 16, color: c, icon: "mdi:web", halo: live(inet.status) });
    scene.hubLabels.push({ k: "internet", x: ip.x + 24, y: ip.y + 5, text, anchor: "start", inet: true, color: inet.status === "stale" ? c : null });
  }

  const counts = { online: 0, recent: 0, stale: 0, offline: 0, gone: 0, new: 0 };
  devices.forEach((d) => {
    if (d.kind === "more") { d.members.forEach((m) => { if (counts[m.status] !== undefined) counts[m.status]++; }); return; }
    if (counts[d.status] !== undefined && !String(d.key).startsWith("sug:")) counts[d.status]++;
  });
  // Speed buckets drawn, fastest first, for the legend.
  const speedList = NO_SPEEDS.filter((b) => speeds[b.label]);
  return { L, pos, C, links, gfx, labels, counts, scene, view: L.view || null, speeds: speedList };
}

// ------------------------------------------------------------------ scanning

const NO_SCAN_PHASE = {
  starting: "Getting ready",
  ping: "Pinging every address",
  arp: "Reading the router's address table",
  names: "Asking devices their names",
  snmp: "Reading switch forwarding tables",
  layout: "Working out the layout",
};

/** What the card shows for a network scan, from the summary sensor's attributes: "takeover" while the very first
 * scan on an install is running, "chip" for a later scan, "none" otherwise (and for older versions without these).
 * A first scan that is not running (it failed or has not started) never hides the map. */
function netorbitScanMode(attrs) {
  const a = attrs || {};
  if (a.first_scan_done === false && a.scanning === true) return "takeover";
  if (a.scanning === true) return "chip";
  return "none";
}

/** The words and numbers on the first-scan pill. */
function netorbitScanText(attrs) {
  const a = attrs || {};
  const found = Math.max(0, Math.round(Number(a.found) || 0));
  const pct = Math.max(0, Math.min(100, Math.round(Number(a.scan_progress) || 0)));
  return { found, pct, phase: NO_SCAN_PHASE[a.scan_phase] || NO_SCAN_PHASE.starting, line: `Scanning your network... found ${found} device${found === 1 ? "" : "s"}` };
}

const NO_BLUE = "#60a5fa";
// The radar used while scanning and in the reveal: dotted range rings, pulse rings and a sweeping beam.
// jsBeam: the beam and pulses are moved by script (the reveal), not by CSS animations.
function noRadarSvg(C, jsBeam) {
  const R = 420;
  const rad = (d) => ((d - 90) * Math.PI) / 180;
  let wedges = "";
  const N = 18, SPAN = 70;
  for (let i = 0; i < N; i++) {
    const a0 = (-i - 1) * (SPAN / N), a1 = -i * (SPAN / N);
    wedges += `<path d="M${C.x},${C.y} L${(C.x + R * Math.cos(rad(a0))).toFixed(1)},${(C.y + R * Math.sin(rad(a0))).toFixed(1)} A${R},${R} 0 0 1 ${(C.x + R * Math.cos(rad(a1))).toFixed(1)},${(C.y + R * Math.sin(rad(a1))).toFixed(1)} Z" fill="url(#nofade)" opacity="${(0.42 * (1 - i / N)).toFixed(3)}"/>`;
  }
  return `<g class="radar ${jsBeam ? "js" : ""}" pointer-events="none">` +
    `<defs><radialGradient id="nofade" cx="${C.x}" cy="${C.y}" r="${R}" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="${NO_BLUE}" stop-opacity=".55"/><stop offset="1" stop-color="${NO_BLUE}" stop-opacity="0"/></radialGradient></defs>` +
    [130, 250, 370].map((r) => `<circle class="st" cx="${C.x}" cy="${C.y}" r="${r}"/>`).join("") +
    [1, 2, 3].map((i) => `<circle class="pr p${i}" cx="${C.x}" cy="${C.y}" r="380"/>`).join("") +
    // The see-through full circle keeps the group's box centered on the router, so it turns around it.
    `<g class="beam"><circle cx="${C.x}" cy="${C.y}" r="${R}" fill="none" stroke="none"/>${wedges}` +
    `<line x1="${C.x}" y1="${C.y}" x2="${C.x}" y2="${C.y - R}" stroke="#bfdbfe" stroke-width="2" opacity=".7" stroke-linecap="round"/></g></g>`;
}

const NO_RADAR_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.5" fill="none" stroke="${NO_BLUE}" stroke-width="1.6" opacity=".55"/>` +
  `<circle cx="12" cy="12" r="5" fill="none" stroke="${NO_BLUE}" stroke-width="1.4" opacity=".4"/><g class="rb"><circle cx="12" cy="12" r="9.5" fill="none"/><path d="M12 12 L12 2.5 A9.5 9.5 0 0 1 20.2 7.2 Z" fill="${NO_BLUE}" opacity=".55"/>` +
  `<line x1="12" y1="12" x2="12" y2="2.5" stroke="#bfdbfe" stroke-width="1.6"/></g><circle cx="12" cy="12" r="1.8" fill="#bfdbfe"/></svg>`;

// The share video: frames per second, seconds the opening frame is held before the animation moves, and seconds the
// finished map is held at the end.
const NO_REC = { fps: 30, lead: 0.25, tail: 0.8 };
// The reveal after the first scan, in seconds: the beam turns once and each node pops in as it passes, links
// draw in, then labels fade in and the normal header comes back.
const NO_REVEAL = { start: 0.12, turn: 2.05, labels: 2.6, header: 3.3, end: 4 };

function noClamp(x) { return Math.max(0, Math.min(1, x)); }
function noEase(x) { return 1 - Math.pow(1 - noClamp(x), 3); }

/** Angle of a point around the router, 0 at 12 o'clock, growing clockwise, in [0, 2π). */
function noBeamAngle(C, p) {
  const a = Math.atan2(p.y - C.y, p.x - C.x) + Math.PI / 2;
  return ((a % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI);
}

/** Where the beam points at time t of the reveal, in degrees. Keeps turning at the same speed before 0. */
function noBeamDeg(t) {
  return ((((t - NO_REVEAL.start) / NO_REVEAL.turn) * 360) % 360 + 360) % 360;
}

/** State at time t of the reveal of a node at beam angle a: scale s, opacity o and how much of its link is drawn. */
function netorbitRevealNode(t, a, reduced) {
  const at = NO_REVEAL.start + (a / (2 * Math.PI)) * NO_REVEAL.turn;
  const since = (t - at) / 0.35;
  if (since <= 0) return { s: reduced ? 1 : 0, o: 0, draw: 0, at };
  if (reduced) return { s: 1, o: noClamp(since / 1.5), draw: 1, at };
  const k = noEase(since);
  const s = since >= 1 ? 1 : 0.35 + 0.65 * k + 0.18 * Math.sin(Math.PI * noClamp(since));
  return { s, o: noClamp(since * 1.6), draw: noEase((t - at) / 0.45), at };
}

/** Opacity of labels, radar and the result pill at time t of the reveal. */
function netorbitRevealGlobal(t) {
  return {
    labels: noClamp((t - NO_REVEAL.labels) / 0.5),
    radar: 1 - noClamp((t - NO_REVEAL.start - NO_REVEAL.turn) / 0.5),
    pill: 1 - noClamp((t - NO_REVEAL.header - 0.2) / 0.4),
    header: t >= NO_REVEAL.header,
  };
}

/** The first part (fraction f) of a link drawn as "M x,y L x,y" or "M x,y Q cx,cy x,y". */
function noPartialPath(d, f) {
  if (f >= 1) return d;
  const n = (String(d).match(/-?\d+(\.\d+)?/g) || []).map(Number);
  const lerp = (a, b) => a + (b - a) * f;
  const fx = (v) => v.toFixed(1);
  if (n.length === 6) {
    const ax = lerp(n[0], n[2]), ay = lerp(n[1], n[3]);
    const bx = lerp(n[2], n[4]), by = lerp(n[3], n[5]);
    return `M${fx(n[0])},${fx(n[1])} Q${fx(ax)},${fx(ay)} ${fx(ax + (bx - ax) * f)},${fx(ay + (by - ay) * f)}`;
  }
  if (n.length === 4) return `M${fx(n[0])},${fx(n[1])} L${fx(lerp(n[0], n[2]))},${fx(lerp(n[1], n[3]))}`;
  return d;
}

function noReducedMotion() {
  try { return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches); } catch (e) { return false; }
}

// ------------------------------------------------------------------ sharing

// Generic names for shared maps, from the device's icon. First match wins.
const NO_SHARE_TYPES = [
  [/television-play|cast/, "Streamer"], [/cctv|doorbell|camera|webcam/, "Camera"], [/television|tv/, "TV"], [/soundbar/, "Soundbar"],
  [/speaker/, "Speaker"], [/gamepad|playstation|xbox|nintendo|controller/, "Console"], [/virtual-reality/, "VR headset"],
  [/thermostat/, "Thermostat"], [/laptop/, "Laptop"], [/monitor|desktop/, "Computer"], [/tablet|book-open/, "Tablet"],
  [/cellphone|phone/, "Phone"], [/watch/, "Watch"], [/printer/, "Printer"], [/server|nas/, "Storage"], [/home-assistant/, "Home Assistant"],
  [/power-socket|plug/, "Plug"], [/lightbulb|lamp|light/, "Light"], [/air-purifier|fan/, "Air purifier"], [/garage/, "Door opener"],
  [/fridge/, "Sensor"], [/sprinkler/, "Sprinkler"], [/robot/, "Vacuum"], [/^mdi:home/, "Smart home hub"], [/weather/, "Weather station"],
  [/smoke|alarm|bell-ring/, "Alarm"], [/chip|esp/, "Smart device"], [/access-point|router|switch/, "Network device"],
];

function noShareType(icon) {
  const s = String(icon || "");
  for (const [re, name] of NO_SHARE_TYPES) if (re.test(s)) return name;
  return "Device";
}

// Anything that looks like an IPv4 or IPv6 address or a MAC address, whole or in part. Word boundaries (\b) do not
// work here because "_" counts as a word character ("Cam_192.0.2.7"), so a match must sit between characters that
// are not letters or digits. The forms:
//   192.0.2.7                       IPv4
//   00:00:5e:00:53:01, 00-00-5e-00  MAC with separators, whole or partial (two or more pairs)
//   00005e005301, 0000.5e00.5301    MAC with no separators, and the dotted Cisco form
//   ESP_A1B2C3, cam-0a1b2c, Plug 00ff12   six hex characters after a separator, with at least one digit
//   2001:db8::1, fe80::, ::1, 2001:db8:0:0   IPv6 (a "::" next to hex, or four or more groups)
// Words made only of the letters a to f (Facade, Decade, Deadbeef) are left alone, since the six character rule
// needs a digit. A six digit number after a separator ("Room 100200") does count. A false hit only costs a
// generic label.
const NO_ADDRESS_RE = new RegExp(
  "(?:^|[^0-9a-z])(?:" +
  "\\d{1,3}(?:\\.\\d{1,3}){3}" +
  "|[0-9a-f]{2}(?:[:-][0-9a-f]{2})+" +
  "|[0-9a-f]{12}" +
  "|[0-9a-f]{4}(?:\\.[0-9a-f]{4}){2}" +
  "|[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*::(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*)?" +
  "|::[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*" +
  "|(?:[0-9a-f]{1,4}:){3,}[0-9a-f]{1,4}" +
  ")(?:[^0-9a-z]|$)" +
  "|[ _:.-](?=[0-9a-f]{0,5}\\d)[0-9a-f]{6}(?:[^0-9a-z]|$)",
  "i"
);

/** A copy of a map model that is safe to share: only what the drawing needs, with new keys, no addresses,
 * hostnames, makers or entity ids, and without devices waiting to be added or suggested hubs. With hideNames
 * (the default) devices are called by type and number ("TV 1", "Camera 2", numbered by hub, then by name) and
 * hubs by their type only. Exported for tests. */
function shareModel(model, opts) {
  const hide = !opts || opts.hideNames !== false;
  const src = model.hubs || {};
  const root = model.root;
  const byLabel = (a, b) => String(a.label).localeCompare(String(b.label)) || String(a.key).localeCompare(String(b.key));
  const real = Object.values(src).filter((h) => h.kind !== "newhub");
  const others = real.filter((h) => h.key !== root).sort(byLabel);
  // Positions on the map follow the card's order (by real name), kept as a bare rank so no name comes along.
  const rank = (list) => {
    const out = {};
    list.slice().sort(byLabel).forEach((n, i) => (out[n.key] = String(i).padStart(5, "0")));
    return out;
  };
  const hubRank = rank(others);
  const keyOf = {};
  if (src[root]) keyOf[root] = "h0";
  others.forEach((h, i) => (keyOf[h.key] = (h.kind === "group" ? "g" : "h") + (i + 1)));
  const safe = (s, fallback) => (NO_ADDRESS_RE.test(String(s || "")) || !String(s || "").trim() ? fallback : String(s));
  const hubType = (h) => ({ gateway: "Configured gateway", firewall: "Firewall" }[h.topology_role]
    || (h.hub_type && h.hub_type !== "other" && NO_HUB_TYPE[h.hub_type]) || "Hub");

  const hubs = {};
  (src[root] ? [src[root]] : []).concat(others).forEach((h) => {
    const key = keyOf[h.key];
    const parent = h.key === root ? null : (keyOf[h.parent] || "h0");
    const label = h.kind === "group" ? h.label : hide ? hubType(h) : safe(h.label, hubType(h));
    hubs[key] = { key, label, sort: hubRank[h.key], kind: h.kind, parent, link: parent, status: h.status, icon: h.icon, hub_type: NO_HUB_TYPE[h.hub_type] ? h.hub_type : undefined, port_speed: h.port_speed || null };
    if (h.kind === "group") hubs[key].count = 0;
  });

  const hubName = (k) => (src[k] ? String(src[k].label) : "");
  const kept = (model.devices || []).filter((d) => d.kind !== "new" && !d.suggested && src[d.link] && src[d.link].kind !== "newhub")
    .slice().sort((a, b) => hubName(a.link).localeCompare(hubName(b.link)) || byLabel(a, b));
  const devRank = rank(kept);
  const seen = {};
  const devices = kept.map((d, i) => {
    const key = "d" + (i + 1);
    const link = keyOf[d.link] || "h0";
    if (hubs[link] && hubs[link].kind === "group") hubs[link].count++;
    if (d.kind === "more") {
      const members = (d.members || []).map((m) => ({ status: m.status }));
      return { key, kind: "more", label: `+${members.length} more`, sort: devRank[d.key], link, parent: link, status: d.status, icon: d.icon, members };
    }
    const type = noShareType(d.icon);
    seen[type] = (seen[type] || 0) + 1;
    const generic = `${type} ${seen[type]}`;
    return { key, kind: "device", label: hide ? generic : safe(d.label, generic), sort: devRank[d.key], link, parent: link, status: d.status, icon: d.icon, sleepy: !!d.sleepy, port_speed: d.port_speed || null };
  });
  const internet = model.internet ? { key: "internet", kind: "internet", label: "Internet", status: model.internet.status } : null;
  return { hubs, devices, root: src[root] ? "h0" : null, summary: null, internet, suggestions: {}, title: hide ? "My home network" : null, sig: "", labels: model.labels || null };
}

// Styles for the standalone share image (the card's own stylesheet doesn't come along).
const NO_SHARE_CSS = `.ring{fill:none;stroke:rgba(148,163,184,.07);stroke-width:1}.lk{fill:none;stroke-width:1.4;opacity:.45}.lk.strong{stroke-width:2.6;opacity:.75}` +
  `.lk.faint{stroke-width:1.2;opacity:.25;stroke-dasharray:2 5}.lk.dashed{stroke-dasharray:3 6}.lk.live{opacity:.8}.disc{fill:#0f172a;stroke-width:2.2}` +
  `.disc.dashed{stroke-dasharray:4 4}.halo{opacity:.13;filter:url(#noblur)}.hlab{fill:#f1f5f9;font-size:15px;font-weight:600;text-anchor:middle;paint-order:stroke;stroke:#0b1220;stroke-width:4px}` +
  `.hlab.glab{fill:#cbd5e1;font-size:13px;font-weight:500}.hlab.ilab{font-size:13px}.hsub{fill:#94a3b8;font-size:12px;text-anchor:middle;paint-order:stroke;stroke:#0b1220;stroke-width:4px}` +
  `.dlab{fill:#cbd5e1}.dev.recent .dlab{fill:#fde68a}.dev.stale .dlab{fill:#fecaca}.dev.offline .dlab{fill:#fed7aa}.dev.gone .dlab{fill:#fecaca}.dev.sleepy:not(.online){opacity:.7}.zz{fill:#a78bfa;stroke:#0f172a;stroke-width:1.5}`;
const NO_SHARE_FONT = "Roboto, 'Helvetica Neue', Arial, system-ui, sans-serif";
// Size of the share image and video frame in map units: a header band, the map (1140 x 1090) and a footer line.
const NO_SHARE = { w: 1140, h: 1220, mapY: 80 };

/** The share image and video frame for a drawn map: width and height (W, H), where the map goes (mapY, mapH) and
 * how map units scale into it (view, s). The radial map gives the fixed 1140 x 1220 frame; a balloon map, which is
 * usually wider, gets a frame of its own shape, up to 1600 wide. */
function noShareFrame(D) {
  const v = (D && D.view) || { x: -70, y: -40, w: 1140, h: 1090 };
  const W = D && D.view ? Math.round(Math.min(1600, Math.max(NO_SHARE.w, v.w))) : NO_SHARE.w;
  const s = W / v.w;
  const mapH = Math.round(v.h * s);
  return { W, H: NO_SHARE.mapY + mapH + 50, mapY: NO_SHARE.mapY, mapH, view: v, s, radial: !(D && D.view) };
}

function noShareCounts(smodel) {
  const counts = { online: 0, recent: 0, stale: 0, offline: 0, gone: 0 };
  smodel.devices.forEach((d) => {
    (d.kind === "more" ? d.members : [d]).forEach((m) => { if (counts[m.status] !== undefined) counts[m.status]++; });
  });
  return counts;
}

/** The status chips on a shared image or video, worst first: offline colors when the map uses them. */
function noShareChips(counts) {
  return counts.offline || counts.gone ? ["gone", "offline", "online"] : ["stale", "recent", "online"];
}

/** A status's name: the map's own (which knows its offline time) or the default. */
function noStatusLabel(k, labels) {
  return (labels && labels[k]) || (NO_STATUS[k] || NO_STATUS.unknown).label;
}

/** The share image as a standalone SVG document, built from a shareModel, in the layout on show (radial unless
 * `layout` is "balloon"). */
function netorbitShareSvg(smodel, title, layout) {
  const D = netorbitDraw(smodel, { show_ip: false }, { layout, aspect: 1.4 });
  const F = noShareFrame(D);
  const W = F.W, H = F.H, v = F.view;
  const counts = noShareCounts(smodel);
  let chips = "";
  let x = W - 24;
  noShareChips(counts).forEach((k) => {
    const text = `${counts[k]} ${noStatusLabel(k, smodel.labels)}`;
    const w = Math.round(text.length * 8.3 + 38);
    x -= w;
    chips += `<rect x="${x}" y="22" width="${w}" height="34" rx="17" fill="rgba(148,163,184,.08)" stroke="rgba(148,163,184,.18)"/>` +
      `<circle cx="${x + 18}" cy="39" r="4.5" fill="${NO_STATUS[k].color}"/><text x="${x + 30}" y="44.5" font-size="15" fill="#cbd5e1">${noEsc(text)}</text>`;
    x -= 10;
  });
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" font-family="${NO_SHARE_FONT}">` +
    `<defs><radialGradient id="nobg" cx="50%" cy="48%" r="70%"><stop offset="0" stop-color="#13213a"/><stop offset=".55" stop-color="#0b1220"/><stop offset="1" stop-color="#070b14"/></radialGradient>` +
    `<filter id="noblur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="6"/></filter><style>${NO_SHARE_CSS}</style></defs>` +
    `<rect width="${W}" height="${H}" fill="url(#nobg)"/>` +
    `<path d="${NO_ORBIT_PATH}" fill="${NO_BLUE}" transform="translate(26 22) scale(1.4)"/>` +
    `<text x="70" y="49" font-size="26" font-weight="600" fill="#f1f5f9">${noEsc(noTrunc(title, 40))}</text>${chips}` +
    `<svg x="0" y="${F.mapY}" width="${W}" height="${F.mapH}" viewBox="${v.x} ${v.y} ${v.w} ${v.h}">` +
    `${F.radial ? `<circle class="ring" cx="${D.C.x}" cy="${D.C.y}" r="370"/>` : ""}${D.links}${D.gfx}${D.labels}</svg>` +
    `<path d="${NO_ORBIT_PATH}" fill="${NO_BLUE}" transform="translate(${W - 196} ${H - 34}) scale(0.75)"/>` +
    `<text x="${W - 22}" y="${H - 20}" font-size="15" fill="#94a3b8" text-anchor="end">made with NetOrbit</text></svg>`;
}

/** Paints one frame of the share video on a 2D canvas context, scaled to the canvas width: the first scan (t < 0)
 * and then the reveal (t from 0 to NO_REVEAL.end and beyond). Everything is computed here, with no CSS
 * animation, so recording doesn't depend on the page. */
function netorbitPaintFrame(ctx, scene, t, o) {
  const F = o.frame || noShareFrame(null);
  const W = F.W, H = F.H;
  const k = ctx.canvas.width / W;
  const C = scene.C;
  const g = netorbitRevealGlobal(t);
  ctx.setTransform(k, 0, 0, k, 0, 0);
  ctx.globalAlpha = 1;
  const bg = ctx.createRadialGradient(W / 2, H * 0.48, 0, W / 2, H * 0.48, W * 0.8);
  bg.addColorStop(0, "#13213a"); bg.addColorStop(0.55, "#0b1220"); bg.addColorStop(1, "#070b14");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);
  const font = (size, weight) => `${weight || 400} ${size}px ${NO_SHARE_FONT}`;
  const icon = (d, x, y, size, color) => {
    if (!d) return;
    ctx.save();
    ctx.translate(x - size / 2, y - size / 2);
    ctx.scale(size / 24, size / 24);
    ctx.fillStyle = color;
    ctx.fill(new Path2D(d));
    ctx.restore();
  };
  const pill = (x, y, w, h, fill, stroke) => {
    const r = h / 2;
    ctx.beginPath();
    ctx.moveTo(x + r, y); ctx.lineTo(x + w - r, y); ctx.arc(x + w - r, y + r, r, -Math.PI / 2, Math.PI / 2);
    ctx.lineTo(x + r, y + h); ctx.arc(x + r, y + r, r, Math.PI / 2, (3 * Math.PI) / 2); ctx.closePath();
    ctx.fillStyle = fill; ctx.fill();
    if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = 1; ctx.stroke(); }
  };
  const scanning = t < 0;
  const devCount = scene.nodes.filter((n) => !n.hub && n.k !== "internet").length;

  // Header.
  icon(NO_ORBIT_PATH, 43, 39, 34, NO_BLUE);
  ctx.textBaseline = "alphabetic";
  ctx.textAlign = "left";
  ctx.font = font(26, 600);
  ctx.fillStyle = "#f1f5f9";
  ctx.fillText(noTrunc(o.title, 40), 70, 49);
  ctx.font = font(15);
  if (!g.header) {
    const text = scanning ? `Scanning ${Math.round(o.pct(t))}%` : "Done";
    const w = ctx.measureText(text).width + 50;
    pill(W - 24 - w, 22, w, 34, "rgba(37,99,235,.14)", "rgba(96,165,250,.45)");
    ctx.strokeStyle = NO_BLUE; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(W - 24 - w + 21, 39, 8, 0, Math.PI * 2); ctx.stroke();
    ctx.fillStyle = "#bfdbfe";
    ctx.fillText(text, W - 24 - w + 36, 44.5);
  } else {
    let x = W - 24;
    noShareChips(o.counts).forEach((s) => {
      const text = `${o.counts[s]} ${noStatusLabel(s, o.labels)}`;
      const w = ctx.measureText(text).width + 40;
      x -= w;
      pill(x, 22, w, 34, "rgba(148,163,184,.08)", "rgba(148,163,184,.18)");
      ctx.fillStyle = NO_STATUS[s].color;
      ctx.beginPath(); ctx.arc(x + 18, 39, 4.5, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "#cbd5e1";
      ctx.fillText(text, x + 30, 44.5);
      x -= 10;
    });
  }

  // Map, in its own coordinates.
  ctx.save();
  ctx.translate(-F.view.x * F.s, F.mapY - F.view.y * F.s);
  ctx.scale(F.s, F.s);
  // Radar.
  if (g.radar > 0) {
    ctx.globalAlpha = g.radar;
    ctx.strokeStyle = NO_BLUE;
    ctx.lineWidth = 1;
    ctx.setLineDash([2, 6]);
    [130, 250, 370].forEach((r) => { ctx.globalAlpha = g.radar * 0.16; ctx.beginPath(); ctx.arc(C.x, C.y, r, 0, Math.PI * 2); ctx.stroke(); });
    ctx.setLineDash([]);
    for (let i = 0; i < 3; i++) {
      const ph = ((t + 10) / 3 + i / 3) % 1;
      ctx.globalAlpha = g.radar * 0.45 * (1 - ph);
      ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(C.x, C.y, 38 + ph * 342, 0, Math.PI * 2); ctx.stroke();
    }
    const deg = noBeamDeg(t);
    const R = 420;
    for (let i = 0; i < 18; i++) {
      const a1 = ((deg - (i * 70) / 18 - 90) * Math.PI) / 180, a0 = a1 - ((70 / 18) * Math.PI) / 180;
      const gr = ctx.createRadialGradient(C.x, C.y, 0, C.x, C.y, R);
      gr.addColorStop(0, "rgba(96,165,250,.55)"); gr.addColorStop(1, "rgba(96,165,250,0)");
      ctx.globalAlpha = g.radar * 0.42 * (1 - i / 18);
      ctx.fillStyle = gr;
      ctx.beginPath(); ctx.moveTo(C.x, C.y); ctx.arc(C.x, C.y, R, a0, a1); ctx.closePath(); ctx.fill();
    }
    const ab = ((deg - 90) * Math.PI) / 180;
    ctx.globalAlpha = g.radar * 0.7;
    ctx.strokeStyle = "#bfdbfe"; ctx.lineWidth = 2; ctx.lineCap = "round";
    ctx.beginPath(); ctx.moveTo(C.x, C.y); ctx.lineTo(C.x + R * Math.cos(ab), C.y + R * Math.sin(ab)); ctx.stroke();
    ctx.lineCap = "butt";
  }
  ctx.globalAlpha = 1;
  if (F.radial) {
    ctx.strokeStyle = "rgba(148,163,184,.07)"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(C.x, C.y, 370, 0, Math.PI * 2); ctx.stroke();
  }

  const state = {};
  scene.nodes.forEach((n) => {
    state[n.k] = n.root ? { s: 1, o: 1, draw: 1 } : scanning ? { s: 0, o: 0, draw: 0 } : netorbitRevealNode(t, noBeamAngle(C, n), false);
  });
  scene.links.forEach((l) => {
    const st = state[l.k];
    if (!st || st.draw <= 0) return;
    const strong = / strong/.test(" " + l.cls), faint = /faint/.test(l.cls);
    ctx.globalAlpha = faint ? 0.25 : strong ? 0.75 : / live/.test(" " + l.cls) ? 0.8 : 0.45;
    ctx.strokeStyle = l.color;
    ctx.lineWidth = strong ? 2.6 : faint ? 1.2 : 1.4;
    ctx.setLineDash(faint ? [2, 5] : /dashed/.test(l.cls) ? [3, 6] : []);
    ctx.stroke(new Path2D(noPartialPath(l.d, st.draw)));
  });
  ctx.setLineDash([]);
  scene.nodes.forEach((n) => {
    const st = state[n.k];
    if (!st || st.o <= 0) return;
    ctx.save();
    ctx.globalAlpha = st.o;
    ctx.translate(n.x, n.y); ctx.scale(st.s, st.s); ctx.translate(-n.x, -n.y);
    if (n.halo) {
      const hr = n.r + (n.hub ? 16 : 12);
      const gr = ctx.createRadialGradient(n.x, n.y, n.r * 0.6, n.x, n.y, hr);
      gr.addColorStop(0, n.color); gr.addColorStop(1, "rgba(0,0,0,0)");
      ctx.globalAlpha = st.o * 0.22;
      ctx.fillStyle = gr;
      ctx.beginPath(); ctx.arc(n.x, n.y, hr, 0, Math.PI * 2); ctx.fill();
      ctx.globalAlpha = st.o;
    }
    ctx.fillStyle = "#0f172a"; ctx.strokeStyle = n.color; ctx.lineWidth = 2.2;
    ctx.setLineDash(n.dashed ? [4, 4] : []);
    ctx.beginPath(); ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.setLineDash([]);
    icon(NO_ICON_PATHS.get(n.icon), n.x, n.y, n.r * 1.05, n.color);
    if (n.sleepy) {
      ctx.fillStyle = "#a78bfa"; ctx.strokeStyle = "#0f172a"; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(n.x + 11, n.y - 11, 5, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    }
    ctx.restore();
  });
  // Labels: the router's from the start, the rest once the beam has passed.
  ctx.textBaseline = "middle";
  scene.devLabels.forEach((l) => {
    if (g.labels <= 0) return;
    ctx.save();
    ctx.globalAlpha = g.labels;
    ctx.translate(l.x, l.y); ctx.rotate((l.rot * Math.PI) / 180);
    ctx.textAlign = l.anchor === "end" ? "right" : "left";
    ctx.font = font(l.size);
    ctx.fillStyle = l.color;
    ctx.fillText(l.text, 0, 0);
    ctx.restore();
  });
  ctx.textBaseline = "alphabetic";
  ctx.lineJoin = "round";
  scene.hubLabels.forEach((l) => {
    const isRoot = scene.nodes.some((n) => n.root && n.k === l.k);
    const a = isRoot ? 1 : g.labels;
    if (a <= 0) return;
    ctx.globalAlpha = a;
    ctx.textAlign = l.anchor === "middle" ? "center" : l.anchor === "end" ? "right" : "left";
    ctx.strokeStyle = "#0b1220"; ctx.lineWidth = 4;
    ctx.font = font(l.group || l.inet ? 13 : 15, l.group ? 500 : 600);
    ctx.fillStyle = l.color || (l.group ? "#cbd5e1" : "#f1f5f9");
    ctx.strokeText(l.text, l.x, l.y); ctx.fillText(l.text, l.x, l.y);
    if (l.sub) {
      ctx.font = font(12);
      ctx.fillStyle = "#94a3b8";
      ctx.strokeText(l.sub, l.x, l.y2); ctx.fillText(l.sub, l.x, l.y2);
    }
  });
  ctx.restore();
  ctx.globalAlpha = 1;

  // The pill at the bottom: scan progress, then the result.
  const pa = scanning ? 1 : g.pill;
  if (pa > 0) {
    ctx.globalAlpha = pa;
    const pw = 470, ph = scanning ? 92 : 64, px = (W - pw) / 2, py = F.mapY + F.mapH - ph - 40;
    ctx.fillStyle = "rgba(11,18,32,.9)"; ctx.strokeStyle = "rgba(96,165,250,.35)"; ctx.lineWidth = 1;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(px, py, pw, ph, 16); else ctx.rect(px, py, pw, ph);
    ctx.fill(); ctx.stroke();
    ctx.textAlign = "center";
    const found = scanning ? Math.round(o.found(t)) : devCount;
    ctx.font = font(19, 600);
    const l1 = scanning ? `Scanning your network... found ${found} device${found === 1 ? "" : "s"}` : `Found ${found} device${found === 1 ? "" : "s"}`;
    ctx.fillStyle = "#e2e8f0";
    ctx.fillText(l1, W / 2, py + 32);
    ctx.font = font(14);
    ctx.fillStyle = "#94a3b8";
    ctx.fillText(scanning ? o.phase(t) : "Your network map is ready", W / 2, py + 54);
    if (scanning) {
      ctx.fillStyle = "rgba(148,163,184,.18)"; ctx.fillRect(px + 24, py + 70, pw - 48, 4);
      ctx.fillStyle = NO_BLUE; ctx.fillRect(px + 24, py + 70, ((pw - 48) * o.pct(t)) / 100, 4);
    }
    ctx.globalAlpha = 1;
  }
  // Credit.
  ctx.textAlign = "right";
  ctx.font = font(15);
  ctx.fillStyle = "#94a3b8";
  ctx.fillText("made with NetOrbit", W - 22, H - 20);
  icon(NO_ORBIT_PATH, W - 187, H - 25, 18, NO_BLUE);
}

/** Steps a recording one frame at a time. Animation time comes from the frame number only (t = frame / fps), never
 *  from the clock, and a late timer still advances exactly one frame, so a stall can freeze the video for a moment
 *  but can never make the animation jump. The first `lead` frames repeat t = 0 (a brief hold on the opening). o: { fps, frames, lead, frame(t, i), done(), now(), later(fn, ms), clear(id) }.
 *  Returns { stop() }. Pure of the DOM; exported for tests. */
function noFramePump(o) {
  const last = o.frames - 1;
  let i = 0, timer = null, stopped = false, t0 = 0;
  const next = () => {
    timer = null;
    if (stopped) return;
    if (i === 0) t0 = o.now();
    o.frame(Math.max(0, i - o.lead) / o.fps, i);
    if (stopped) return;
    if (i >= last) { stopped = true; o.done(); return; }
    i++;
    // Aim at the frame's slot on the clock; when behind, go at once, but still one frame per tick.
    timer = o.later(next, Math.max(0, t0 + (i * 1000) / o.fps - o.now()));
  };
  timer = o.later(next, 0);
  return { stop() { stopped = true; if (timer !== null) o.clear(timer); timer = null; } };
}

/** The best video type this browser can record a canvas to: mp4 where it can (Safari, newer Chrome), else webm. */
function noVideoType() {
  try {
    if (typeof MediaRecorder === "undefined" || typeof HTMLCanvasElement === "undefined" || !HTMLCanvasElement.prototype.captureStream) return null;
    const want = ["video/mp4;codecs=avc1", "video/mp4", "video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"];
    for (const t of want) if (!MediaRecorder.isTypeSupported || MediaRecorder.isTypeSupported(t)) return t;
  } catch (e) { /* not supported */ }
  return null;
}

// The whole map in SVG units. Zooming shows a part of it with the same aspect ratio, so the card keeps its size.
const NO_VIEW = { x: -70, y: -40, w: 1140, h: 1090 };
const NO_ZOOM_MAX = 5;
// A node popup left alone this long closes by itself (unless it holds unsaved changes); see _popAway.
const NO_POP_IDLE_MS = 120000;

/** The view after a zoom or pan gesture. Pure; exported for tests.
 *  `view` is the view the gesture started from (null = the whole map), `anchor` the map point that was under the
 *  finger (or pointer, or the midpoint of a pinch) when it started, `now` the map point under it at this moment in
 *  that same starting view, and `factor` how much to zoom in (above 1) or out (below 1). The anchor stays under the
 *  finger, so a plain drag pans and a pinch zooms about the fingers. The result is kept inside the whole map and is
 *  null once zoomed all the way out. */
function netorbitZoomView(view, anchor, now, factor, base = NO_VIEW, max = NO_ZOOM_MAX) {
  const v = view || base;
  const scale = Math.min(max, Math.max(1, (base.w / v.w) * factor));
  const w = base.w / scale, h = base.h / scale;
  if (w >= base.w - 0.5) return null;
  const x = anchor.x - (now.x - v.x) * (w / v.w);
  const y = anchor.y - (now.y - v.y) * (h / v.h);
  return {
    x: Math.min(Math.max(x, base.x), base.x + base.w - w),
    y: Math.min(Math.max(y, base.y), base.y + base.h - h),
    w, h,
  };
}

// Where a card saves the layout picked in its header: one key per card, from the dashboard view it's on and its
// config. Two cards only share a key when they're the same card on the same view.
function noLayoutKey(config, path) {
  const s = (path || "") + "\n" + JSON.stringify(config || {});
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = ((h * 33) ^ s.charCodeAt(i)) >>> 0;
  return "netorbit-layout:" + h.toString(36);
}

class NetOrbitCard extends HTMLElement {
  static getStubConfig() {
    return { title: "Network" };
  }

  setConfig(config) {
    this._config = Object.assign(
      { title: "Network", height: 900, show_ip: false, show_legend: true, hide_sleepy_offline: false, group_by_type: true, show_internet: true, zoom: true,
        offline_colors: true, offline_minutes: 60, speed_colors: true },
      config || {}
    );
    this._sig = "";
    this._edit = false;
    this._view = null; // the part of the map on show; null is the whole map
    this._focus = null; // the hub whose branch is on show on its own (long-press a hub); null is the whole map
    // A new config starts again from its own `layout`; a pick in the header is saved for this card only.
    this._layoutOverride = null;
    this._layoutKey = noLayoutKey(config, typeof location !== "undefined" ? location.pathname : "");
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
  }

  // Radial or balloon. The card's `layout` option, unless the header's switch is shown and was used on this card in
  // this browser. The pick is saved per card (its dashboard view and its config), so it never reaches another card,
  // and editing the card's config starts again from `layout`.
  _layoutName() {
    const known = (v) => v === "radial" || v === "balloon" || v === "tree";
    const own = known(this._config.layout) ? this._config.layout : "radial";
    if (this._config.layout_toggle === false) return own;
    if (this._layoutOverride) return this._layoutOverride;
    let picked = null;
    try { picked = window.localStorage.getItem(this._layoutKey); } catch (e) { /* storage blocked */ }
    return known(picked) ? picked : own;
  }

  // Offline colors depend on the clock as well as on Home Assistant, so look again once a minute: a device that
  // has been gone an hour turns from orange to red even when nothing else changes. Only redraws when it does.
  connectedCallback() {
    if (this._tick) return;
    this._tick = setInterval(() => { if (this._hass && this.isConnected) this.hass = this._hass; }, 60000);
  }

  disconnectedCallback() {
    if (this._tick) clearInterval(this._tick);
    this._tick = null;
  }

  _offlineColors() {
    return this._config.offline_colors !== false;
  }

  // The card's shape (width over height) for the balloon map to fill: its width against its maximum height.
  _aspect() {
    const w = this.clientWidth || 0;
    const css = noHeight(this._config.height);
    const vh = (typeof window !== "undefined" && window.innerHeight) || 900;
    const h = /^\d+(\.\d+)?px$/.test(css) ? Math.min(parseFloat(css), vh * 0.9) : vh * 0.8;
    return w > 0 && h > 0 ? Math.max(0.7, Math.min(2.4, w / h)) : 1.5;
  }

  _setLayout(name) {
    try { window.localStorage.setItem(this._layoutKey, name); } catch (e) { /* storage blocked: this view only */ }
    this._layoutOverride = name;
    this._view = null;
    this._sig = "";
    this.hass = this._hass;
  }

  // Show one hub's branch on its own, or the whole map again (null). "up" goes to the branch above the one on show.
  _drill(key) {
    const full = this._full;
    if (key === "up") {
      const h = full && this._focus && full.hubs[this._focus];
      key = h && full.hubs[h.parent] && h.parent !== full.root ? h.parent : null;
    }
    this._focus = key && full && full.hubs[key] && key !== full.root ? key : null;
    this._view = null;
    this._sig = "";
    if (this._hass) this.hass = this._hass;
  }

  getCardSize() { return 12; }
  getGridOptions() { return { columns: "full", rows: "auto", min_rows: 8 }; }

  set hass(hass) {
    this._hass = hass;
    // Never redraw under the user's finger. A zoom gesture whose end was never seen (a lost pointer event)
    // stops holding updates back after 15 s.
    // The details popup only shows things, so the map keeps updating under it and each redraw opens it again from
    // the new data (_reopenDetails). Every other popup holds updates until it closes, and so does a press inside
    // the details popup, so a redraw never replaces the button under a finger.
    if (this._drag || this._revealing || (this._popOpen && (!this._liveDetails || this._popPressed))) return;
    // _held is set only here: a drag, an open popup or a reveal redraws by itself when it finishes (a drop moves the device or clears _sig, closing the popup redraws).
    if (this._zooming && Date.now() - this._zooming < 15000) { this._held = true; return; }
    this._held = false;
    const model = this._model();
    const mode = netorbitScanMode(model.summary && model.summary.attributes);
    if (mode === "takeover") {
      const t = this._takeoverModel(model);
      const r = t.hubs[t.root];
      const sig = JSON.stringify(["takeover", r.label, r.status, r.icon, t.internet && t.internet.status]);
      // The first scan always shows the whole map (no zoom), and so does the reveal after it.
      if (sig !== this._sig) { this._sig = sig; this._view = null; this._render(t, "takeover"); }
      this._updateScan(model);
      this._mode = "takeover";
      return;
    }
    // A branch on show on its own whose hub has gone shows the whole map again.
    this._full = model;
    if (this._focus && !(model.hubs || {})[this._focus]) { this._focus = null; this._view = null; }
    const sig = JSON.stringify([model.sig, this._edit, mode, this._layoutName(), this._focus]);
    if (sig === this._sig) { this._renderAtlas(); return; }
    this._sig = sig;
    // The first scan just finished: play the map in once.
    const reveal = this._mode === "takeover" && !!model.root;
    this._mode = mode;
    if (reveal) { this._view = null; this._focus = null; }
    const live = this._popOpen ? this._detailsState() : null;
    this._render(this._focus ? netorbitFocus(model, this._focus) : model, reveal ? "reveal" : mode);
    if (live) this._reopenDetails(live);
    if (reveal) this._playReveal();
  }

  _isAdmin() {
    return !!(this._hass && this._hass.user && this._hass.user.is_admin);
  }

  _entities() {
    const hass = this._hass;
    const cfg = this._config;
    let ids = Object.keys(hass.states).filter((e) => e.startsWith("sensor.") && hass.states[e].attributes.netorbit === true);
    if (cfg.entities) ids = ids.filter((e) => cfg.entities.includes(e));
    if (cfg.device_id && hass.entities) ids = ids.filter((e) => (hass.entities[e] || {}).device_id === cfg.device_id);
    return ids.map((e) => hass.states[e]);
  }

  _model() {
    const hass = this._hass;
    const cfg = this._config;
    const states = this._entities();
    const hubs = {};
    const devices = [];
    let summary = null;
    let internet = null;
    let root = null;
    const sig = [];
    const offline = this._offlineColors();
    const now = Date.now();
    states.forEach((s) => {
      const a = s.attributes;
      if (a.kind === "summary") {
        summary = s;
        sig.push(JSON.stringify([a.new_devices, a.suggested_hubs, a.group_by_type]));
        return;
      }
      if (a.kind === "internet") {
        if (cfg.show_internet !== false) {
          internet = { key: "internet", entity: s.entity_id, kind: "internet", label: a.label || "Internet", status: NO_STATUS[s.state] ? s.state : "unknown", last_seen: a.last_seen };
          sig.push(["internet", internet.status].join("~"));
        }
        return;
      }
      const reg = (hass.entities || {})[s.entity_id] || {};
      const icon = reg.icon || a.icon || "mdi:lan-connect";
      const n = {
        // A name set in Home Assistant's entity settings wins over NetOrbit's own name.
        key: a.node_key, entity: s.entity_id, label: reg.name || a.label || a.friendly_name, reg_name: reg.name || "", ip: a.ip, mac: a.mac, ip_changes: a.ip_changes || 0,
        kind: a.kind, link: a.link, parent: a.link, sleepy: a.sleepy === true, last_seen: a.last_seen,
        hub_type: a.hub_type, topology_role: a.topology_role, hostname: a.hostname, vendor: a.vendor, placement: a.placement, icon,
        fqdn: a.fqdn, managed_by: a.managed_by, fields: a.fields || {}, first_seen: a.first_seen,
        status: NO_STATUS[s.state] ? s.state : "unknown",
        ports: Array.isArray(a.ports) ? a.ports : null, port: a.port == null ? null : a.port,
        port_name: a.port_name || null, port_speed: a.port_speed || null,
      };
      if (offline) n.status = netorbitLiveStatus(n.status, n.last_seen, n.first_seen, now, cfg.offline_minutes);
      // A device just dropped on a hub is drawn there right away, with a "saving" ring, until
      // Home Assistant reports the new placement (or 10 s pass and the old one stands).
      const opt = this._optimistic && this._optimistic.get(n.key);
      if (opt) {
        if (n.link === opt.link || Date.now() - opt.t > 10000) this._optimistic.delete(n.key);
        else { n.link = n.parent = opt.link; n.placement = "manual"; n.pending = true; }
      }
      // Free text is only shown in the details popup, but it is part of the signature so a saved edit redraws.
      // Port link state, speed and map associations affect the rendered map.
      const portSig = n.ports ? n.ports.map((q) => [q.port, q.up, q.speed, q.uplink ? 1 : 0, (q.nodes || []).join(",")].join(":")).join(";") : "";
      sig.push([n.key, n.status, n.link, n.label, n.mac, n.hub_type, n.topology_role, icon, n.sleepy ? 1 : 0, n.placement, n.pending ? 1 : 0, n.fqdn || "", n.managed_by || "", JSON.stringify(n.fields), n.port || "", n.port_speed || "", portSig].join("~"));
      if (a.kind === "hub") {
        hubs[n.key] = n;
        if (!n.link && !root) root = n.key;
      } else if (!(cfg.hide_sleepy_offline && n.sleepy && n.status !== "online")) {
        devices.push(n);
      }
    });
    const gateway = hubs["hub:gateway"] || Object.values(hubs).find((hub) =>
      !hub.link && (["router", "firewall", "gateway"].includes(hub.topology_role) || hub.hub_type === "router"));
    root = gateway?.key || root || Object.keys(hubs)[0];
    if (!gateway) internet = null;
    const labels = offline ? { offline: "Offline", gone: `Offline ${noMinutes(cfg.offline_minutes)}+` } : null;
    if (!root) return { hubs, devices, root, summary, internet, sig: sig.join("|"), suggestions: {}, labels };

    // Suggested hubs: mark the device if we track it, otherwise show it in the "new" bubble.
    const suggestions = {};
    ((summary && summary.attributes.suggested_hubs) || []).forEach((s) => (suggestions[String(s.mac || "").toUpperCase()] = s));
    devices.forEach((d) => { if (d.mac && suggestions[d.mac]) d.suggested = suggestions[d.mac]; });

    const fresh = summary ? summary.attributes.new_devices || [] : [];
    const tracked = new Set(devices.map((d) => d.mac));
    const loose = Object.values(suggestions).filter((s) => !tracked.has(String(s.mac).toUpperCase()));
    if ((fresh.length || loose.length) && root) {
      hubs.__new = { key: "__new", label: "New devices", kind: "newhub", parent: root, status: "new", icon: "mdi:tag-plus-outline" };
      fresh.forEach((d) => devices.push({
        key: "new:" + d.key, raw: d, label: d.name || d.mac || d.ip, ip: d.ip, mac: d.mac, kind: "new", link: "__new",
        status: "new", icon: "mdi:help-circle-outline", last_seen: d.last_seen, vendor: d.vendor,
      }));
      loose.forEach((s) => devices.push({
        key: "sug:" + s.key, raw: s, label: s.name, ip: s.ip, mac: s.mac, kind: "new", link: "__new",
        status: "new", icon: "mdi:access-point-network", suggested: s,
      }));
    }

    // Group devices by type when nothing knows where they connect.
    const wantGroups = cfg.group_by_type !== false && (!summary || summary.attributes.group_by_type !== false);
    const loners = devices.filter((d) => d.kind === "device" && d.link === root && d.placement !== "manual");
    if (wantGroups && loners.length >= 8) {
      const byGroup = {};
      loners.forEach((d) => (byGroup[noGroupFor(d.icon)] = (byGroup[noGroupFor(d.icon)] || []).concat(d)));
      // Single devices stay on the router; a group of one is just noise.
      Object.keys(byGroup).forEach((gid) => { if (byGroup[gid].length < 2) delete byGroup[gid]; });
      if (Object.keys(byGroup).length > 1) {
        Object.entries(byGroup).forEach(([gid, list]) => {
          const g = NO_GROUPS.find((x) => x.id === gid) || { label: "Other", icon: "mdi:devices" };
          const key = "__grp_" + gid;
          hubs[key] = { key, label: g.label, kind: "group", parent: root, status: "group", icon: g.icon, count: list.length };
          list.forEach((d) => (d.link = key));
        });
      }
    }
    // Very large networks: keep problem devices visible, fold the rest into "+N more" per hub.
    const max = Number(cfg.max_devices) || 80;
    if (devices.length > max) {
      const rank = { offline: 0, stale: 0, gone: 1, recent: 1, new: 2, unknown: 3, online: 4 };
      const byHub = {};
      devices.forEach((d) => (byHub[d.link] = (byHub[d.link] || []).concat(d)));
      const share = Math.max(3, Math.floor(max / Object.keys(byHub).length));
      const kept = [];
      Object.entries(byHub).forEach(([hub, list]) => {
        // Possible hubs first (they need a tap), then problems, then the rest.
        list.sort((a, b) => (!!b.suggested - !!a.suggested) || (rank[a.status] - rank[b.status]) || String(a.label).localeCompare(String(b.label)));
        if (list.length <= share) { kept.push(...list); return; }
        const shown = list.slice(0, share - 1);
        const rest = list.slice(share - 1);
        kept.push(...shown, {
          key: "more:" + hub, kind: "more", link: hub, label: `+${rest.length} more`, status: "online",
          icon: "mdi:dots-horizontal-circle-outline", members: rest,
        });
      });
      devices.length = 0;
      devices.push(...kept);
    }
    return { hubs, devices, root, summary, internet, suggestions, sig: sig.join("|"), labels };
  }

  // mode: "none", "chip" (a later scan runs), "takeover" (the first scan runs) or "reveal" (the first map arrives
  // and plays in; see _playReveal).
  _render(model, mode) {
    const cfg = this._config;
    const { hubs, devices, root, summary } = model;
    mode = mode || "none";
    if (!root) {
      this.shadowRoot.innerHTML = `<ha-card header="${noEsc(cfg.title)}"><div style="padding:16px">No NetOrbit sensors found. Add the NetOrbit integration under Settings, Devices &amp; services.</div></ha-card>`;
      return;
    }
    this._model_ = model;
    const edit = this._edit && mode !== "takeover" && mode !== "reveal";
    // The first scan and the reveal after it always play on the radial map, which the radar is drawn for.
    const intro = mode === "takeover" || mode === "reveal";
    const layout = intro ? "radial" : this._layoutName();
    const D = netorbitDraw(model, cfg, { edit, layout, aspect: this._aspect() });
    // The part of the map the whole map is: fixed for the radial map, fitted to the balloon map. Zoom works within it.
    const base = D.view || NO_VIEW;
    this._base = base;
    const pos = D.pos;
    this._pos = pos;
    const C = D.C;
    const counts = D.counts;
    const admin = this._isAdmin();
    const nSug = Object.keys(model.suggestions || {}).length;
    const chip = (k) => `<span class="chip"><i style="background:${NO_STATUS[k].color}"></i>${counts[k]} ${noEsc(noStatusLabel(k, model.labels))}</span>`;
    const offline = this._offlineColors();
    const offMin = noMinutes(cfg.offline_minutes);
    const staleH = summary ? summary.attributes.stale_hours : 24;
    const grouped = Object.values(hubs).some((h) => h.kind === "group");
    const takeover = mode === "takeover";
    const scan = netorbitScanText(summary && summary.attributes);
    const share = cfg.show_share !== false && !takeover;
    const realDevices = devices.filter((d) => d.kind === "device" || d.kind === "more")
      .reduce((n, d) => n + (d.kind === "more" ? d.members.length : 1), 0);
    const scanChip = takeover
      ? `<span class="scanchip">${NO_RADAR_ICON}<span class="pct">Scanning ${scan.pct}%</span></span>`
      : mode === "reveal" ? `<span class="scanchip">${NO_RADAR_ICON}<span class="pct">Done</span></span>`
      : mode === "chip" ? `<span class="scanchip small" title="NetOrbit is checking the network for new devices">${NO_RADAR_ICON}Scanning...</span>` : "";
    const pill = takeover
      ? `<div class="scanpill"><div class="l1">Scanning your network... found <b class="found">${scan.found}</b> <span class="noun">device${scan.found === 1 ? "" : "s"}</span></div>` +
        `<div class="l2">${noEsc(scan.phase)}</div><div class="bar"><i style="width:${scan.pct}%"></i></div></div>`
      : mode === "reveal" ? `<div class="scanpill"><div class="l1">Found <b>${realDevices}</b> device${realDevices === 1 ? "" : "s"}</div><div class="l2">Your network map is ready</div></div>` : "";
    const layoutSeg = intro || cfg.layout_toggle === false ? "" :
      `<span class="lay" role="group" aria-label="Layout">` +
      `<button data-l="radial" class="${layout === "radial" ? "on" : ""}" title="Every device on one ring round the router">Radial</button>` +
      `<button data-l="balloon" class="${layout === "balloon" ? "on" : ""}" title="Each hub in the middle of its own devices">Balloon</button>` +
      `<button data-l="tree" class="${layout === "tree" ? "on" : ""}" title="The router at the top, each hub below the one it connects through">Tree</button></span>`;
    const atlasView = this._atlasView || "overview";
    const atlasControls = intro ? "" :
      `<select class="atlas-view" aria-label="Topology view">${Object.entries(NO_ATLAS_VIEWS).map(([id, label]) =>
        `<option value="${id}"${id === atlasView ? " selected" : ""}>${label}</option>`).join("")}</select>` +
      `<button type="button" class="atlas-search-toggle" aria-label="Search topology" aria-expanded="false" title="Search topology"><ha-icon icon="mdi:magnify"></ha-icon></button>`;
    // A branch on show on its own: the way back up, from the whole map down to this hub.
    const fullHubs = (this._full && this._full.hubs) || hubs;
    const crumbs = model.focus && !intro
      ? `<div class="crumbs"><button class="cr back" data-k=""><ha-icon icon="mdi:arrow-left"></ha-icon>Whole map</button>` +
        (model.path || []).map((k, i, all) => {
          const name = noEsc(noTrunc(fullHubs[k] ? fullHubs[k].label : k, 28));
          return i === all.length - 1 ? `<b>${name}</b>` : `<button class="cr" data-k="${noEsc(k)}">${name}</button>`;
        }).join(`<span class="sep">›</span>`) + `</div>`
      : "";

    this.shadowRoot.innerHTML = `
<style>
  :host { display:block; }
  ha-card { position:relative; font-family: var(--ha-font-family-body, Roboto, system-ui, sans-serif); overflow:hidden; background: radial-gradient(ellipse at 50% 48%, #13213a 0%, #0b1220 55%, #070b14 100%); color:#e2e8f0; border:1px solid rgba(148,163,184,.12); }
  .head { display:flex; flex-wrap:wrap; align-items:center; gap:10px 12px; padding:16px 18px 4px; }
  .title { font-size:20px; font-weight:600; margin-right:auto; display:flex; align-items:center; gap:8px; }
  .title ha-icon { --mdc-icon-size:22px; color:#60a5fa; }
  .chip { display:inline-flex; align-items:center; gap:6px; font-size:12.5px; color:#cbd5e1; background:rgba(148,163,184,.08); border:1px solid rgba(148,163,184,.14); padding:4px 10px; border-radius:999px; font-variant-numeric:tabular-nums; }
  .chip i { width:8px; height:8px; border-radius:50%; display:inline-block; }
  .chip.sug { border-color:rgba(244,114,182,.5); color:#f9a8d4; }
  .editbtn { font:inherit; font-size:12.5px; display:inline-flex; align-items:center; gap:6px; padding:4px 12px; border-radius:999px; border:1px solid rgba(96,165,250,.45); background:transparent; color:#bfdbfe; cursor:pointer; }
  .editbtn.on { background:#2563eb; border-color:#2563eb; color:#fff; }
  .editbtn ha-icon { --mdc-icon-size:16px; }
  .banner { margin:6px 18px 0; padding:8px 12px; border-radius:8px; background:rgba(37,99,235,.15); border:1px solid rgba(96,165,250,.35); font-size:13px; color:#dbeafe; }
  .wrap { position:relative; }
  svg { font-family: var(--ha-font-family-body, Roboto, system-ui, sans-serif); width:100%; height:auto; display:block; max-height:${noHeight(cfg.height)}; user-select:none; -webkit-user-select:none; -webkit-touch-callout:none; }
  .ring { fill:none; stroke:rgba(148,163,184,.07); stroke-width:1; }
  .lk { fill:none; stroke-width:1.4; opacity:.45; }
  .lk.strong { stroke-width:2.6; opacity:.75; }
  .lk.faint { stroke-width:1.2; opacity:.25; stroke-dasharray:2 5; }
  .lk.dashed { stroke-dasharray:3 6; }
  .lk.live { stroke-dasharray:6 10; animation: flow 1.6s linear infinite; opacity:.8; }
  .lk.strong.live { stroke-dasharray:10 8; }
  @keyframes flow { to { stroke-dashoffset:-32; } }
  .disc { fill:#0f172a; stroke-width:2.2; }
  .disc.dashed { stroke-dasharray:4 4; }
  .halo { opacity:.13; filter:url(#noblur); }
  .sugring { fill:none; stroke:#f472b6; stroke-width:2; stroke-dasharray:3 3; animation: spin 6s linear infinite; transform-box:fill-box; transform-origin:center; }
  @keyframes spin { to { transform:rotate(360deg); } }
  .node.pinned .disc { fill:rgba(29,78,216,.55); }
  .pin circle { fill:#2563eb; stroke:#0b1220; stroke-width:2; }
  .pin path { fill:#fff; }
  .pulse { animation: pulse 1.8s ease-in-out infinite; }
  @keyframes pulse { 50% { stroke-width:5; } }
  .hlab { fill:#f1f5f9; font-size:15px; font-weight:600; text-anchor:middle; paint-order:stroke; stroke:#0b1220; stroke-width:4px; }
  .hlab.glab { fill:#cbd5e1; font-size:13px; font-weight:500; }
  .hlab.ilab { font-size:13px; font-weight:600; }
  .hsub { fill:#94a3b8; font-size:12px; text-anchor:middle; paint-order:stroke; stroke:#0b1220; stroke-width:4px; }
  .dlab { fill:#cbd5e1; }
  .dev.recent .dlab { fill:#fde68a; }
  .dev.stale .dlab { fill:#fecaca; }
  .dev.offline .dlab { fill:#fed7aa; }
  .dev.gone .dlab { fill:#fecaca; }
  .dev.new .dlab { fill:#e9d5ff; }
  .dev.sleepy:not(.online) { opacity:.7; }
  .zz { fill:#a78bfa; stroke:#0f172a; stroke-width:1.5; }
  .node { cursor:pointer; }
  .node.draggable { cursor:grab; }
  .node:hover .disc { stroke-width:4; }
  .node:hover .dlab { fill:#fff; font-weight:600; }
  .node.hot .disc { stroke:#60a5fa !important; stroke-width:6; }
  .pendring { fill:none; stroke:#60a5fa; stroke-width:2.5; stroke-dasharray:10 8; animation: spin 1.2s linear infinite; transform-box:fill-box; transform-origin:center; }
  .ghost { fill:rgba(96,165,250,.25); stroke:#60a5fa; stroke-width:2; pointer-events:none; }
  .zoomctl { position:absolute; right:10px; bottom:10px; display:flex; flex-direction:column; gap:6px; z-index:1; }
  .zoomctl button { width:32px; height:32px; padding:0; border-radius:50%; border:1px solid rgba(148,163,184,.3); background:rgba(15,23,42,.85); color:#cbd5e1; cursor:pointer; display:flex; align-items:center; justify-content:center; }
  .zoomctl button:hover { border-color:rgba(96,165,250,.6); color:#fff; }
  .zoomctl ha-icon { --mdc-icon-size:18px; }
  .zoomctl .zfit { display:none; }
  .wrap.zoomed .zoomctl .zfit { display:flex; }
  .tip { position:absolute; pointer-events:none; background:rgba(15,23,42,.96); border:1px solid rgba(148,163,184,.25); border-radius:10px; padding:10px 12px; font-size:12.5px; line-height:1.55; color:#e2e8f0; min-width:190px; max-width:280px; box-shadow:0 10px 30px rgba(0,0,0,.45); opacity:0; transition:opacity .12s; z-index:2; }
  .tiptip { margin-top:6px; padding-top:6px; border-top:1px solid rgba(148,163,184,.2); color:#93c5fd; }
  .tip b { font-size:13.5px; display:block; margin-bottom:2px; }
  .tip .k { color:#94a3b8; display:inline-block; width:74px; }
  .pop { position:absolute; background:rgba(15,23,42,.98); border:1px solid rgba(96,165,250,.45); border-radius:12px; padding:12px; font-size:13px; color:#e2e8f0; z-index:3; width:250px; box-shadow:0 10px 30px rgba(0,0,0,.5); }
  .pop b { display:block; font-size:14px; }
  .pop b { overflow-wrap:anywhere; }
  .pop .muted { color:#94a3b8; font-size:12px; margin-top:2px; }
  .pop .facts { margin-top:6px; color:#94a3b8; font-size:11.5px; line-height:1.5; }
  .pop .facts span { display:inline-block; width:62px; opacity:.8; }
  .pop .facts div { overflow-wrap:anywhere; }
  .pop .note { margin-top:6px; color:#fcd34d; font-size:11.5px; line-height:1.4; }
  .pop .row { display:flex; gap:8px; margin-top:10px; }
  .pop label { display:block; color:#94a3b8; font-size:12px; margin-top:10px; }
  .pop select, .pop input { width:100%; box-sizing:border-box; margin-top:4px; font:inherit; padding:6px 8px; border-radius:8px; border:1px solid rgba(148,163,184,.3); background:#0b1220; color:#e2e8f0; }
  .pop button { flex:1; font:inherit; padding:7px 10px; border-radius:8px; border:1px solid rgba(148,163,184,.3); background:#1e293b; color:#e2e8f0; cursor:pointer; }
  .pop button.go { background:#2563eb; border-color:#2563eb; }
  .pop button.warn { border-color:rgba(248,113,113,.5); color:#fecaca; }
  .pop.det { width:320px; max-width:calc(100% - 8px); max-height:calc(100% - 8px); overflow:auto; box-sizing:border-box; }
  .pop .sec { margin-top:10px; font-size:10.5px; letter-spacing:.08em; text-transform:uppercase; color:#64748b; }
  .pop .kv { display:grid; grid-template-columns:92px 1fr; gap:3px 8px; margin-top:4px; font-size:12.5px; line-height:1.4; }
  .pop .kv .k { color:#94a3b8; }
  .pop .kv .v { overflow-wrap:anywhere; }
  .pop a { color:#93c5fd; text-decoration:none; }
  .pop a:hover { text-decoration:underline; }
  .pop textarea { width:100%; box-sizing:border-box; margin-top:4px; font:inherit; font-size:12.5px; padding:6px 8px; border-radius:8px; border:1px solid rgba(148,163,184,.3); background:#0b1220; color:#e2e8f0; resize:vertical; }
  .pop .err { color:#fecaca; font-size:12px; margin-top:6px; min-height:0; }
  .mlist { max-height:240px; overflow:auto; margin-top:8px; }
  .mrow { display:flex; align-items:center; gap:8px; padding:4px 2px; cursor:pointer; border-radius:6px; }
  .mrow:hover { background:rgba(148,163,184,.1); }
  .mrow i { width:8px; height:8px; border-radius:50%; flex:none; }
  .mrow span { margin-left:auto; color:#94a3b8; font-size:12px; }
  .legend { display:flex; flex-wrap:wrap; gap:14px; padding:2px 18px 14px; font-size:12px; color:#94a3b8; }
  .legend span { display:inline-flex; align-items:center; gap:6px; }
  .legend .dot { width:9px; height:9px; border-radius:50%; display:inline-block; }
  .legend .bar { width:16px; height:3px; border-radius:2px; display:inline-block; }
  .legend .spd { color:#cbd5e1; }
  /* A port picked in a switch's port view: the things on it and their lines stand out, the rest steps back. */
  svg.map.hl-on .lk:not(.hl) { opacity:.07; }
  svg.map.hl-on .node:not(.hl):not(.hlsrc) { opacity:.22; }
  svg.map.hl-on .hlabels { opacity:.35; }
  svg.map .lk.hl { opacity:1 !important; stroke-width:4.5 !important; animation:none; stroke-dasharray:none; filter:drop-shadow(0 0 4px currentColor); }
  svg.map .node.hl .disc { stroke-width:5; }
  svg.map .hlring { fill:none; stroke:#f8fafc; stroke-width:2; stroke-dasharray:4 4; animation: spin 4s linear infinite; transform-box:fill-box; transform-origin:center; pointer-events:none; }
  .pop.ports { width:auto; min-width:260px; max-width:min(560px, calc(100% - 8px)); box-sizing:border-box; }
  .face { margin-top:10px; padding:8px; border-radius:8px; background:#020617; border:1px solid rgba(148,163,184,.25); overflow-x:auto; }
  .face .grid { display:grid; grid-auto-flow:column; grid-template-rows:repeat(var(--rows), 30px); grid-auto-columns:minmax(30px, auto); gap:5px; width:max-content; }
  .face button.pt { flex:none; min-width:30px; width:auto; height:30px; padding:0 4px; margin:0; border-radius:4px; font:inherit; font-size:10.5px; font-variant-numeric:tabular-nums; line-height:1; display:flex; align-items:center; justify-content:center; position:relative; cursor:pointer; color:#0b1220; border:1.5px solid transparent; background:#1e293b; }
  .face button.pt.down { background:#111827; color:#475569; border-color:#1f2937; }
  .face button.pt.idle { background:#0f172a; color:#86efac; border-color:rgba(52,211,153,.45); }
  .face button.pt.unk { background:#0f172a; color:#cbd5e1; border-color:rgba(148,163,184,.55); border-style:dashed; }
  .face button.pt.up { color:#0b1220; font-weight:700; }
  .face button.pt.sel { outline:2px solid #f8fafc; outline-offset:2px; }
  .face button.pt[hidden] { display:none; }
  .face button.pt .ul { position:absolute; top:-2px; right:-1px; font-size:9px; color:#fbbf24; }
  .face .keys { display:flex; flex-wrap:wrap; gap:4px 12px; margin-top:8px; font-size:11px; color:#94a3b8; }
  .face .keys i { display:inline-block; width:10px; height:10px; border-radius:2px; vertical-align:-1px; margin-right:4px; }
  .pinfo { margin-top:10px; font-size:12.5px; line-height:1.45; min-height:36px; }
  .pinfo .t { font-weight:600; color:#f1f5f9; }
  .pinfo .mrow { padding:3px 2px; }
  .sharebtn { font:inherit; font-size:12.5px; display:inline-flex; align-items:center; gap:6px; padding:4px 12px; border-radius:999px; border:1px solid rgba(148,163,184,.35); background:transparent; color:#e2e8f0; cursor:pointer; }
  .sharebtn ha-icon { --mdc-icon-size:16px; }
  .scanchip { display:inline-flex; align-items:center; gap:7px; font-size:12.5px; color:#bfdbfe; background:rgba(37,99,235,.14); border:1px solid rgba(96,165,250,.45); padding:4px 11px 4px 8px; border-radius:999px; font-variant-numeric:tabular-nums; }
  .scanchip svg { width:15px; height:15px; display:block; }
  .scanchip .rb { animation: spin 1.6s linear infinite; transform-box:fill-box; transform-origin:center; }
  .revealing .head > .chip, .revealing .head > .sharebtn, .revealing .head > .editbtn, .revealing .head > .lay { display:none; }
  .lay { display:inline-flex; gap:2px; padding:2px; border-radius:999px; border:1px solid rgba(148,163,184,.25); background:rgba(148,163,184,.06); }
  .lay button { font:inherit; font-size:12px; padding:3px 10px; border:none; border-radius:999px; background:transparent; color:#94a3b8; cursor:pointer; }
  .lay button.on { background:#1e293b; color:#e2e8f0; }
  .atlas-view, .atlas-search-toggle, .atlas input, .atlas button { color:#e2e8f0; background:#0f172a; border:1px solid #334155; border-radius:8px; font:inherit; padding:5px 8px; }
  .atlas-view, .atlas-search-toggle { font-size:12px; }
  .atlas-search-toggle, .atlas button { cursor:pointer; }
  .atlas-search-toggle ha-icon { --mdc-icon-size:16px; }
  .atlas { margin:8px 16px 0; padding:10px; border:1px solid #334155; border-radius:12px; background:#0b1220; }
  .atlas-map-hidden, .atlas-graph[hidden] { display:none !important; }
  .atlas-drill:not(.supplementary) > summary { display:none; }
  .atlas-drill.supplementary > summary { cursor:pointer; font-size:12px; padding:8px 0; }
  .atlas-graph { min-width:0; }
  .atlas-graph-scroll { overflow:auto; max-height: min(66vh, 680px); background:#0b1322; border:1px solid #26364e; border-radius:12px; }
  .atlas-graph-scroll svg { display:block; width:var(--atlas-width); height:var(--atlas-height); max-width:none; max-height:none; }
  .atlas-graph.is-fit svg { width:100%; height:auto; }
  .atlas-key .atlas-fit { padding:2px 7px; font-size:11px; cursor:pointer; }
  .atlas-graph-detail { font-size:12px; padding:5px 0; color:#d6e3f6; overflow-wrap:anywhere; }
  .atlas-graph-detail:empty { display:none; }
  .atlas-key { display:flex; flex-wrap:wrap; gap:6px 14px; padding:8px 0; color:#cbd5e1; font-size:12px; }
  .atlas-key span { display:inline-flex; align-items:center; gap:5px; }
  .atlas-key i { width:18px; border-top:2px solid var(--wire); }
  .atlas-key i:is(.adjacency,.copy,.uncertain,.conflict) { border-top-style:dashed; }
  .atlas-key i.stale, .atlas-wire.stale { opacity:.52; }
  .atlas-graph .cable { --wire:#5eead4; }
  .atlas-graph .adjacency { --wire:#93c5fd; }
  .atlas-graph .group-edge { --wire:#8196b4; }
  .atlas-graph .bridge-edge { --wire:#60a5fa; }
  .atlas-graph .guest-edge { --wire:#c4b5fd; }
  .atlas-box.stale { stroke-dasharray:4 3; }
  .atlas-group-toggle { cursor:pointer; }
  .atlas-group-toggle rect { fill:#24364d; stroke:#526b88; }
  .atlas-group-toggle text { fill:#e2e8f0; font-size:16px; }
  .atlas-graph .inline { --wire:#86efac; }
  .atlas-graph .copy { --wire:#e9a3fa; }
  .atlas-graph .capture { --wire:#bda8fa; }
  .atlas-graph .capture-path { --wire:#c4b5fd; stroke-dasharray:5 4; }
  .atlas-box.overlay-performance { stroke:#38bdf8; }
  .atlas-box.overlay-warning, .atlas-box.overlay-security { stroke:#fdba74; }
  .atlas-trend { display:block; width:140px; height:32px; margin:3px 0; }
  .atlas-trend path { fill:none; stroke:#7dd3fc; stroke-width:1.7; }
  .atlas-results details[data-atlas-selected] { border-left:2px solid #93c5fd; padding-left:6px; }
  .atlas-pages { display:flex; flex-wrap:wrap; align-items:center; gap:5px; }
  .atlas-status:empty { display:none; }
  .atlas-graph .uncertain, .atlas-key .stale { --wire:#cbd5e1; }
  .atlas-graph .conflict { --wire:#fca5a5; }
  .atlas-graph .link-down { --wire:#fdba74; }
  .atlas-wire { cursor:pointer; }
  .atlas-wire path { fill:none; }
  .atlas-wire .wire-line { stroke:var(--wire); stroke-width:2; pointer-events:none; }
  .atlas-wire .wire-hit { stroke:transparent; stroke-width:12; }
  .atlas-wire:is(.adjacency,.copy) .wire-line { stroke-dasharray:5 4; }
  .atlas-wire:is(.uncertain,.conflict,.link-down) .wire-line { stroke-dasharray:2 5; }
  .atlas-wire:is(:hover,:focus,[aria-pressed="true"]) .wire-line { stroke-width:3.5; }
  .atlas-box { fill:#142238; stroke:#445a77; }
  .atlas-box.chassis { fill:#18293b; stroke:#5eead4; }
  .atlas-box.unresolved, .atlas-port.unresolved circle { stroke:#fbbf24; stroke-dasharray:3 2; }
  .atlas-node-label { cursor:pointer; font-size:14px; font-weight:650; fill:#f0f6ff; }
  .atlas-node-info, .atlas-port { font-size:11px; font-weight:400; fill:#cbd5e1; }
  .atlas-port circle { fill:#0b1322; stroke:#94a3b8; }
  .atlas-port.unused { fill:#a1aebf; }
  .atlas-filters { display:flex; flex-wrap:wrap; gap:6px; }
  .atlas-filters input { width:min(100%, 10rem); min-width:0; box-sizing:border-box; }
  .atlas-filters .atlas-query { flex:1 1 12rem; }
  .atlas-results { max-height:min(30vh, 18rem); overflow:auto; margin-top:8px; padding-right:4px; font-size:12.5px; }
  .atlas-results details { padding:5px 0; border-bottom:1px solid rgba(148,163,184,.18); }
  .atlas-results summary { cursor:pointer; color:#e2e8f0; }
  .atlas-results .atlas-meta { color:#94a3b8; padding:3px 0 3px 15px; overflow-wrap:anywhere; }
  .atlas-results a { color:#93c5fd; }
  .atlas-results button { margin:4px 0 0 15px; }
  .atlas-links { pointer-events:none; }
  .atlas-links path { fill:none; stroke:#7dd3fc; stroke-width:2.5; stroke-dasharray:7 4; opacity:.9; vector-effect:non-scaling-stroke; }
  .atlas-links path.cable { stroke:#5eead4; stroke-dasharray:none; }
  .atlas-links path.conflict { stroke:#fbbf24; }
  .atlas-links path.stale { opacity:.42; }
  .crumbs { display:flex; flex-wrap:wrap; align-items:center; gap:2px 6px; margin:6px 18px 0; font-size:13px; color:#94a3b8; }
  .crumbs .cr { font:inherit; display:inline-flex; align-items:center; gap:4px; background:none; border:none; color:#93c5fd; cursor:pointer; padding:2px 4px; border-radius:6px; }
  .crumbs .cr:hover { background:rgba(148,163,184,.1); }
  .crumbs .cr.back { margin-right:6px; border:1px solid rgba(96,165,250,.35); padding:2px 10px 2px 6px; border-radius:999px; }
  .crumbs .cr ha-icon { --mdc-icon-size:16px; }
  .crumbs b { color:#e2e8f0; font-weight:600; }
  .node.drill .disc { stroke:#60a5fa !important; stroke-width:6; }
  .revealing .legend, .legend.hide { visibility:hidden; }
  .scanpill { position:absolute; left:50%; bottom:3.5%; transform:translateX(-50%); text-align:center; pointer-events:none; background:rgba(11,18,32,.88); border:1px solid rgba(96,165,250,.35); border-radius:14px; padding:10px 18px 9px; box-shadow:0 8px 30px rgba(0,0,0,.45); min-width:min(300px, 84%); max-width:92%; box-sizing:border-box; }
  .scanpill .l1 { font-size:15px; font-weight:600; color:#e2e8f0; font-variant-numeric:tabular-nums; }
  .scanpill .l1 b { color:#93c5fd; }
  .scanpill .l2 { font-size:12.5px; color:#94a3b8; margin-top:3px; }
  .scanpill .bar { height:3px; border-radius:2px; background:rgba(148,163,184,.18); margin-top:8px; overflow:hidden; }
  .scanpill .bar i { display:block; height:100%; background:#60a5fa; border-radius:2px; transition:width .6s ease; }
  .radar .st { fill:none; stroke:#60a5fa; stroke-width:1; opacity:.12; stroke-dasharray:2 6; }
  .radar .pr { fill:none; stroke:#60a5fa; stroke-width:1.5; vector-effect:non-scaling-stroke; opacity:0; transform-box:fill-box; transform-origin:center; animation: ringpulse 3s ease-out infinite; }
  .radar .pr.p2 { animation-delay:-1s; }
  .radar .pr.p3 { animation-delay:-2s; }
  @keyframes ringpulse { 0% { transform:scale(.1); opacity:.4; } 100% { transform:scale(1); opacity:0; } }
  .radar .beam { animation: spin 3s linear infinite; transform-box:fill-box; transform-origin:center; }
  /* The reveal moves these with transform attributes set by script. Since SVG2, transform-origin and transform-box
     also act on a transform attribute, which put the turn about the wrong point (the beam swung round the whole
     card). In script mode they go back to the SVG defaults, so the attribute means what it says. */
  .radar.js .beam, .radar.js .pr { animation:none; transform-box:view-box; transform-origin:0 0; }
  .sharepop { position:absolute; top:58px; right:14px; width:320px; max-width:calc(100% - 28px); max-height:calc(100% - 70px); overflow:auto; box-sizing:border-box; background:rgba(15,23,42,.98); border:1px solid rgba(96,165,250,.45); border-radius:14px; padding:14px; color:#e2e8f0; font-size:13px; box-shadow:0 14px 40px rgba(0,0,0,.6); z-index:5; }
  .sharepop .shead { display:flex; align-items:center; justify-content:space-between; margin-bottom:10px; }
  .sharepop .shead b { font-size:15px; }
  .sharepop .x { flex:none; width:28px; height:28px; padding:0; border:none; background:transparent; color:#94a3b8; font:inherit; font-size:20px; line-height:1; cursor:pointer; }
  .sharepop .seg { display:flex; gap:4px; padding:3px; border-radius:10px; background:#0b1220; border:1px solid rgba(148,163,184,.2); margin-bottom:10px; }
  .sharepop .seg button { flex:1; font:inherit; font-size:12.5px; padding:5px 8px; border:none; border-radius:7px; background:transparent; color:#94a3b8; cursor:pointer; }
  .sharepop .seg button.on { background:#1e293b; color:#e2e8f0; }
  .sharepop .thumb { width:100%; height:auto; max-height:34vh; object-fit:contain; border-radius:8px; border:1px solid rgba(148,163,184,.2); display:block; background:#0b1220; }
  .sharepop .trow { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-top:12px; }
  .sharepop .muted { color:#94a3b8; font-size:12px; margin-top:4px; line-height:1.4; }
  .sharepop .tg { flex:none; width:38px; height:22px; border-radius:11px; background:#475569; position:relative; border:none; padding:0; cursor:pointer; }
  .sharepop .tg i { position:absolute; left:3px; top:3px; width:16px; height:16px; border-radius:50%; background:#fff; transition:left .15s; }
  .sharepop .tg.on { background:#2563eb; }
  .sharepop .tg.on i { left:19px; }
  .sharepop .btns { display:flex; gap:8px; margin-top:14px; }
  .sharepop .btns button { flex:1; font:inherit; white-space:nowrap; padding:8px 10px; border-radius:9px; border:1px solid rgba(148,163,184,.3); background:#1e293b; color:#e2e8f0; display:flex; align-items:center; justify-content:center; gap:6px; cursor:pointer; }
  .sharepop .btns button.go { background:#2563eb; border-color:#2563eb; }
  .sharepop .btns button[disabled] { opacity:.6; cursor:default; }
  .sharepop .btns ha-icon { --mdc-icon-size:16px; }
  .sharepop .status { color:#94a3b8; font-size:12px; margin-top:8px; }
  .sharepop .status:empty { display:none; }
  .sharepop [hidden] { display:none !important; }
  .sharepop .replay { display:block; margin:12px auto 0; font:inherit; font-size:12px; color:#93c5fd; background:none; border:none; padding:2px; cursor:pointer; text-decoration:underline; }
  @media (max-width: 520px) {
    .scanpill { padding:7px 12px 7px; bottom:2%; }
    .scanpill .l1 { font-size:13px; }
    .scanpill .l2 { font-size:11.5px; }
    .scanpill .bar { margin-top:6px; }
  }
  @media (prefers-reduced-motion: reduce) {
    .lk.live, .pulse, .sugring, .scanchip .rb, .radar .beam, .radar .pr { animation:none; }
    .radar .beam, .radar .pr { display:none; }
    .radar .st { opacity:.22; }
  }
</style>
<ha-card class="${mode === "reveal" ? "revealing" : ""}">
  <div class="head">
    <div class="title"><ha-icon icon="mdi:orbit"></ha-icon>${noEsc(cfg.title)}</div>
    ${takeover ? scanChip : `${chip("online")}${offline ? chip("offline") + chip("gone") : chip("recent") + chip("stale")}${counts.new ? chip("new") : ""}
    ${nSug ? `<span class="chip sug"><i style="background:${NO_SUGGEST.color}"></i>${nSug} possible hub${nSug > 1 ? "s" : ""}</span>` : ""}
    ${layoutSeg}
    ${atlasControls}
    ${scanChip}
    ${share ? `<button class="sharebtn" title="Share an image or video of your map"><ha-icon icon="mdi:share-variant"></ha-icon>Share</button>` : ""}
    ${admin ? `<button class="editbtn ${edit ? "on" : ""}"><ha-icon icon="${edit ? "mdi:check" : "mdi:pencil"}"></ha-icon>${edit ? "Done" : "Edit layout"}</button>` : ""}`}
  </div>
  ${edit ? `<div class="banner">Drag a device onto the hub it connects through, or tap it for more options. Tap a hub to rename it, change its type, move it under another hub, or remove it.</div>` : ""}
  ${intro ? "" : `<section class="atlas" aria-label="Topology evidence" hidden>
    <div class="atlas-filters"><input class="atlas-query" type="search" aria-label="Search devices and interfaces" placeholder="Search devices and interfaces">
      <input class="atlas-vlan" type="search" inputmode="numeric" aria-label="Filter by VLAN" placeholder="VLAN">
      <input class="atlas-subnet" type="search" aria-label="Filter by subnet" placeholder="Subnet"><select class="atlas-category" aria-label="Filter monitoring category" hidden>
      <option value="">All categories</option><option value="operational">Operational</option>
      <option value="application">Application health</option><option value="security">Security</option></select></div>
    <div class="atlas-status atlas-meta" role="status"></div>
    <div class="atlas-graph" hidden></div>
    <details class="atlas-drill" open><summary>Relationship records</summary><div class="atlas-results"></div></details></section>`}
  ${crumbs}
  <div class="wrap">
    <svg class="map" viewBox="${base.x} ${base.y} ${base.w} ${base.h}" role="img" aria-label="Network map">
      <defs><filter id="noblur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="6"/></filter></defs>
      ${takeover || mode === "reveal" ? noRadarSvg(C, mode === "reveal") : ""}
      ${D.view ? "" : `<circle class="ring" cx="${C.x}" cy="${C.y}" r="370"/>`}
      ${D.links}
      ${intro ? "" : '<g class="atlas-links" aria-hidden="true"></g>'}
      ${D.gfx}${D.labels}
      <circle class="ghost" r="17" cx="${NO_PARK}" cy="${NO_PARK}"/>
    </svg>
    <div class="tip"></div>
    ${pill}
    ${cfg.zoom !== false ? `<div class="zoomctl"><button class="zin" title="Zoom in" aria-label="Zoom in"><ha-icon icon="mdi:plus"></ha-icon></button><button class="zout" title="Zoom out" aria-label="Zoom out"><ha-icon icon="mdi:minus"></ha-icon></button><button class="zfit" title="Whole map" aria-label="Whole map"><ha-icon icon="mdi:fit-to-screen-outline"></ha-icon></button></div>` : ""}
  </div>
  ${cfg.show_legend ? `<div class="legend ${takeover ? "hide" : ""}">
    <span>Moving line = answering pings</span>
    ${offline
      ? `<span><i class="dot" style="background:${NO_STATUS.offline.color}"></i>Went offline (under ${noEsc(offMin)})</span>
    <span><i class="dot" style="background:${NO_STATUS.gone.color}"></i>Not seen for ${noEsc(offMin)}+</span>`
      : `<span><i class="dot" style="background:${NO_STATUS.recent.color}"></i>Seen in the last ${noEsc(staleH)} h</span>
    <span><i class="dot" style="background:${NO_STATUS.stale.color}"></i>Not seen for ${noEsc(staleH)} h+</span>`}
    ${D.speeds.length ? `<span class="spd">Line = link speed:</span>${D.speeds.map((b) => `<span><i class="bar" style="background:${b.color}"></i>${noEsc(b.label)}</span>`).join("")}` : ""}
    ${Object.values(hubs).some((h) => h.ports && h.ports.length) ? `<span>Tap a switch to see its ports</span>` : ""}
    <span><i class="dot" style="background:#a78bfa"></i>Allowed to sleep</span>
    ${nSug ? `<span><i class="dot" style="background:${NO_SUGGEST.color}"></i>Might be a hub, tap to confirm</span>` : ""}
    ${grouped ? `<span>Grouped by type until NetOrbit knows where they connect</span>` : ""}
    ${cfg.zoom !== false ? `<span>Pinch, double-tap or Ctrl/Cmd+scroll to zoom</span>` : ""}
    <span>${model.focus ? "Long-press the grey hub to go up a level" : "Long-press a hub to show just its branch"}</span>
  </div>` : ""}
</ha-card>`;

    const btn = this.shadowRoot.querySelector(".editbtn");
    if (btn) btn.addEventListener("click", () => {
      this._atlasView = "overview";
      this._edit = !this._edit;
      this._sig = "";
      this.hass = this._hass;
    });
    const sbtn = this.shadowRoot.querySelector(".sharebtn");
    if (sbtn) sbtn.addEventListener("click", () => this._sharePopup());
    this.shadowRoot.querySelectorAll(".lay button").forEach((b) => b.addEventListener("click", () => { if (b.dataset.l !== layout) this._setLayout(b.dataset.l); }));
    this.shadowRoot.querySelectorAll(".crumbs .cr").forEach((b) => b.addEventListener("click", () => this._drill(b.dataset.k || null)));
    this._wire(model);
    this._wireAtlas();
    this._wireZoom();
    this._resolveIcons();
  }

  _wireAtlas() {
    const q = (selector) => this.shadowRoot.querySelector(selector);
    const panel = q(".atlas");
    if (!panel) return;
    const selector = q(".atlas-view"), button = q(".atlas-search-toggle");
    this._atlasFilters ||= {};
    const update = () => { this._atlasPage = 0; this._atlasSelected = null; this._renderAtlas(true); };
    selector.addEventListener("change", () => {
      this._atlasView = selector.value;
      if (this._edit && NO_ATLAS_GRAPHS.includes(this._atlasView)) {
        this._edit = false;
        this._sig = "";
        this.hass = this._hass;
      } else update();
    });
    button.addEventListener("click", () => {
      this._atlasSearch = !this._atlasSearch;
      update();
      if (this._atlasSearch) q(".atlas-query").focus();
    });
    for (const field of ["query", "vlan", "subnet", "category"]) {
      const input = q(`.atlas-${field}`);
      input.value = this._atlasFilters[field] || "";
      input.addEventListener(field === "category" ? "change" : "input", () => {
        this._atlasFilters[field] = input.value;
        update();
      });
    }
    const graph = q(".atlas-graph");
    const select = (event) => {
      const group = event.target.closest("[data-group]");
      if (group) {
        const node = this._atlasGraphModel.nodes[Number(group.dataset.group)];
        if (this._atlasCollapsed.has(node.key)) this._atlasCollapsed.delete(node.key);
        else this._atlasCollapsed.add(node.key);
        update();
        const index = this._atlasGraphModel.nodes.findIndex((item) => item.key === node.key);
        graph.querySelector(`[data-group="${index}"]`)?.focus({ preventScroll: true });
        return;
      }
      const focus = event.target.closest("[data-edge], [data-device]");
      if (!focus) return;
      const details = graph.querySelector(".atlas-graph-detail");
      const node = this._atlasGraphModel.nodes[Number(focus.dataset.device)];
      const records = focus.dataset.edge != null
        ? this._atlasGraphModel.edges[Number(focus.dataset.edge)].observations.map(noAtlasEvidenceKey)
        : node?.records || [];
      const selected = records.find((id) => this._atlasRows.some((item) => item.id === id));
      if (selected) {
        this._atlasSelected = selected;
        this._atlasPage = Math.floor(this._atlasRows.findIndex((item) => item.id === selected) / 40);
        q(".atlas-drill").open = true;
        this._renderAtlas(true);
      } else {
        this._atlasSelected = null;
        details.textContent = [focus.getAttribute("aria-label"), ...new Set(node?.details || [])].join(" · ");
      }
      if (node?.jump) {
        const jump = document.createElement("button");
        jump.type = "button";
        jump.className = "atlas-jump";
        jump.textContent = node.jump.view === "virtual" ? "Open Virtual" : "Open Physical";
        jump.addEventListener("click", () => {
          this._atlasView = selector.value = node.jump.view;
          for (const [field, value] of Object.entries({ query: node.jump.query, vlan: "", subnet: "", category: "" })) {
            this._atlasFilters[field] = q(`.atlas-${field}`).value = value;
          }
          update();
        });
        details.append(document.createTextNode(" "), jump);
      }
      graph.querySelector("[aria-pressed='true']:not(.atlas-fit)")?.removeAttribute("aria-pressed");
      focus.setAttribute("aria-pressed", "true");
    };
    graph.addEventListener("click", (event) => {
      if (event.target.closest(".atlas-fit")) {
        this._atlasFit = !this._atlasFit;
        this._setAtlasFit(graph, true);
      } else select(event);
    });
    graph.addEventListener("keydown", (event) => {
      if ((event.key === " " || event.key === "Enter") && event.target.matches("[data-edge], [data-device], [data-group]")) {
        event.preventDefault();
        select(event);
      }
    });
    q(".atlas-results").addEventListener("click", (event) => {
      const page = event.target.closest("[data-atlas-page]");
      if (page) {
        this._atlasPage = Number(page.dataset.atlasPage);
        this._atlasSelected = null;
        this._renderAtlas(true);
        q(".atlas-results").scrollTop = 0;
        (q("[data-atlas-page]:not(:disabled)") || q(".atlas-results summary"))?.focus({ preventScroll: true });
        return;
      }
      const rowSummary = event.target.closest("summary");
      const selected = rowSummary?.parentElement.dataset.atlasRow;
      if (selected && NO_ATLAS_GRAPHS.includes(this._atlasView)) {
        event.preventDefault();
        this._atlasSelected = selected;
        this._renderAtlas(true);
        [...q(".atlas-results").querySelectorAll("[data-atlas-selected] summary")][0]?.focus({ preventScroll: true });
        return;
      }
      const detail = event.target.closest("[data-atlas-node]");
      if (!detail) return;
      const key = detail.dataset.atlasNode;
      const context = this._detailsCtx;
      const node = context?.all?.[key] || this._model_?.devices.flatMap((device) => device.members || []).find((device) => device.key === key);
      if (node && context) {
        if (NO_ATLAS_GRAPHS.includes(this._atlasView)) {
          this._atlasView = selector.value = "overview";
          this._renderAtlas(true);
        }
        const { wrap, place, hubs, all, col } = context;
        const rect = wrap.getBoundingClientRect();
        const anchor = { clientX: rect.left + rect.width / 2, clientY: rect.top + 36 };
        if (detail.dataset.atlasInterface) {
          this._portsPopup(node, anchor, wrap, place, hubs, all, col);
          const port = detail.dataset.atlasPort;
          if (port) {
            [...wrap.querySelectorAll("button.pt")].find((button) => button.dataset.p === port)?.click();
          } else {
            const input = wrap.querySelector(".iface-search");
            if (input) {
              input.value = detail.dataset.atlasInterface;
              input.dispatchEvent(new Event("input"));
            }
          }
        } else {
          this._detailsPopup(node, anchor, wrap, place, hubs, all, col);
        }
      } else if (detail.dataset.atlasEntity) {
        this.dispatchEvent(new CustomEvent("hass-more-info", {
          detail: { entityId: detail.dataset.atlasEntity }, bubbles: true, composed: true,
        }));
      }
    });
    this._renderAtlas(true);
  }

  _setAtlasFit(graph, center) {
    const button = graph.querySelector(".atlas-fit");
    if (!button) return;
    graph.classList.toggle("is-fit", !!this._atlasFit);
    button.setAttribute("aria-pressed", String(!!this._atlasFit));
    button.textContent = this._atlasFit ? "Actual size" : "Fit diagram";
    if (center && !this._atlasFit) {
      const scroll = graph.querySelector(".atlas-graph-scroll");
      const svg = scroll.querySelector("svg");
      scroll.scrollTo(Number(svg.dataset.centerX) - scroll.clientWidth / 2, Number(svg.dataset.centerY) - scroll.clientHeight / 2);
    }
  }

  _renderAtlas(force = false) {
    const panel = this.shadowRoot?.querySelector?.(".atlas");
    if (!panel) return;
    const view = this._atlasView || "overview";
    const search = this.shadowRoot.querySelector(".atlas-search-toggle");
    search.hidden = view !== "overview";
    search.setAttribute("aria-expanded", String(!!this._atlasSearch));
    panel.hidden = view === "overview" && !this._atlasSearch;
    const graphic = NO_ATLAS_GRAPHS.includes(view);
    panel.querySelector(".atlas-category").hidden = !["performance", "monitoring"].includes(view);
    const graph = panel.querySelector(".atlas-graph");
    const list = panel.querySelector(".atlas-drill");
    list.classList.toggle("supplementary", graphic);
    if (list.dataset.view !== view) {
      list.open = !graphic;
      list.dataset.view = view;
    }
    graph.hidden = !graphic;
    this.shadowRoot.querySelectorAll(".wrap, .crumbs, .legend, .sharebtn").forEach((element) => {
      element.classList.toggle("atlas-map-hidden", graphic);
    });
    const links = this.shadowRoot.querySelector(".atlas-links");
    if (panel.hidden) { links.innerHTML = ""; return; }
    const states = this._entities();
    if (!force && states.length === this._atlasStates?.length && states.every((state, i) => state === this._atlasStates[i])) return;
    this._atlasStates = states;
    const names = (entity) => this._hass.entities?.[entity]?.name;
    const filters = ["performance", "monitoring"].includes(view) ? this._atlasFilters : { ...this._atlasFilters, category: "" };
    const { rows, failures } = netorbitAtlasRows(states, view, filters, names);
    this._atlasRows = rows;
    if (graphic) {
      const before = graph.querySelector(".atlas-graph-scroll");
      const previous = [before?.scrollLeft || 0, before?.scrollTop || 0];
      this._atlasCollapsed ||= new Set();
      const model = view === "virtual" ? netorbitVirtualGraph(states, filters, names, this._atlasCollapsed)
        : view === "performance" || view === "security" ? noAtlasMonitoringGraph(states, view, rows, names)
        : netorbitEvidenceGraph(states, view, filters, names);
      this._atlasGraphModel = model;
      const html = netorbitEvidenceSvg(model, this._layoutName(), view);
      if (html !== this._atlasGraphHtml || !before) {
        graph.innerHTML = html;
        this._setAtlasFit(graph, !before || this._atlasGraphView !== view);
        if (before && this._atlasGraphView === view) graph.querySelector(".atlas-graph-scroll")?.scrollTo(...previous);
        this._atlasGraphHtml = html;
        this._atlasGraphView = view;
      }
    }
    const results = panel.querySelector(".atlas-results");
    const opened = new Set([...results.querySelectorAll("details[open]")].map((row) => row.dataset.atlasRow));
    const scroll = results.scrollTop;
    const pageSize = 40;
    const lastPage = Math.max(0, Math.ceil(rows.length / pageSize) - 1);
    const page = this._atlasPage = Math.min(this._atlasPage || 0, lastPage);
    const start = page * pageSize;
    const failing = [...failures.entries()].filter(([source]) => view === "overview" ||
      (view === "wireless" ? source.startsWith("unifi_") :
        view === "virtual" ? source.startsWith("proxmox:") :
          view === "monitoring" ? /^(zabbix_|tap:)/.test(source) :
            view === "security" || view === "performance" ? source.startsWith("zabbix_") :
              view === "logical" ? /^fortigate_(interface_config|zones|.*routes)/.test(source) || source.startsWith("fortiswitch_port_config") :
                !!NO_TOPOLOGY_SOURCE[source] || source.startsWith("unifi_ports:")));
    panel.querySelector(".atlas-status").textContent = failing.slice(0, 8).map(([source, result]) =>
      noAtlasCollectionMessage(source, result)).join(" · ");
    results.innerHTML = (rows.length ? rows.slice(start, start + pageSize).map((item) => {
      const summary = [item.title, item.detail].filter(Boolean).join(" · ");
      const iface = item.iface;
      const port = iface?.port ?? iface?.legacy_ports?.[0];
      const target = iface ? ` data-atlas-interface="${noEsc(iface.name || iface.if_index || iface.port)}" data-atlas-port="${noEsc(port)}"` : "";
      const button = item.node ? `<button type="button" data-atlas-node="${noEsc(item.node)}"${target} data-atlas-entity="${noEsc(item.state.attributes.node_key === item.node ? item.state.entity_id : "")}">${iface ? "Port details" : "Device details"}</button>` : "";
      const selected = item.id === this._atlasSelected;
      return `<details data-atlas-row="${noEsc(item.id)}"${selected ? " data-atlas-selected" : ""}${selected || opened.has(item.id) ? " open" : ""}>
        <summary>${noEsc(summary)}</summary><div class="atlas-meta">${noAtlasDetail(item)}</div>${button}</details>`;
    }).join("") : '<div class="atlas-meta">No matching records.</div>') +
      (lastPage ? `<div class="atlas-pages">
        <button type="button" data-atlas-page="${page - 1}"${page === 0 ? " disabled" : ""}>Previous</button>
        <span>${start + 1}–${Math.min(start + pageSize, rows.length)} of ${rows.length}</span>
        <button type="button" data-atlas-page="${page + 1}"${page === lastPage ? " disabled" : ""}>Next</button></div>` : "");
    if (graphic && this._atlasSelected) {
      const item = rows.find((item) => item.id === this._atlasSelected);
      if (item) {
        const indices = this._atlasGraphModel.edges.flatMap((edge, index) =>
          edge.observations.some((row) => noAtlasEvidenceKey(row) === item.id) ? [index] : []);
        graph.querySelectorAll("[data-edge][aria-pressed], [data-device][aria-pressed]").forEach((element) => element.removeAttribute("aria-pressed"));
        for (const index of indices) graph.querySelector(`[data-edge="${index}"]`)?.setAttribute("aria-pressed", "true");
        if (!indices.length) {
          const index = this._atlasGraphModel.nodes.findIndex((node) => node.records?.includes(item.id) || node.key === item.node);
          graph.querySelector(`[data-device="${index}"]`)?.setAttribute("aria-pressed", "true");
        }
        const detail = graph.querySelector(".atlas-graph-detail");
        if (detail) {
          const path = indices.length ? noGraphEdgeDescription(this._atlasGraphModel.edges[indices[0]]) : item.detail;
          detail.innerHTML = noEsc([item.title, path].filter(Boolean).join(" · ")) +
            `<div class="atlas-meta">${noAtlasDetail(item)}</div>`;
        }
      }
    }
    results.scrollTop = scroll;
    links.innerHTML = noAtlasLinks(rows, this._pos || {}, view);
  }

  // The first scan: only the router, with the radar, until the scan finishes and the map plays in.
  _takeoverModel(model) {
    const hubs = {};
    let root = model.root;
    if (root) hubs[root] = model.hubs[root];
    else {
      root = "__scan_root";
      hubs[root] = { key: root, label: "Router", kind: "hub", status: "online", icon: "mdi:router-network", hub_type: "router" };
    }
    return { hubs, devices: [], root, summary: model.summary, internet: model.internet, suggestions: {}, sig: "" };
  }

  // Scan progress changes often during the first scan. Update the words in place, so the radar keeps turning.
  _updateScan(model) {
    const s = netorbitScanText(model.summary && model.summary.attributes);
    const q = (sel) => this.shadowRoot.querySelector(sel);
    if (q(".scanchip .pct")) q(".scanchip .pct").textContent = `Scanning ${s.pct}%`;
    if (q(".scanpill .found")) q(".scanpill .found").textContent = String(s.found);
    if (q(".scanpill .noun")) q(".scanpill .noun").textContent = s.found === 1 ? "device" : "devices";
    if (q(".scanpill .l2")) q(".scanpill .l2").textContent = s.phase;
    if (q(".scanpill .bar i")) q(".scanpill .bar i").style.width = s.pct + "%";
  }

  /** Play the scan animation again on the map as it is now. */
  replayScan() {
    if (this._mode === "takeover" || !this._hass) return;
    const pop = this.shadowRoot.querySelector(".sharepop");
    if (pop) pop.remove();
    this._popOpen = false;
    const model = this._model();
    if (!model.root) return;
    this._view = null;
    this._render(model, "reveal");
    this._playReveal();
  }

  // The map has just arrived after the first scan, drawn with mode "reveal". The beam turns once and every node
  // pops in as it passes, its link draws in, then the labels fade in and the normal header comes back. The state
  // at each moment comes from netorbitRevealNode/netorbitRevealGlobal, the same timing the share video uses.
  _playReveal() {
    const sr = this.shadowRoot;
    const svg = sr.querySelector("svg.map");
    const model = this._model_;
    if (!svg || !model) return;
    const reduced = noReducedMotion();
    const C = this._pos[model.root];
    const nodes = [...svg.querySelectorAll(".node[data-key]")].map((el) => {
      const k = el.dataset.key;
      const p = this._pos[k];
      return { el, k, p, a: p ? noBeamAngle(C, p) : 0, root: k === model.root, lab: el.querySelector("text.dlab") };
    }).filter((n) => n.p);
    const byKey = {};
    nodes.forEach((n) => (byKey[n.k] = n));
    const links = [...svg.querySelectorAll("path.lk[data-k]")].map((p) => ({ p, d: p.getAttribute("d"), n: byKey[p.dataset.k] }));
    const hlabels = [...svg.querySelectorAll("g.hlabels[data-k]")].filter((g) => g.dataset.k !== model.root);
    const radar = svg.querySelector(".radar");
    const beam = radar && radar.querySelector(".beam");
    const pulses = radar ? [...radar.querySelectorAll(".pr")] : [];
    const card = sr.querySelector("ha-card");
    const chipEl = sr.querySelector(".head .scanchip");
    const pill = sr.querySelector(".scanpill");
    links.forEach((l) => (l.p.style.animation = "none"));
    const frame = (t) => {
      nodes.forEach((n) => {
        if (n.root) return;
        n.st = netorbitRevealNode(t, n.a, reduced);
        n.el.style.opacity = n.st.o >= 1 ? "" : n.st.o.toFixed(3);
        const s = n.st.s;
        n.el.setAttribute("transform", s === 1 ? "" : `translate(${n.p.x} ${n.p.y}) scale(${Math.max(s, 0.001).toFixed(3)}) translate(${-n.p.x} ${-n.p.y})`);
      });
      const g = netorbitRevealGlobal(t);
      links.forEach((l) => {
        const draw = l.n && !l.n.root ? l.n.st.draw : 1;
        l.p.setAttribute("d", noPartialPath(l.d, draw));
        l.p.style.visibility = draw <= 0 ? "hidden" : "";
      });
      nodes.forEach((n) => { if (n.lab) n.lab.style.opacity = g.labels.toFixed(3); });
      hlabels.forEach((h) => (h.style.opacity = g.labels.toFixed(3)));
      if (radar) radar.style.opacity = g.radar.toFixed(3);
      if (beam) beam.setAttribute("transform", `rotate(${noBeamDeg(t).toFixed(2)} ${C.x} ${C.y})`);
      pulses.forEach((c, i) => {
        const ph = ((t + 10) / 3 + i / 3) % 1;
        c.setAttribute("r", (38 + ph * 342).toFixed(1));
        c.style.opacity = (0.4 * (1 - ph)).toFixed(3);
      });
      if (pill) pill.style.opacity = g.pill.toFixed(3);
      if (g.header && card && card.classList.contains("revealing")) {
        card.classList.remove("revealing");
        if (chipEl) chipEl.remove();
      }
    };
    frame(0);
    this._revealing = true;
    // A newer run (replay) takes over: an older loop sees another token and leaves without touching anything.
    const run = (this._revealRun = (this._revealRun || 0) + 1);
    const t0 = performance.now();
    const step = () => {
      if (!this._revealing || this._revealRun !== run) return;
      const t = (performance.now() - t0) / 1000;
      if (t >= NO_REVEAL.end || !this.isConnected) {
        this._revealing = false;
        this._sig = "";
        if (this._hass) this.hass = this._hass;
        return;
      }
      frame(t);
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  // ------------------------------------------------------------------ share

  _shareTitle(hide) {
    return hide ? "My home network" : String(this._config.title || "My home network");
  }

  /** The share image as SVG text. hideNames defaults to true. Never holds addresses: see shareModel. */
  shareSvg(hideNames) {
    const model = this._model();
    if (!model.root) return "";
    const hide = hideNames !== false;
    return netorbitShareSvg(shareModel(model, { hideNames: hide }), this._shareTitle(hide), this._layoutName());
  }

  // The share image as a PNG blob, drawn from the SVG on an offscreen canvas.
  _sharePng(hide) {
    const svg = this.shareSvg(hide);
    // The SVG's own size: the radial frame, or the balloon map's.
    const size = svg.match(/^<svg[^>]* width="(\d+)" height="(\d+)"/);
    const W = size ? Number(size[1]) : NO_SHARE.w, H = size ? Number(size[2]) : NO_SHARE.h;
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        try {
          const scale = 1.5;
          const canvas = document.createElement("canvas");
          canvas.width = Math.round(W * scale);
          canvas.height = Math.round(H * scale);
          const ctx = canvas.getContext("2d");
          ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
          canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Could not make the image"))), "image/png");
        } catch (e) { reject(e); }
      };
      img.onerror = () => reject(new Error("Could not draw the map"));
      img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
    });
  }

  // Records the first-scan animation of the share map (names hidden unless asked) to a video blob. `alive` says
  // whether the share popup is still open: once it is not (or the card has left the page) the recording stops
  // without a result and the promise rejects with an error marked `cancelled`. Every failure rejects.
  _shareVideo(hide, onTick, alive) {
    const type = noVideoType();
    if (!type) return Promise.reject(new Error("This browser can't record video"));
    const smodel = shareModel(this._model(), { hideNames: hide });
    const D = netorbitDraw(smodel, { show_ip: false }, { layout: this._layoutName(), aspect: 1.4 });
    const shareFrame = noShareFrame(D);
    const counts = noShareCounts(smodel);
    const total = D.scene.nodes.filter((n) => !n.hub && n.k !== "internet").length;
    const PRE = NO_REVEAL.turn; // one turn of the beam with only the router, as on a first scan
    const HOLD = NO_REC.tail;
    const phases = ["ping", "arp", "names", "snmp", "layout"];
    const frac = (t) => noClamp((t + PRE) / PRE);
    const o = {
      title: this._shareTitle(hide), counts, frame: shareFrame, labels: smodel.labels,
      pct: (t) => frac(t) * 100,
      found: (t) => total * noEase(frac(t)),
      phase: (t) => NO_SCAN_PHASE[phases[Math.min(phases.length - 1, Math.floor(frac(t) * phases.length))]],
    };
    return new Promise((resolve, reject) => {
      let stream = null, rec = null, done = false, pump = null, canvas = null;
      const stopTracks = () => { try { if (stream) stream.getTracks().forEach((tr) => tr.stop()); } catch (e) { /* already stopped */ } };
      const stopRec = () => { try { if (rec && rec.state !== "inactive") rec.stop(); } catch (e) { /* already stopped */ } };
      const cleanup = () => {
        if (pump) pump.stop();
        stopTracks();
        if (canvas && canvas.parentNode) canvas.parentNode.removeChild(canvas);
      };
      const fail = (e) => {
        if (done) return;
        done = true;
        cleanup();
        reject(e || new Error("Recording failed"));
      };
      try {
        canvas = document.createElement("canvas");
        canvas.width = 960;
        canvas.height = Math.round((960 * shareFrame.H) / shareFrame.W / 2) * 2; // even, for H.264
        // Attached but invisible: a canvas that is not in the page can be throttled and stop feeding the stream.
        canvas.setAttribute("aria-hidden", "true");
        canvas.style.cssText = "position:fixed;left:-10000px;top:0;width:1px;height:1px;opacity:0;pointer-events:none";
        document.body.appendChild(canvas);
        const ctx = canvas.getContext("2d");
        netorbitPaintFrame(ctx, D.scene, -PRE, o);
        // Frames are pushed by hand (one per painted frame) where the browser can, so a frame is never dropped or
        // doubled by the stream's own clock; otherwise the stream samples the canvas 30 times a second.
        let track = null;
        stream = canvas.captureStream(0);
        track = stream.getVideoTracks && stream.getVideoTracks()[0];
        if (!track || typeof track.requestFrame !== "function") {
          stopTracks();
          track = null;
          stream = canvas.captureStream(NO_REC.fps);
        }
        rec = new MediaRecorder(stream, { mimeType: type, videoBitsPerSecond: 5000000 });
        const chunks = [];
        rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
        rec.onstop = () => {
          if (done) return;
          done = true;
          cleanup();
          resolve(new Blob(chunks, { type: type.split(";")[0] }));
        };
        rec.onerror = (e) => { stopRec(); fail(e && e.error); };
        const lead = Math.round(NO_REC.lead * NO_REC.fps);
        const frames = lead + Math.ceil((PRE + NO_REVEAL.end + HOLD) * NO_REC.fps) + 1;
        let lastTick = 0;
        const frame = (t, i) => {
          try {
            if (!this.isConnected || (alive && !alive())) {
              const c = new Error("Cancelled");
              c.cancelled = true;
              stopRec();
              fail(c);
              return;
            }
            netorbitPaintFrame(ctx, D.scene, t - PRE, o);
            if (track) track.requestFrame();
            // The status line is only worth a few updates a second; more just costs the main thread frames.
            const now = performance.now();
            if (onTick && (now - lastTick >= 250 || i === frames - 1)) { lastTick = now; onTick(i / (frames - 1)); }
          } catch (e) { stopRec(); fail(e); }
        };
        // Do not wait for the recorder's "start" event: some browsers (Chromium on desktop) only send it when the
        // recording stops. Push the opening frame the canvas already shows, then step the animation at once; the
        // short lead keeps the opening on screen for a moment.
        rec.start(250);
        if (track) track.requestFrame();
        pump = noFramePump({
          fps: NO_REC.fps, frames, lead, frame,
          done: () => { pump = null; setTimeout(() => { try { rec.stop(); } catch (e) { fail(e); } }, 120); },
          now: () => performance.now(), later: (fn, ms) => setTimeout(fn, ms), clear: (id) => clearTimeout(id),
        });
      } catch (e) { stopRec(); fail(e); }
    });
  }

  // Hands a finished image or video to the system share sheet when the browser has one for files (phones, mostly),
  // and downloads it otherwise. Resolves "shared", "cancelled" (the person closed the sheet) or "saved".
  _deliver(blob, name) {
    const save = () => { this._download(blob, name); return "saved"; };
    let file = null;
    try {
      const f = new File([blob], name, { type: blob.type });
      if (navigator.share && navigator.canShare && navigator.canShare({ files: [f] })) file = f;
    } catch (e) { file = null; }
    if (!file) return Promise.resolve(save());
    return new Promise((res) => res(navigator.share({ files: [file] }))).then(
      () => "shared",
      // AbortError: closed the sheet. Anything else (say the click is too old for the sheet to open): download.
      (e) => (e && e.name === "AbortError" ? "cancelled" : save())
    );
  }

  _download(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }

  _sharePopup() {
    const card = this.shadowRoot.querySelector("ha-card");
    const old = this.shadowRoot.querySelector(".sharepop");
    if (old) { this._closeShare(); return; }
    const canCopy = !!(navigator.clipboard && navigator.clipboard.write && typeof ClipboardItem !== "undefined");
    const canVideo = !!noVideoType();
    const pop = document.createElement("div");
    pop.className = "sharepop";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "Share your map");
    pop.innerHTML = `<div class="shead"><b>Share your map</b><button class="x" aria-label="Close">&times;</button></div>` +
      (canVideo ? `<div class="seg"><button class="on" data-m="image">Image</button><button data-m="video">Animation</button></div>` : "") +
      `<img class="thumb" alt="Preview of the shared map">` +
      `<div class="trow"><div><div>Hide device names</div><div class="muted">Shows "TV 1", "Camera 2" and hub types instead.</div></div>` +
      `<button class="tg on" role="switch" aria-checked="true" aria-label="Hide device names"><i></i></button></div>` +
      `<div class="muted" style="margin-top:10px">IP and MAC addresses are never included.</div>` +
      `<div class="btns img"><button class="go dl"><ha-icon icon="mdi:download"></ha-icon>Download PNG</button>` +
      (canCopy ? `<button class="cp"><ha-icon icon="mdi:content-copy"></ha-icon>Copy</button>` : "") + `</div>` +
      (canVideo ? `<div class="btns vid" hidden><button class="go rec"><ha-icon icon="mdi:movie-open-outline"></ha-icon>Save video</button></div>` : "") +
      `<div class="status" aria-live="polite"></div>` +
      `<button class="replay">Replay scan animation</button>`;
    card.appendChild(pop);
    this._popOpen = true;
    let hide = true;
    let busy = false;
    const q = (s) => pop.querySelector(s);
    const status = (t) => (q(".status").textContent = t || "");
    const thumb = () => { q(".thumb").src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(this.shareSvg(hide)); };
    thumb();
    q(".x").addEventListener("click", () => this._closeShare());
    q(".tg").addEventListener("click", () => {
      hide = !hide;
      q(".tg").classList.toggle("on", hide);
      q(".tg").setAttribute("aria-checked", String(hide));
      thumb();
    });
    pop.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => {
      pop.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b));
      q(".btns.img").hidden = b.dataset.m !== "image";
      q(".btns.vid").hidden = b.dataset.m !== "video";
      status(b.dataset.m === "video" ? "Records the scan animation, about 7 seconds." : "");
    }));
    q(".dl").addEventListener("click", () => {
      this._sharePng(hide).then((b) => this._deliver(b, "netorbit-map.png")).then(() => {}, (e) => status(String(e.message || e)));
    });
    if (q(".cp")) q(".cp").addEventListener("click", () => {
      // Safari wants the clipboard write to start inside the click, with the image still on its way.
      navigator.clipboard.write([new ClipboardItem({ "image/png": this._sharePng(hide) })])
        .then(() => status("Copied. Paste it anywhere."), (e) => status("Couldn't copy: " + (e.message || e)));
    });
    if (q(".rec")) q(".rec").addEventListener("click", () => {
      if (busy) return;
      busy = true;
      q(".rec").disabled = true;
      const reset = () => { busy = false; q(".rec").disabled = false; };
      new Promise((res) => res(this._shareVideo(hide, (f) => status(`Recording... ${Math.min(100, Math.round(f * 100))}%`), () => pop.isConnected)))
        .then((b) => this._deliver(b, "netorbit-scan." + (/mp4/.test(b.type) ? "mp4" : "webm")))
        .then((r) => { reset(); status(r === "shared" ? "Shared." : r === "saved" ? "Saved." : ""); },
          (e) => { reset(); status(e && e.cancelled ? "" : "Couldn't record: " + ((e && e.message) || e)); });
    });
    q(".replay").addEventListener("click", () => this.replayScan());
  }

  _closeShare() {
    const pop = this.shadowRoot.querySelector(".sharepop");
    if (pop) pop.remove();
    if (this._popOpen) { this._popOpen = false; this._sig = ""; this.hass = this._hass; }
  }

  // Fill in the path of every map icon not resolved yet: render it once in a hidden <ha-icon>, read the path that
  // ha-svg-icon draws, cache it for the page (NO_ICON_PATHS) and copy it into every card's map.
  _resolveIcons() {
    const svg = this.shadowRoot.querySelector("svg.map");
    if (!svg) return;
    const missing = [...new Set([...svg.querySelectorAll("g.ic")].map((g) => g.dataset.icon))].filter((n) => !NO_ICON_PATHS.has(n));
    if (!missing.length) return;
    NO_ICON_CARDS.add(this);
    // One hidden box for the whole page, outside every card: a card redraws its whole shadow root, which would
    // throw away a lookup still in progress.
    let box = document.getElementById("netorbit-iconsrc");
    if (!box) {
      box = document.createElement("div");
      box.id = "netorbit-iconsrc";
      box.setAttribute("aria-hidden", "true");
      box.style.cssText = "position:absolute;width:0;height:0;overflow:hidden;visibility:hidden";
      document.body.appendChild(box);
    }
    missing.forEach((name) => {
      if (NO_ICON_PENDING.has(name)) return;
      NO_ICON_PENDING.add(name);
      const el = document.createElement("ha-icon");
      el.setAttribute("icon", name);
      box.appendChild(el);
      let tries = 0;
      const poll = () => {
        const inner = el.shadowRoot && el.shadowRoot.querySelector("ha-svg-icon");
        const path = inner && inner.shadowRoot && inner.shadowRoot.querySelector("path");
        const d = path && path.getAttribute("d");
        if (d) {
          NO_ICON_PATHS.set(name, d);
          NO_ICON_PENDING.delete(name);
          el.remove();
          NO_ICON_CARDS.forEach((card) => {
            const map = card.isConnected && card.shadowRoot && card.shadowRoot.querySelector("svg.map");
            if (!map) { NO_ICON_CARDS.delete(card); return; }
            map.querySelectorAll("g.ic").forEach((g) => {
              if (g.dataset.icon === name) g.firstElementChild.setAttribute("d", d);
            });
          });
        } else if (++tries < 50) {
          setTimeout(poll, 100);
        } else {
          NO_ICON_PENDING.delete(name);
          el.remove();
        }
      };
      poll();
    });
  }

  _wire(model) {
    const { hubs, devices } = model;
    const all = {};
    Object.values(hubs).forEach((h) => (all[h.key] = h));
    devices.forEach((d) => (all[d.key] = d));
    if (model.internet) all.internet = model.internet;
    const root = model.root;
    const col = (s) => (s === "group" ? "#64748b" : (NO_STATUS[s] || NO_STATUS.unknown).color);
    const tip = this.shadowRoot.querySelector(".tip");
    const wrap = this.shadowRoot.querySelector(".wrap");
    const svg = this.shadowRoot.querySelector("svg.map");
    const ghost = this.shadowRoot.querySelector(".ghost");
    const place = (el, ev, w, h) => {
      const r = wrap.getBoundingClientRect();
      let x = ev.clientX - r.left + 14, y = ev.clientY - r.top + 14;
      if (x + w > r.width) x -= w + 24;
      if (y + h > r.height) y -= h + 20;
      el.style.left = Math.max(4, x) + "px"; el.style.top = Math.max(4, y) + "px";
    };
    this._detailsCtx = { wrap, place, hubs, all, col };
    // A long-press redraws the map under the finger, so the click that ends it may never reach a node to be
    // swallowed. Any new press on the map means it's gone, so the next tap is a real one.
    if (svg) svg.addEventListener("pointerdown", () => { this._pressed = 0; }, true);
    const toSvg = (ev) => {
      const pt = svg.createSVGPoint();
      pt.x = ev.clientX; pt.y = ev.clientY;
      const m = svg.getScreenCTM();
      return m ? pt.matrixTransform(m.inverse()) : { x: 0, y: 0 };
    };
    // Where a dragged device would land: a hub within reach, or a suggested hub (pink ring) when the
    // pointer is right on it. Dropping on a suggestion asks to make it a hub first. Anywhere else
    // returns null and nothing moves.
    const nearestTarget = (p, skipKey) => {
      for (const d of devices) {
        if (!d.suggested || d.key === skipKey) continue;
        const dp = this._pos[d.key];
        if (dp && Math.hypot(dp.x - p.x, dp.y - p.y) < 24) return d;
      }
      let best = null, bestD = 75;
      Object.values(hubs).forEach((h) => {
        if (h.kind !== "hub") return;
        const hp = this._pos[h.key];
        if (!hp) return;
        const d = Math.hypot(hp.x - p.x, hp.y - p.y);
        if (d < bestD) { best = h; bestD = d; }
      });
      return best;
    };

    this.shadowRoot.querySelectorAll(".node[data-key]").forEach((el) => {
      const n = all[el.dataset.key];
      if (!n) return;
      el.addEventListener("mouseenter", (ev) => {
        if (this._drag) return;
        tip.innerHTML = this._tipHtml(n, hubs, col);
        // Placed now as well, for a map redrawn under a pointer that hasn't moved since.
        place(tip, ev, 230, 170);
        tip.style.opacity = "1";
      });
      el.addEventListener("mousemove", (ev) => place(tip, ev, 230, 170));
      el.addEventListener("mouseleave", () => (tip.style.opacity = "0"));

      el.addEventListener("pointerdown", (ev) => {
        if (!this._edit || n.kind !== "device") return;
        ev.preventDefault();
        this._drag = { n, x0: ev.clientX, y0: ev.clientY, moved: false, id: ev.pointerId };
        el.setPointerCapture(ev.pointerId);
      });
      el.addEventListener("pointermove", (ev) => {
        const d = this._drag;
        if (!d || d.id !== ev.pointerId) return;
        if (!d.moved && Math.hypot(ev.clientX - d.x0, ev.clientY - d.y0) < 6) return;
        d.moved = true;
        tip.style.opacity = "0";
        const p = toSvg(ev);
        ghost.setAttribute("cx", p.x); ghost.setAttribute("cy", p.y);
        const h = nearestTarget(p, d.n.key);
        this.shadowRoot.querySelectorAll(".node.hot").forEach((x) => x.classList.remove("hot"));
        if (h) { const hel = this.shadowRoot.querySelector(`.node[data-key="${CSS.escape(h.key)}"]`); if (hel) hel.classList.add("hot"); }
        d.target = h;
      });
      const finish = (ev) => {
        const d = this._drag;
        if (!d || d.id !== ev.pointerId) return;
        this._drag = null;
        // Judge the drop where the pointer was released. A quick flick can end on a hub
        // without a pointermove there.
        if (ev.type === "pointerup" && Math.hypot(ev.clientX - d.x0, ev.clientY - d.y0) >= 6) {
          d.moved = true;
          d.target = nearestTarget(toSvg(ev), d.n.key);
        }
        ghost.setAttribute("cx", NO_PARK); ghost.setAttribute("cy", NO_PARK);
        this.shadowRoot.querySelectorAll(".node.hot").forEach((x) => x.classList.remove("hot"));
        if (d.moved) {
          if (d.target && d.target.suggested) this._dropOnSuggestPopup(d.target, d.n, ev, wrap, place);
          else if (d.target && d.target.key !== d.n.link) this._moveTo(d.n, d.target.key);
          else this._sig = "";
          return;
        }
        this._devicePopup(d.n, ev, wrap, place, hubs);
      };
      el.addEventListener("pointerup", finish);
      el.addEventListener("pointercancel", (ev) => { if (this._drag) { this._drag = null; ghost.setAttribute("cx", NO_PARK); ghost.setAttribute("cy", NO_PARK); } });

      // Long-press a hub with something below it to show just its branch, or the middle hub of a branch to go up a
      // level. Not in Edit layout, where a hub is tapped for its menu.
      // The grey hub above a branch, and the middle hub of a branch, go up; any other hub with something below it
      // opens its branch.
      const up = n.kind === "uphub" || (n.key === root && !!model.focus);
      const branch = !!hubs[n.key] && (up || (n.key !== root && (devices.some((d) => d.link === n.key) || Object.values(hubs).some((h) => h.parent === n.key))));
      if (branch) {
        let press = null;
        const cancel = () => { if (press) { clearTimeout(press.t); press = null; } };
        el.addEventListener("pointerdown", (ev) => {
          if (this._edit || (ev.pointerType === "mouse" && ev.button !== 0)) return;
          cancel();
          press = { x0: ev.clientX, y0: ev.clientY, t: setTimeout(() => {
            press = null;
            this._pressed = Date.now();
            tip.style.opacity = "0";
            el.classList.add("drill");
            this._drill(up ? "up" : n.key);
          }, 550) };
        });
        el.addEventListener("pointermove", (ev) => { if (press && Math.hypot(ev.clientX - press.x0, ev.clientY - press.y0) > 8) cancel(); });
        ["pointerup", "pointercancel", "pointerleave"].forEach((t) => el.addEventListener(t, cancel));
        // A long touch would otherwise open the browser's own menu.
        el.addEventListener("contextmenu", (ev) => { if (!this._edit) ev.preventDefault(); });
      }

      el.addEventListener("click", (ev) => {
        // The click that ends a long-press isn't a tap.
        if (this._pressed && Date.now() - this._pressed < 1500) { this._pressed = 0; return; }
        if (this._edit && n.kind === "device") return; // handled by pointer events
        if (n.suggested && this._isAdmin()) { this._suggestPopup(n, ev, wrap, place); return; }
        if (n.kind === "new") { this._newPopup(n, ev, wrap, place); return; }
        if (n.kind === "more") { this._morePopup(n, ev, wrap, place); return; }
        if (this._edit && n.kind === "hub") { this._hubPopup(n, ev, wrap, place, n.key === root, hubs, root); return; }
        if (netorbitHasPorts(n)) { this._portsPopup(n, ev, wrap, place, hubs, all, col); return; }
        if (n.kind === "hub" || n.kind === "device") { this._detailsPopup(n, ev, wrap, place, hubs, all, col); return; }
        if (n.entity) this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: n.entity }, bubbles: true, composed: true }));
      });
    });
  }

  // Zoom and pan: pinch or drag with a finger, Ctrl/Cmd + scroll wheel (a trackpad pinch), a double-tap on the
  // background, or the buttons. Only the SVG's viewBox changes. Node taps, drags and tooltips already map pointer
  // positions through the SVG's own transform, so they need no change.
  _wireZoom() {
    const wrap = this.shadowRoot.querySelector(".wrap");
    const svg = this.shadowRoot.querySelector("svg.map");
    const ctl = this.shadowRoot.querySelector(".zoomctl");
    if (!wrap || !svg) return;
    const base = this._base || NO_VIEW;
    // A bigger (balloon) map can zoom in further, to the same closest view as the radial map.
    const zmax = NO_ZOOM_MAX * Math.max(1, base.w / NO_VIEW.w, base.h / NO_VIEW.h);
    const apply = () => {
      const v = this._view || base;
      svg.setAttribute("viewBox", `${v.x.toFixed(1)} ${v.y.toFixed(1)} ${v.w.toFixed(1)} ${v.h.toFixed(1)}`);
      wrap.classList.toggle("zoomed", !!this._view);
      // Zoomed in (or placing devices) the map takes every touch. Otherwise one finger scrolls the page past the
      // map as it always did, and only a pinch is the map's.
      wrap.style.touchAction = this._edit || this._view ? "none" : this._config.zoom === false ? "auto" : "pan-y";
    };
    apply();
    if (this._config.zoom === false) return;

    const toMap = (x, y, inv) => { const pt = svg.createSVGPoint(); pt.x = x; pt.y = y; return pt.matrixTransform(inv); };
    const inverse = () => { const m = svg.getScreenCTM(); return m ? m.inverse() : null; };
    const zoomBy = (factor, at) => {
      const v = this._view || base;
      const f = at || { x: v.x + v.w / 2, y: v.y + v.h / 2 };
      this._view = netorbitZoomView(this._view, f, f, factor, base, zmax);
      apply();
    };
    if (ctl) {
      ctl.querySelector(".zin").addEventListener("click", () => zoomBy(1.6));
      ctl.querySelector(".zout").addEventListener("click", () => zoomBy(1 / 1.6));
      ctl.querySelector(".zfit").addEventListener("click", () => { this._view = null; apply(); });
    }
    svg.addEventListener("wheel", (ev) => {
      if (!(ev.ctrlKey || ev.metaKey)) return; // a plain wheel keeps scrolling the page
      const inv = inverse();
      if (!inv) return;
      ev.preventDefault();
      // A trackpad pinch arrives as many small deltas; a mouse wheel notch is capped to about 1.6x. Firefox can
      // report lines (1) or pages (2) instead of pixels.
      const dy = ev.deltaY * (ev.deltaMode === 1 ? 16 : ev.deltaMode === 2 ? window.innerHeight || 800 : 1);
      zoomBy(Math.exp(Math.max(-0.5, Math.min(0.5, -dy * 0.01))), toMap(ev.clientX, ev.clientY, inv));
    }, { passive: false });
    // Safari: a pinch over the map must not zoom the page as well, and two fingers must not scroll it.
    ["gesturestart", "gesturechange"].forEach((t) => svg.addEventListener(t, (ev) => ev.preventDefault()));
    svg.addEventListener("touchmove", (ev) => { if (ev.touches.length > 1 && ev.cancelable) ev.preventDefault(); }, { passive: false });
    // Fingers (or the mouse button) on the map right now, and the gesture they are making.
    const fingers = new Map();
    let g = null, lastTap = null;
    // A touch that starts on the map belongs to the map while the map takes touches: zoomed in, in Edit layout, or
    // mid-pinch. Dashboards that swipe between views (the swipe-navigation plugin, and anything else listening further
    // up the page) would otherwise read a one-finger pan as a swipe and change the view under the person's finger. At
    // the whole map a sideways swipe still reaches the page, and the card's header and legend always do.
    ["touchstart", "touchmove", "touchend", "touchcancel"].forEach((t) => svg.addEventListener(t, (ev) => {
      if (this._view || this._edit || (g && g.pinched)) ev.stopPropagation();
    }, { passive: true }));
    const mid = () => {
      const p = [...fingers.values()];
      return p.length > 1
        ? { x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2, d: Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y) }
        : { x: p[0].x, y: p[0].y, d: 0 };
    };
    // (Re)start the gesture from where the fingers are now: on the first touch and whenever a finger lands or lifts.
    const begin = () => {
      const inv = inverse();
      if (!inv) { g = null; return; }
      const m = mid();
      g = { view: this._view, inv, m, anchor: toMap(m.x, m.y, inv), moved: !!(g && g.moved), pinched: !!(g && g.pinched) || fingers.size > 1, captured: !!(g && g.captured) };
    };
    svg.addEventListener("pointerdown", (ev) => {
      if (this._drag || (ev.pointerType === "mouse" && ev.button !== 0)) return; // a device is being dragged
      if (!fingers.size) this._swallowClick = false;
      fingers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      if (fingers.size > 2) return;
      begin();
      this._zooming = Date.now();
    });
    svg.addEventListener("pointermove", (ev) => {
      if (!g || !fingers.has(ev.pointerId) || this._drag) return;
      // A mouse button released just outside the map before any capture was taken never reaches us as a pointerup.
      if (ev.pointerType === "mouse" && !(ev.buttons & 1)) { end(ev); return; }
      fingers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      const m = mid();
      if (!g.moved && Math.hypot(m.x - g.m.x, m.y - g.m.y) < 6 && Math.abs(m.d - g.m.d) < 6) return;
      g.moved = true;
      this._zooming = Date.now();
      // Keep the events coming when the pointer leaves the map. Touches are captured by their first target already,
      // and taking that capture over would end the pan, so only a mouse is captured here.
      if (!g.captured && ev.pointerType === "mouse") { g.captured = true; try { svg.setPointerCapture(ev.pointerId); } catch (e) { /* pointer gone */ } }
      const factor = g.m.d && m.d ? m.d / g.m.d : 1;
      this._view = netorbitZoomView(g.view, g.anchor, toMap(m.x, m.y, g.inv), factor, base, zmax);
      apply();
    });
    const end = (ev) => {
      if (!fingers.has(ev.pointerId)) return;
      fingers.delete(ev.pointerId);
      if (fingers.size) { begin(); return; } // one finger left after a pinch: carry on panning from here
      const acted = !!(g && (g.moved || g.pinched));
      const tap = !!g && !acted && ev.type === "pointerup" && !(ev.target.closest && ev.target.closest(".node"));
      this._swallowClick = acted;
      g = null;
      this._zooming = 0;
      if (tap) {
        // A second tap on the background within 350 ms zooms in there, or back out to the whole map.
        if (lastTap && ev.timeStamp - lastTap.t < 350 && Math.hypot(ev.clientX - lastTap.x, ev.clientY - lastTap.y) < 30) {
          lastTap = null;
          const inv = inverse();
          if (this._view) { this._view = null; apply(); } else if (inv) zoomBy(2.5, toMap(ev.clientX, ev.clientY, inv));
        } else lastTap = { t: ev.timeStamp, x: ev.clientX, y: ev.clientY };
      }
      // Draw whatever changed during the gesture, or arrived while a plain tap or press was holding updates back.
      if ((acted || this._held) && this._hass) { this._held = false; this.hass = this._hass; }
    };
    svg.addEventListener("pointerup", end);
    svg.addEventListener("pointercancel", end);
    // Only the svg's own capture ending counts. A device or hub circle losing its implicit touch capture bubbles up here too.
    svg.addEventListener("lostpointercapture", (ev) => { if (ev.target === svg) end(ev); });
    // A pan or pinch is not a tap on whatever node the finger started on.
    svg.addEventListener("click", (ev) => {
      if (!this._swallowClick) return;
      this._swallowClick = false;
      ev.stopPropagation();
      ev.preventDefault();
    }, true);
  }

  _tipHtml(n, hubs, col) {
    if (n.kind === "more") {
      const counts = {};
      n.members.forEach((m) => (counts[m.status] = (counts[m.status] || 0) + 1));
      return `<b>${noEsc(n.label)}</b><div>${Object.entries(counts).map(([s, c]) => `${c} ${(NO_STATUS[s] || NO_STATUS.unknown).label.toLowerCase()}`).join(", ")}</div><div style="color:#94a3b8">Tap to list them. Devices with problems are always shown on the map.</div>`;
    }
    if (n.kind === "internet") {
      const what = n.status === "online" ? "Public DNS servers are answering."
        : n.status === "stale" ? "Your router answers, but public DNS servers don't. Your internet connection looks down."
        : "NetOrbit can't tell right now: your router isn't answering either, or the check just started.";
      return `<b>Internet</b><div><span class="k">Status</span><span style="color:${col(n.status)}">${n.status === "online" ? "Up" : n.status === "stale" ? "Down" : "Unknown"}</span></div>` +
        `<div>${what}</div>` + (n.status === "online" && n.last_seen ? `<div><span class="k">Came up</span>${noRel(n.last_seen)}</div>` : "");
    }
    if (n.kind === "newhub") return `<b>New devices</b><div>Found on the network but not tracked yet, plus anything that might be a hub. Tap one to decide.</div>`;
    if (n.kind === "group") return `<b>${noEsc(n.label)}</b><div>NetOrbit does not know which access point or switch these use yet. Use Edit layout, the NetOrbit settings, or an AI assistant to place them.</div>`;
    const via = n.kind === "hub" ? (hubs[n.parent] ? hubs[n.parent].label : "") : (hubs[n.link] && hubs[n.link].kind === "hub" ? hubs[n.link].label : "");
    return `<b>${noEsc(n.label)}</b>` +
      (n.suggested ? `<div style="color:${NO_SUGGEST.light}">Might be a ${noEsc((n.suggested.type || "hub").replace("_", " "))}: ${noEsc((n.suggested.reasons || []).join(", "))}</div>` : "") +
      `<div><span class="k">Status</span><span style="color:${col(n.status)}">${(NO_STATUS[n.status] || NO_STATUS.unknown).label}</span>${n.sleepy ? " · sleeps" : ""}</div>` +
      (n.ip ? `<div><span class="k">IP</span>${noEsc(n.ip)}</div>` : "") +
      (n.mac ? `<div><span class="k">MAC</span>${noEsc(n.mac)}</div>` : "") +
      (n.vendor ? `<div><span class="k">Maker</span>${noEsc(n.vendor)}</div>` : "") +
      ((n.fqdn || n.hostname) && (n.fqdn || n.hostname) !== n.label ? `<div><span class="k">DNS name</span>${noEsc(n.fqdn || n.hostname)}</div>` : "") +
      (via ? `<div><span class="k">Via</span>${noEsc(via)}</div>` : "") +
      (n.port ? `<div><span class="k">Port</span>${noEsc(noPortText(n))}</div>` : "") +
      (n.managed_by ? `<div><span class="k">Managed by</span>${noEsc(noTrunc(n.managed_by, 40))}</div>` : "") +
      (n.kind === "device" && n.placement ? `<div><span class="k">Placed</span>${noEsc(NO_PLACEMENT[n.placement] || n.placement)}</div>` : "") +
      `<div><span class="k">Last seen</span>${n.status === "online" ? "now" : noRel(n.last_seen)}</div>` +
      this._dhcpTip(n);
  }

  _dhcpTip(n) {
    const c = n.ip_changes || 0;
    if (n.kind === "hub" && c >= 1) {
      return `<div class="tiptip">Its IP has changed ${c} time${c > 1 ? "s" : ""}. NetOrbit follows it by MAC address, but network gear works best with a DHCP reservation in your router.</div>`;
    }
    if (n.kind === "device" && c >= 2) {
      return `<div class="tiptip">Its IP has changed ${c} times. NetOrbit keeps your settings by MAC address, so nothing is lost. A DHCP reservation keeps the address steady if other things rely on it.</div>`;
    }
    return "";
  }

  // Move a device to a hub: draw it there straight away, then tell Home Assistant.
  _moveTo(n, hubKey) {
    if (!this._optimistic) this._optimistic = new Map();
    this._optimistic.set(n.key, { link: hubKey, t: Date.now() });
    const redraw = () => { this._sig = ""; if (this._hass) this.hass = this._hass; };
    this._call("assign_device", { device: [this._ref(n)], hub: hubKey.replace(/^hub:/, "") }).then((ok) => {
      // If the save failed, put the device back now; if the new placement never shows up, in 10 s.
      if (!ok) { this._optimistic.delete(n.key); redraw(); } else setTimeout(redraw, 10500);
    });
    this._sig = "";
    this.hass = this._hass;
  }

  _ref(n) {
    return (n.raw && (n.raw.mac || n.raw.ip)) || n.mac || n.ip || n.label;
  }

  _call(service, data) {
    const entryId = this._summaryEntry();
    if (entryId) data.config_entry_id = entryId;
    this._sig = "";
    return this._hass.callService("netorbit", service, data).then(() => true, (e) => {
      console.error("NetOrbit:", e);
      this._notify(`NetOrbit: ${(e && e.message) || e}`);
      return false;
    });
  }

  _notify(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }

  _openPop(html, ev, wrap, place, w = 250, h = 200) {
    this._liveDetails = null; // set again by _detailsPopup
    // Swap a popup that is already open for this one without redrawing the map. _closePop
    // redraws, which replaces the shadow DOM: the new popup would then be appended to the old,
    // detached tree while _popOpen stays set, and the card would stop updating until a reload.
    const old = wrap.querySelector(".pop");
    if (old) old.remove();
    const pop = document.createElement("div");
    pop.className = "pop";
    pop.innerHTML = html;
    wrap.appendChild(pop);
    place(pop, ev, w, h);
    this._fitPop(pop, wrap);
    this._popOpen = true;
    pop.querySelectorAll(".x").forEach((b) => b.addEventListener("click", () => this._closePop(wrap)));
    this._popAway(pop, wrap);
    return pop;
  }

  // Keep a menu inside the map: on a small phone it is narrower than the menu, and a tall menu (the device menu
  // has a Name field) is taller than the map, so it scrolls instead of hanging off the card.
  _fitPop(pop, wrap) {
    const W = wrap.clientWidth, H = wrap.clientHeight;
    if (!W || !H) return;
    const padX = pop.offsetWidth - pop.clientWidth + 24, padY = 24 + (pop.offsetHeight - pop.clientHeight);
    if (pop.offsetWidth > W - 8) pop.style.width = Math.max(120, W - 8 - padX) + "px";
    if (pop.offsetHeight > H - 8) { pop.style.maxHeight = Math.max(120, H - 8 - padY) + "px"; pop.style.overflowY = "auto"; }
    const left = Math.min(pop.offsetLeft, W - pop.offsetWidth - 4);
    const top = Math.min(pop.offsetTop, H - pop.offsetHeight - 4);
    pop.style.left = Math.max(4, left) + "px";
    pop.style.top = Math.max(4, top) + "px";
  }

  // The map doesn't update while a popup other than the details popup is open, so a popup must not stay open by
  // accident (a wall panel).
  // It closes on a tap outside it (a tap on another node opens that node's popup instead), on Escape, and after
  // NO_POP_IDLE_MS without a touch. A form with changes not yet saved ignores outside taps and the idle timer:
  // only Close, Escape or its own buttons end it. A popup that is no longer on the page (the card redrew under
  // it) closes on any tap and on the timer, so the map never stays frozen behind it.
  // `since`: when the popup was last touched, for the details popup opened again after a redraw, so redraws
  // don't restart the idle timer.
  _popAway(pop, wrap, since = 0) {
    if (this._popOff) this._popOff();
    let dirty = false;
    let timer = null;
    this._popLast = since || Date.now();
    const keep = () => pop.isConnected && dirty;
    const arm = () => {
      clearTimeout(timer);
      timer = setTimeout(() => { if (!keep()) this._closePop(wrap); }, Math.max(0, NO_POP_IDLE_MS - (Date.now() - this._popLast)));
    };
    const idle = () => { this._popLast = Date.now(); arm(); };
    // On the click, not the pointerdown: closing redraws the card, and a redraw between pointerdown and click
    // would replace the button under the finger and lose the tap (Share, Edit, the zoom buttons). The redraw
    // also waits until that click has been handled; see _closePop.
    const outside = (ev) => {
      const path = ev.composedPath ? ev.composedPath() : [];
      if (pop.isConnected && path.includes(pop)) return;
      if (keep() || path.some((el) => el && el.classList && el.classList.contains("node"))) return;
      this._closePop(wrap, true);
    };
    const esc = (ev) => { if (ev.key === "Escape") this._closePop(wrap); };
    const changed = () => { dirty = true; idle(); };
    // A press inside holds redraws (set hass) until its click has been handled; then the update that waited
    // goes through.
    const press = () => { this._popPressed = true; idle(); };
    const release = () => {
      if (!this._popPressed) return;
      setTimeout(() => {
        this._popPressed = false;
        if (this._popOpen && this._liveDetails && this._hass) this.hass = this._hass;
      }, 0);
    };
    const off = () => {
      clearTimeout(timer);
      document.removeEventListener("click", outside, true);
      document.removeEventListener("keydown", esc, true);
      document.removeEventListener("pointerup", release, true);
      document.removeEventListener("pointercancel", release, true);
      this._popPressed = false;
      if (this._popOff === off) this._popOff = null;
    };
    document.addEventListener("click", outside, true);
    document.addEventListener("keydown", esc, true);
    document.addEventListener("pointerup", release, true);
    document.addEventListener("pointercancel", release, true);
    pop.addEventListener("pointerdown", press);
    pop.addEventListener("keydown", idle);
    pop.addEventListener("input", changed);
    pop.addEventListener("change", changed);
    this._popOff = off;
    if (since) arm();
    else idle();
  }

  // `later`: redraw after the current event has been handled, and not at all if it opened another popup.
  _closePop(wrap, later = false) {
    if (this._popOff) this._popOff();
    this._liveDetails = null;
    const old = wrap.querySelector(".pop");
    if (old) old.remove();
    if (!this._popOpen) return;
    this._popOpen = false;
    this._sig = "";
    if (later) setTimeout(() => { if (!this._popOpen) this.hass = this._hass; }, 0);
    else this.hass = this._hass;
  }

  _hubOptions(hubs, current) {
    const real = hubs[current] && hubs[current].kind === "hub";
    return (real ? "" : `<option value="" selected disabled>Choose a hub…</option>`) +
      Object.values(hubs).filter((h) => h.kind === "hub")
        .sort((a, b) => String(a.label).localeCompare(String(b.label)))
        .map((h) => `<option value="${noEsc(h.key.replace(/^hub:/, ""))}" ${h.key === current ? "selected" : ""}>${noEsc(h.label)}</option>`).join("");
  }

  _devicePopup(n, ev, wrap, place, hubs) {
    const types = Object.entries(NO_HUB_TYPE).filter(([k]) => k !== "router").map(([k, v]) => `<option value="${k}" ${k === "access_point" ? "selected" : ""}>${v}</option>`).join("");
    // What tells two similar devices apart, shown whether or not the map shows addresses.
    const fact = (k, v) => (v ? `<div><span>${k}</span>${noEsc(v)}</div>` : "");
    const facts = fact("IP", n.ip) + fact("MAC", n.mac) + fact("Maker", n.vendor) + fact("Last seen", n.status === "online" ? "now" : noRel(n.last_seen));
    const pop = this._openPop(
      `<b>${noEsc(n.label)}</b><div class="muted">${noEsc(NO_PLACEMENT[n.placement] || "")}</div>` +
      `<div class="facts">${facts}</div>` +
      `<label>Name<input class="name" maxlength="${NO_NAME_MAX}" placeholder="Automatic name" value="${noEsc(n.label)}"></label>` +
      (noPrivateMac(n.mac) ? `<div class="note">This device uses a private MAC address. If it changes the address, the name may not stick.</div>` : "") +
      `<div class="row"><button class="go rename">Save name</button></div>` +
      `<label>Connects through<select class="hub">${this._hubOptions(hubs, n.link)}</select></label>` +
      `<div class="row"><button class="go move">Move</button>${n.placement === "manual" ? `<button class="reset">Automatic</button>` : ""}</div>` +
      `<label>Or this device is itself a<select class="type">${types}</select></label>` +
      `<div class="row"><button class="mk">Make it a hub</button><button class="x">Close</button></div>`,
      ev, wrap, place, 250, 430
    );
    const q = (s) => pop.querySelector(s);
    const rename = () => {
      const name = q(".name").value.trim().slice(0, NO_NAME_MAX);
      this._closePop(wrap);
      // Compare with the current name as the field shows it (trimmed and cut), so saving an untouched long name renames nothing.
      if (name !== String(n.label || "").trim().slice(0, NO_NAME_MAX)) this._rename(n, name);
    };
    q(".rename").addEventListener("click", rename);
    q(".name").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); rename(); } });
    q(".move").addEventListener("click", () => {
      const hub = q(".hub").value;
      if (!hub) { q(".hub").focus(); return; }
      this._closePop(wrap);
      this._moveTo(n, "hub:" + hub);
    });
    if (q(".reset")) q(".reset").addEventListener("click", () => { this._closePop(wrap); this._call("reset_placement", { device: [this._ref(n)] }); });
    q(".mk").addEventListener("click", () => { const t = q(".type").value; this._closePop(wrap); this._call("confirm_hub", { device: this._ref(n), type: t }); });
  }

  // Name a device. The name is NetOrbit's own, keyed by MAC address: it follows the device across IP changes, it is
  // what backups, services and AI assistants see, and the sensor's Home Assistant name follows it by itself. The card
  // never creates a Home Assistant entity name. Only when someone already set one in the entity settings (it wins
  // over NetOrbit's name on the map) is it updated too, so the new name shows. An empty name clears both.
  _rename(n, name) {
    const data = { name };
    if (n.mac) data.mac = n.mac;
    else if (n.ip) data.ip = n.ip;
    else { this._notify("This device has no MAC or IP address to name it by."); return Promise.resolve(false); }
    return this._call("track_device", data).then((ok) => {
      if (!ok || !n.entity || !n.reg_name) return ok;
      return this._hass.callWS({ type: "config/entity_registry/update", entity_id: n.entity, name: name || null }).then(() => true, (e) => {
        console.error("NetOrbit:", e);
        this._notify(`NetOrbit saved the name, but the name set in Home Assistant's entity settings was not changed: ${(e && e.message) || e}`);
        return false;
      });
    });
  }

  // Hubs a hub can hang off: the router and every other real hub, except itself and the hubs below it.
  _parentOptions(n, hubs, root) {
    const below = (h) => {
      let cur = h, guard = 0;
      while (cur && guard++ < 100) {
        if (cur.key === n.key) return true;
        cur = hubs[cur.parent];
      }
      return false;
    };
    const list = Object.values(hubs).filter((h) => h.kind === "hub" && !below(h))
      .sort((a, b) => (a.key === root ? -1 : b.key === root ? 1 : String(a.label).localeCompare(String(b.label))));
    const now = hubs[n.parent] && list.indexOf(hubs[n.parent]) >= 0 ? n.parent : root;
    // Two hubs with the same name get their address added, so they can be told apart.
    const seen = {};
    list.forEach((h) => { const k = String(h.label).toLowerCase(); seen[k] = (seen[k] || 0) + 1; });
    const text = (h) => (seen[String(h.label).toLowerCase()] > 1 ? `${h.label} (${h.ip || h.key.replace(/^hub:/, "")})` : h.label);
    return { now, html: list.map((h) => `<option value="${noEsc(h.key.replace(/^hub:/, ""))}" ${h.key === now ? "selected" : ""}>${noEsc(text(h))}</option>`).join("") };
  }

  _hubPopup(n, ev, wrap, place, isRoot, hubs, root) {
    const cur = NO_HUB_TYPE[n.hub_type] ? n.hub_type : "other";
    const par = isRoot ? null : this._parentOptions(n, hubs, root);
    const types = Object.entries(NO_HUB_TYPE).filter(([k]) => k !== "router" || isRoot)
      .map(([k, v]) => `<option value="${k}" ${k === cur ? "selected" : ""}>${v}</option>`).join("");
    const pop = this._openPop(
      `<b>${noEsc(n.label)}</b><div class="muted">${noEsc(NO_HUB_TYPE[n.hub_type] || "Hub")}</div>` +
      `<label>Name<input class="name" value="${noEsc(n.label)}"></label>` +
      (isRoot ? "" : `<label>Type<select class="type">${types}</select></label>`) +
      (isRoot ? "" : `<label>Connected to<select class="parent">${par.html}</select></label>`) +
      `<div class="row"><button class="go save">Save</button>${isRoot ? "" : `<button class="warn rm">Remove</button>`}<button class="x">Close</button></div>`,
      ev, wrap, place, 250, isRoot ? 160 : 270
    );
    const q = (s) => pop.querySelector(s);
    q(".save").addEventListener("click", () => {
      const name = q(".name").value.trim();
      const type = q(".type") ? q(".type").value : cur;
      const parent = q(".parent") ? q(".parent").value : "";
      this._closePop(wrap);
      const data = { hub: n.key.replace(/^hub:/, "") };
      if (name && name !== n.label) data.name = name;
      if (type !== cur) data.type = type;
      if (par && parent && "hub:" + parent !== par.now) data.parent = parent;
      if (data.name || data.type || data.parent) this._call("update_hub", data);
    });
    if (q(".rm")) q(".rm").addEventListener("click", () => { this._closePop(wrap); this._call("remove_hub", { hub: n.key.replace(/^hub:/, "") }); });
  }

  _suggestPopup(n, ev, wrap, place) {
    const s = n.suggested;
    const pop = this._openPop(
      `<b>${noEsc(n.label)}</b><div class="muted">NetOrbit thinks this is a ${noEsc((s.type || "hub").replace("_", " "))} because it is ${noEsc((s.reasons || []).join(", "))}.</div>` +
      `<div class="row"><button class="go yes">It's a hub</button><button class="no">Not a hub</button></div><div class="row"><button class="x">Close</button></div>`,
      ev, wrap, place, 250, 170
    );
    const q = (sel) => pop.querySelector(sel);
    q(".yes").addEventListener("click", () => { this._closePop(wrap); this._call("confirm_hub", { device: s.key, type: s.type || "access_point" }); });
    q(".no").addEventListener("click", () => { this._closePop(wrap); this._call("dismiss_hub", { device: s.key }); });
  }

  // A device was dropped on a suggested hub: confirm it as a hub and move the device under it in one step.
  _dropOnSuggestPopup(target, moving, ev, wrap, place) {
    const s = target.suggested;
    const want = s.type && NO_HUB_TYPE[s.type] ? s.type : "access_point";
    const types = Object.entries(NO_HUB_TYPE).filter(([k]) => k !== "router").map(([k, v]) => `<option value="${k}" ${k === want ? "selected" : ""}>${v}</option>`).join("");
    const pop = this._openPop(
      `<b>Make ${noEsc(target.label)} a hub?</b><div class="muted">${noEsc(moving.label)} will be placed under it.</div>` +
      `<label>It is a<select class="type">${types}</select></label>` +
      `<div class="row"><button class="go yes">Make hub and move</button><button class="x">Cancel</button></div>`,
      ev, wrap, place, 260, 170
    );
    const q = (sel) => pop.querySelector(sel);
    q(".yes").addEventListener("click", () => {
      const t = q(".type").value;
      this._closePop(wrap);
      this._call("confirm_hub", { device: s.key, type: t, assign: [this._ref(moving)] });
    });
  }

  _newPopup(n, ev, wrap, place) {
    const admin = this._isAdmin();
    const pop = this._openPop(
      `<b>${noEsc(n.label)}</b><div class="muted">${noEsc(n.ip || "")} ${noEsc(n.vendor || "")}</div>` +
      (admin
        ? `<div class="row"><button class="go track">Track</button><button class="ign">Ignore</button><button class="x">Close</button></div>`
        : `<div class="muted" style="margin-top:8px">An admin can track or ignore this device.</div><div class="row"><button class="x">Close</button></div>`),
      ev, wrap, place, 250, 120
    );
    const q = (s) => pop.querySelector(s);
    if (q(".track")) q(".track").addEventListener("click", () => { this._closePop(wrap); this._call("track_device", { mac: n.raw.mac || undefined, ip: n.raw.ip || undefined }); });
    if (q(".ign")) q(".ign").addEventListener("click", () => { this._closePop(wrap); this._call("ignore_device", { mac: n.raw.mac || undefined, ip: n.raw.ip || undefined }); });
  }

  _morePopup(n, ev, wrap, place) {
    const rows = n.members.map((m) => `<div class="mrow" data-e="${noEsc(m.entity || "")}"><i style="background:${(NO_STATUS[m.status] || NO_STATUS.unknown).color}"></i>${noEsc(m.label)}<span>${noEsc(m.ip || "")}</span></div>`).join("");
    const pop = this._openPop(`<b>${noEsc(n.label)}</b><div class="mlist">${rows}</div><div class="row"><button class="x">Close</button></div>`, ev, wrap, place, 260, 340);
    pop.querySelectorAll(".mrow[data-e]").forEach((r) => r.addEventListener("click", () => {
      if (!r.dataset.e) return;
      this._closePop(wrap);
      this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: r.dataset.e }, bubbles: true, composed: true }));
    }));
  }

  // Everything NetOrbit knows about a hub or device, and (for admins) its name and free text to edit.
  // `keep`: the state of the same popup before a redraw (see _detailsState), to open it again where it was.
  _detailsPopup(n, ev, wrap, place, hubs, all, col, keep = null) {
    const admin = this._isAdmin();
    const dns = n.fqdn || n.hostname;
    const via = n.kind === "hub" ? (hubs[n.parent] ? hubs[n.parent].label : "") : (hubs[n.link] && hubs[n.link].kind === "hub" ? hubs[n.link].label : "");
    const row = (k, v) => (v ? `<span class="k">${noEsc(k)}</span><span class="v">${v}</span>` : "");
    const link = noLink(n.managed_by, all);
    const managed = !n.managed_by ? "" :
      link.kind === "url" ? `<a href="${noEsc(link.href)}" target="_blank" rel="noopener noreferrer">${noEsc(n.managed_by)}</a>` :
      link.kind === "node" ? `<a href="#" class="jump" data-key="${noEsc(link.key)}">${noEsc(n.managed_by)}</a> <span class="muted">on this map</span>` :
      noEsc(n.managed_by);
    const fields = Object.entries(n.fields || {}).map(([k, v]) => row(k, noEsc(v))).join("");
    const topology = this._hass?.states?.[n.entity]?.attributes;
    const what = n.kind === "hub" ? ({ firewall: "Firewall", isp: "ISP", gateway: "Configured gateway" }[topology?.topology_role] || NO_HUB_TYPE[n.hub_type] || "Hub") : "Device";
    const hasPorts = netorbitHasPorts(n);
    const portButton = hasPorts || topology?.interfaces?.length || topology?.relationship_evidence || topology?.topology_collections;
    const html =
      `<b>${noEsc(n.label)}</b><div class="muted">${noEsc(what)} · <span style="color:${col(n.status)}">${(NO_STATUS[n.status] || NO_STATUS.unknown).label}</span>${n.sleepy ? " · allowed to sleep" : ""}</div>` +
      `<div class="kv">${row("DNS name", dns && dns !== n.label ? noEsc(dns) : "")}${row("IP", noEsc(n.ip))}${row("MAC", noEsc(n.mac))}${row("Maker", noEsc(n.vendor))}</div>` +
      `<div class="sec">Connection</div><div class="kv">${row("Via", noEsc(via))}${n.port ? row("Reported port", noEsc(noPortText(n))) : ""}${n.kind === "device" ? row("Placed", noEsc(NO_PLACEMENT[n.placement] || n.placement || "")) : ""}</div>` +
      (managed || fields ? `<div class="sec">Fields</div><div class="kv">${row("Managed by", managed)}${fields}</div>` : "") +
      `<div class="sec">History</div><div class="kv">${row("First seen", n.first_seen ? noEsc(noRel(n.first_seen)) : "")}${row("Last seen", n.status === "online" ? "now" : noEsc(noRel(n.last_seen)))}${n.ip_changes ? row("IP changes", String(n.ip_changes)) : ""}</div>` +
      `<div class="row">${admin ? `<button class="go ed">Edit</button>` : ""}${portButton ? `<button class="pv">${hasPorts ? "Ports" : topology?.interfaces?.length ? "Interfaces" : "Port evidence"}</button>` : ""}${n.entity ? `<button class="info">More info</button>` : ""}<button class="x">Close</button></div>`;
    const pop = this._openPop(html, ev, wrap, place, 320, 360);
    pop.classList.add("det");
    this._liveDetails = { key: n.key, ev };
    if (keep) {
      if (keep.left) pop.style.left = keep.left;
      if (keep.top) pop.style.top = keep.top;
      pop.scrollTop = keep.scroll || 0;
      this._popAway(pop, wrap, keep.touched);
    }
    const q = (s) => pop.querySelector(s);
    if (q(".info")) q(".info").addEventListener("click", () => {
      this._closePop(wrap);
      this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: n.entity }, bubbles: true, composed: true }));
    });
    if (q(".jump")) q(".jump").addEventListener("click", (e) => {
      e.preventDefault();
      const target = all[q(".jump").dataset.key];
      if (!target) { this._closePop(wrap); return; }
      const el = this.shadowRoot.querySelector(`.node[data-key="${CSS.escape(target.key)}"]`);
      if (el) { el.classList.add("hot"); setTimeout(() => el.classList.remove("hot"), 1800); }
      this._detailsPopup(target, ev, wrap, place, hubs, all, col);
    });
    if (q(".ed")) q(".ed").addEventListener("click", () => this._detailsEdit(n, ev, wrap, place, hubs, all, col));
    if (q(".pv")) q(".pv").addEventListener("click", () => this._portsPopup(n, ev, wrap, place, hubs, all, col));
  }

  // ------------------------------------------------------------------ switch ports

  // A switch's ports, drawn like its front panel: odd ports on top, even below, as most switches number them.
  // Tapping a port highlights the existing map associations and shows the source observations.
  _portsPopup(n, ev, wrap, place, hubs, all, col) {
    const ports = netorbitPortView(n, all, hubs);
    // Read the current sensor attributes even when the layout signature hasn't changed.
    const topology = () => this._hass?.states?.[n.entity]?.attributes || {};
    const observations = () => (topology().relationship_evidence || []).filter((r) => !r.context?.layer);
    const interfaces = () => topology().interfaces || [];
    const failure = () => {
      const failed = Object.entries(topology().topology_collections || {}).filter(([s, v]) => NO_TOPOLOGY_SOURCE[s] && v.status === "failed");
      return failed.length ? `<div class="muted">Last read failed · ${noEsc(failed.map(([s]) => NO_TOPOLOGY_SOURCE[s]).join(", "))}</div>` : "";
    };
    const other = observations().filter((r) => r.local_port == null);
    const otherEvidence = other.length
      ? `<details class="pinfo"><summary>Evidence without a port button (${other.length})</summary>${noPortEvidence(other, all, true)}</details>`
      : "";
    const many = ports.length > 8;
    const cell = (q) => {
      const b = q.node && noSpeed(q.speed);
      const cls = q.state === "down" ? "down" : q.state === "used" ? "up" : q.state === "learned" ? "unk" : q.state === "idle" ? "idle" : "unk";
      const bg = cls === "up" ? (b ? b.color : NO_STATUS.online.color) : "";
      const tip = `Port ${noPortTitle(q.port, q.name)}${q.alias ? ` "${q.alias}"` : ""}${q.speed ? ` · ${noSpeedText(q.speed)}` : ""}${q.uplink ? " · uplink" : ""}`;
      return `<button class="pt ${cls}" data-p="${q.port}" title="${noEsc(tip)}" aria-label="${noEsc(tip)}"${bg ? ` style="background:${bg};border-color:${bg}"` : ""}>` +
        `${noEsc(q.label || q.port)}${q.uplink ? `<span class="ul">▲</span>` : ""}</button>`;
    };
    const keys = `<div class="keys"><span><i style="background:${NO_STATUS.online.color}"></i>In use</span>` +
      `<span><i style="border:1.5px solid rgba(52,211,153,.6)"></i>Link up, nothing tracked</span>` +
      `<span><i style="border:1.5px dashed rgba(148,163,184,.7)"></i>Unknown device(s)</span>` +
      `<span><i style="background:#111827;border:1px solid #334155"></i>Down</span><span><b style="color:#fbbf24">▲</b> Uplink</span></div>`;
    const body = ports.length
      ? `<div class="face"><div class="grid" style="--rows:${many ? 2 : 1}">${ports.map(cell).join("")}</div>${keys}</div>` +
        `<div class="pinfo">Tap a port to see its topology evidence.</div>`
      : `<div class="muted" style="margin-top:8px">${n.hub_type === "switch" && !topology().topology_collections
        ? "NetOrbit can't read this switch's ports. Turn on SNMP on the switch (read only) and in NetOrbit's settings, and they show here after the next scan."
        : "No port inventory available."}</div>`;
    const count = interfaces().length;
    const search = ports.length || count ? `<input class="iface-search" type="search" placeholder="Search ports and interfaces" aria-label="Search ports and interfaces">` : "";
    const inventory = count ? `<details class="pinfo iface-list"><summary>Interfaces (${count})</summary><div class="iface-results"></div></details>` : "";
    const html = `<b>${noEsc(n.label)}</b><div class="muted">${noEsc(NO_HUB_TYPE[n.hub_type] || "Hub")} · ${ports.length} port${ports.length === 1 ? "" : "s"}` +
      ` · <span style="color:${col(n.status)}">${noEsc(noStatusLabel(n.status, this._model_ && this._model_.labels))}</span></div>${failure()}${search}${body}${inventory}${otherEvidence}` +
      `<div class="row"><button class="det">Details</button><button class="x">Close</button></div>`;
    const pop = this._openPop(html, ev, wrap, place, many ? 440 : 300, 300);
    pop.classList.add("ports");
    this._fitPop(pop, wrap);
    // Docked in the corner of the map furthest from the switch, so the map stays in view for the highlights.
    this._dockPop(pop, wrap, [n.key]);
    const q = (sel) => pop.querySelector(sel);
    q(".det").addEventListener("click", () => { this._highlight(null); this._detailsPopup(n, ev, wrap, place, hubs, all, col); });
    const info = q(".pinfo");
    const buttons = pop.querySelectorAll("button.pt");
    const input = q(".iface-search");
    const filter = (query) => {
      const inventory = interfaces();
      const matches = inventory.filter((iface) => noInterfaceMatches(iface, query));
      const matchingPorts = new Set(matches.flatMap((iface) => iface.legacy_ports || []));
      const portByNumber = new Map(ports.map((port) => [String(port.port), port]));
      buttons.forEach((b) => { b.hidden = !matchingPorts.has(Number(b.dataset.p)) && !noInterfaceMatches(portByNumber.get(b.dataset.p), query); });
      const results = q(".iface-results");
      if (!count || !results) return;
      results.innerHTML = matches.slice(0, 24).map((iface) => {
        const rows = observations().filter((r) => r.context?.interface_id === iface.id && r.local_port == null);
        return `<details><summary>${noEsc(iface.name || `Interface ${iface.if_index}`)}</summary>` +
          `<div class="muted">${noInterfaceDetails(iface)}</div>${noPortEvidence(rows, all)}</details>`;
      }).join("") + (matches.length > 24 ? `<div class="muted">Showing 24 of ${matches.length}. Search to narrow the list.</div>`
        : !matches.length ? `<div class="muted">No matching interfaces.</div>` : "");
      if (query.trim()) q(".iface-list").open = true;
    };
    if (search) {
      input.addEventListener("input", () => filter(input.value));
      filter("");
    }
    buttons.forEach((b) => b.addEventListener("click", () => {
      const port = ports.find((x) => String(x.port) === b.dataset.p);
      if (!port) return;
      pop.querySelectorAll("button.pt.sel").forEach((x) => x.classList.remove("sel"));
      b.classList.add("sel");
      const shown = this._highlight(n.key, port.targets, port.lines);
      // Move out of the way if what lit up is under the panel.
      if (port.targets.length) this._dockPop(pop, wrap, port.targets.concat([n.key]), true);
      const row = (k) => {
        const t = all[k] || hubs[k];
        if (!t) return "";
        const off = shown.missing.indexOf(k) >= 0 ? ` <span class="muted">(not on the map right now)</span>` : "";
        return `<div class="mrow" data-k="${noEsc(k)}"><i style="background:${col(t.status)}"></i>${noEsc(t.label)}${off}<span>${noEsc(t.kind === "hub" ? (NO_HUB_TYPE[t.hub_type] || "Hub") : (t.ip || ""))}</span></div>`;
      };
      const head = `<div class="t">Port ${noEsc(noPortTitle(port.port, port.name))}</div>` +
        `<div class="muted">${[port.state === "down" ? "Link down" : port.up === true ? "Link up" : "", port.speed ? noSpeedText(port.speed) : "", port.alias ? `"${noEsc(port.alias)}"` : ""].filter(Boolean).join(" · ")}</div>`;
      const details = interfaces().filter((iface) => iface.legacy_ports?.includes(port.port))
        .map((iface) => `<div class="muted">${noInterfaceDetails(iface)}</div>`).join("");
      let what;
      const rows = observations().filter((r) => r.local_port === port.port);
      if (port.targets.length) what = `<div class="muted">${port.uplink ? "Uplink in map layout" : "Associated map nodes"}</div>${port.targets.map(row).join("")}`;
      else if (port.macs && !rows.length) what = `<div class="muted">${port.macs} learned MAC address${port.macs === 1 ? "" : "es"}</div>`;
      else what = "";
      info.innerHTML = head + details + what + (noPortEvidence(rows, all) || `<div class="muted">Connectivity unknown</div>`);
      info.querySelectorAll(".mrow[data-k]").forEach((r) => r.addEventListener("click", () => {
        const t = all[r.dataset.k];
        if (!t) return;
        this._highlight(null);
        this._detailsPopup(t, ev, wrap, place, hubs, all, col);
      }));
    }));
  }

  // Put a popup in the corner of the map furthest from some nodes. `onlyIfCovering`: leave it where it is unless
  // it covers one of them.
  _dockPop(pop, wrap, keys, onlyIfCovering) {
    const svg = this.shadowRoot.querySelector("svg.map");
    if (!svg || !wrap.getBoundingClientRect) return;
    const W = wrap.clientWidth, H = wrap.clientHeight, w = pop.offsetWidth, h = pop.offsetHeight;
    if (!W || !H || !w || !h) return;
    const box = wrap.getBoundingClientRect();
    const pts = [];
    keys.forEach((k) => {
      const el = svg.querySelector(`.node[data-key="${typeof CSS !== "undefined" && CSS.escape ? CSS.escape(k) : k}"] circle.disc`);
      if (!el) return;
      const r = el.getBoundingClientRect();
      pts.push({ x: r.left + r.width / 2 - box.left, y: r.top + r.height / 2 - box.top, r: r.width / 2 + 6 });
    });
    if (!pts.length) return;
    const covers = (x, y) => pts.some((p) => p.x + p.r > x && p.x - p.r < x + w && p.y + p.r > y && p.y - p.r < y + h);
    if (onlyIfCovering && !covers(pop.offsetLeft, pop.offsetTop)) return;
    const corners = [[6, 6], [W - w - 6, 6], [6, H - h - 6], [W - w - 6, H - h - 6]].map(([x, y]) => [Math.max(4, x), Math.max(4, y)]);
    const score = ([x, y]) => (covers(x, y) ? -1e9 : 0) + Math.min(...pts.map((p) => Math.hypot(p.x - (x + w / 2), p.y - (y + h / 2))));
    const best = corners.reduce((a, c) => (score(c) > score(a) ? c : a));
    pop.style.left = best[0] + "px";
    pop.style.top = best[1] + "px";
  }

  // Light up nodes and the lines to them, dimming the rest of the map. `src` (the switch) stays lit too. A node
  // that isn't on the map right now (folded into "+N more", or outside the branch on show) lights up its bubble
  // instead, and is reported back in `missing`. null clears the highlight.
  _highlight(src, keys, lines) {
    const svg = this.shadowRoot && this.shadowRoot.querySelector && this.shadowRoot.querySelector("svg.map");
    const out = { missing: [] };
    if (!svg) return out;
    svg.classList.remove("hl-on");
    svg.querySelectorAll(".hl, .hlsrc").forEach((el) => el.classList.remove("hl", "hlsrc"));
    svg.querySelectorAll(".hlring").forEach((el) => el.remove());
    if (!src) return out;
    const esc = (k) => (typeof CSS !== "undefined" && CSS.escape ? CSS.escape(k) : String(k).replace(/["\\]/g, "\\$&"));
    const nodeEl = (k) => svg.querySelector(`.node[data-key="${esc(k)}"]`);
    const firstNode = svg.querySelector(".node");
    const lift = (k) => {
      const lk = svg.querySelector(`path.lk[data-k="${esc(k)}"]`);
      if (!lk) return false;
      lk.classList.add("hl");
      // Drawn last among the lines, so it sits on top of the others but still under the icons.
      if (firstNode) svg.insertBefore(lk, firstNode);
      return true;
    };
    svg.classList.add("hl-on");
    const s = nodeEl(src);
    if (s) s.classList.add("hlsrc");
    (keys || []).forEach((k) => {
      let el = nodeEl(k);
      if (!el) {
        // Folded into a "+N more" bubble on its hub.
        const d = this._model_ && this._model_.devices.find((x) => x.kind === "more" && (x.members || []).some((m) => m.key === k));
        el = d ? nodeEl(d.key) : null;
        out.missing.push(k);
        if (el) lift(d.key);
      }
      if (!el) return;
      el.classList.add("hl");
      const c = el.querySelector("circle.disc");
      if (c) {
        const ring = document.createElementNS("http://www.w3.org/2000/svg", "circle");
        ring.setAttribute("class", "hlring");
        ring.setAttribute("cx", c.getAttribute("cx"));
        ring.setAttribute("cy", c.getAttribute("cy"));
        ring.setAttribute("r", String(Number(c.getAttribute("r")) + 9));
        el.appendChild(ring);
      }
    });
    (lines || []).forEach(lift);
    return out;
  }

  // What a redraw needs to open the details popup again: which node, where the popup was, how far it was scrolled
  // and when it was last touched.
  _detailsState() {
    if (!this._liveDetails) return null;
    const c = this._detailsCtx;
    const pop = c && c.wrap.querySelector(".pop");
    return {
      key: this._liveDetails.key, ev: this._liveDetails.ev, touched: this._popLast,
      left: pop ? pop.style.left : "", top: pop ? pop.style.top : "", scroll: pop ? pop.scrollTop : 0,
    };
  }

  // After a redraw, the details popup again from the new data. A node no longer on the map closes it.
  _reopenDetails(s) {
    const c = this._detailsCtx;
    const n = c && c.wrap.isConnected && c.all[s.key];
    if (!n) {
      if (this._popOff) this._popOff();
      this._popOpen = false;
      this._liveDetails = null;
      return;
    }
    this._detailsPopup(n, s.ev, c.wrap, c.place, c.hubs, c.all, c.col, s);
  }

  _detailsEdit(n, ev, wrap, place, hubs, all, col) {
    const text = Object.entries(n.fields || {}).map(([k, v]) => `${k}: ${v}`).join("\n");
    const pop = this._openPop(
      `<b>Edit ${noEsc(n.label)}</b>` +
      `<label>Name<input class="name" ${n.kind === "device" ? `maxlength="${NO_NAME_MAX}" placeholder="Automatic name" ` : ""}value="${noEsc(n.label)}"></label>` +
      `<label>Managed by<input class="mb" value="${noEsc(n.managed_by || "")}" placeholder="A link, or the name of a hub or device on the map"></label>` +
      `<label>Extra fields, one per line as Label: value<textarea class="fx" rows="4" placeholder="Location: Garage&#10;Serial: ABC123">${noEsc(text)}</textarea></label>` +
      `<div class="err"></div>` +
      `<div class="row"><button class="go save">Save</button><button class="back">Back</button><button class="x">Close</button></div>`,
      ev, wrap, place, 320, 360
    );
    pop.classList.add("det");
    const q = (s) => pop.querySelector(s);
    q(".back").addEventListener("click", () => {
      this._detailsPopup(n, ev, wrap, place, hubs, all, col);
      // Catch up on updates held while the form was open; the redraw opens the details again from them.
      if (this._hass) this.hass = this._hass;
    });
    q(".save").addEventListener("click", () => {
      let fields;
      try { fields = noParseFields(q(".fx").value); } catch (e) { q(".err").textContent = e.message; return; }
      // The box shows every field, so what is missing now has been removed.
      const data = { managed_by: q(".mb").value.trim(), fields: Object.assign(Object.fromEntries(Object.keys(n.fields || {}).map((k) => [k, null])), fields) };
      const name = q(".name").value.trim().slice(0, NO_NAME_MAX);
      const renamed = name !== String(n.label || "").trim().slice(0, NO_NAME_MAX);
      if (n.kind === "hub") {
        data.hub = n.key.replace(/^hub:/, "");
        if (name && name !== n.label) data.name = name;
      } else data.device = this._ref(n);
      this._closePop(wrap);
      const saved = this._call(n.kind === "hub" ? "update_hub" : "update_device", data);
      // A device is renamed the same way as from its menu in Edit layout: an empty name goes back to the automatic
      // one, and a name set in Home Assistant's entity settings (it wins on the map) changes too.
      if (n.kind === "device" && renamed) saved.then((ok) => ok && this._rename(n, name));
    });
  }

  _summaryEntry() {
    const s = this._entities().find((x) => x.attributes.kind === "summary");
    return s ? s.attributes.config_entry_id : undefined;
  }
}

// Define the card in whatever registry window.customElements is right now. Home Assistant 2026.10 and older
// can run this file before the app swaps in its scoped custom element registry, which hides a define made
// earlier ("Custom element doesn't exist"). Defining again once the app's own <home-assistant> element is
// defined puts the card in the registry the app actually uses.
function noDefine() {
  const reg = window.customElements;
  if (!reg.get("netorbit-card")) reg.define("netorbit-card", NetOrbitCard);
}
noDefine();
if (window.customElements.whenDefined) {
  window.customElements.whenDefined("home-assistant").then(noDefine).catch((e) => console.warn("NetOrbit: card define failed", e));
}
window.customCards = window.customCards || [];
if (!window.customCards.find((c) => c.type === "netorbit-card")) {
  window.customCards.push({
    type: "netorbit-card",
    name: "NetOrbit",
    description: "Live radial map of your network from the NetOrbit integration.",
    preview: false,
    documentationURL: "https://github.com/cyberconsecurity/netorbit",
  });
}
if (typeof module !== "undefined") module.exports = { NetOrbitCard, noLayoutKey, noPortTitle, netorbitLayout, netorbitBalloonLayout, netorbitTreeLayout, netorbitSeparate, netorbitLiveStatus, netorbitPortView, netorbitHasPorts, noSpeed, noSpeedText, noMinutes, netorbitFocus, noGroupFor, noHeight, netorbitZoomView, netorbitScanMode, netorbitScanText, shareModel, netorbitShareSvg, netorbitDraw, netorbitRevealNode, netorbitRevealGlobal, noPartialPath, noShareType, noFramePump, noPrivateMac, noLink, noParseFields, netorbitAtlasRows, noAtlasDetail, noAtlasLinks, netorbitEvidenceGraph, netorbitEvidenceLayout, netorbitEvidenceSvg, netorbitVirtualGraph };
console.info("%c NETORBIT %c " + NETORBIT_VERSION, "color:#0b1220;background:#34d399;font-weight:700", "color:#34d399");
