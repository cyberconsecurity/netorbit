/* NetOrbit card for Home Assistant
 * Draws a live radial map from the NetOrbit integration's sensors.
 * https://github.com/the-scott-davis/netorbit  (MIT)
 */
const NETORBIT_VERSION = "2026.12.0rc34";

const NO_STATUS = {
  online: { color: "#34d399", label: "Online" },
  recent: { color: "#fbbf24", label: "Seen recently" },
  stale: { color: "#f87171", label: "Not seen" },
  // With offline colors on (the default), a device that stops answering is orange ("offline") and turns red
  // ("gone") once it hasn't been seen for offline_minutes (60 by default): a warning that escalates. See
  // netorbitLiveStatus.
  offline: { color: "#fb923c", label: "Offline" },
  gone: { color: "#ef4444", label: "Offline 1 h+" },
  // A device allowed to sleep that isn't answering. It may be off, asleep or ignoring pings: no cause for alarm.
  asleep: { color: "#64748b", label: "Asleep or off" },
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
  fortigate_policies: "FortiGate policy interfaces", fortigate_virtual_ips: "FortiGate port forwards", fortigate_virtual_ip_groups: "FortiGate port forward groups", fortigate_interfaces: "FortiGate interfaces", fortigate_lldp: "FortiGate LLDP",
  fortigate_arp: "FortiGate ARP", fortiswitch_status: "FortiSwitch status",
  fortiswitch_detected_device: "FortiSwitch detected devices", manual_cabling: "Manual verification",
  atlas_identity: "Identity matching", utmstack_alerts: "UTMStack alerts", security_detections: "Security detections",
  manual_site: "Administrator site record", site_adjacency: "Current topology evidence", manual_span: "Administrator SPAN record",
};

const NO_ATLAS_VIEWS = {
  overview: "Overview", physical: "Physical", logical: "Logical", virtual: "Virtual",
  wireless: "Wireless", monitoring: "TAP/Monitoring", performance: "Performance", security: "Security",
};
const NO_ATLAS_GRAPHS = ["physical", "monitoring", "virtual", "wireless"];
const NO_ATLAS_LABELS = {
  protocol_adjacency: "Protocol adjacency", physical_cabling: "Verified cabling", map_placement: "Placement on the map",
  mac_reachability: "MAC reachability", ip_reachability: "IP reachability", unknown: "Connectivity unknown",
  aggregate_membership: "Aggregate membership", interface_configuration: "Configured interface",
  zone_membership: "Zone membership", policy_relationship: "Firewall policy configuration", route: "Route", wan_next_hop: "Candidate WAN next hop",
  hardware_switch_membership: "Hardware-switch membership", site_membership: "Site membership", vpn_tunnel: "VPN configuration",
  span_observation: "Administrator-confirmed SPAN",
  virtual_host: "Proxmox host", guest_placement: "Guest placement", virtual_host_interface: "Host interface",
  virtual_interface: "Configured guest interface", wireless_association: "Wireless association",
  tap_port: "TAP port", tap_forwarding: "Inline forwarding", monitor_copy: "Monitor copy",
  interface_inventory: "Reported physical interface",
  management_address: "Reported management address",
  monitor_cabling: "Capture cabling", visibility_gap: "Visibility gap", monitoring_host: "Zabbix host",
  monitoring_problem: "Zabbix problem", monitoring_event: "Zabbix event", monitoring_map: "Zabbix map",
  monitoring_metric: "Zabbix metric", interface_counters: "Interface counters",
  virtual_bridge_membership: "Configured virtual membership", capture_path: "Configured capture path",
  capture_delivery: "Observed packet delivery", application_ingestion: "Receiver ingestion",
  capture_telemetry: "Capture telemetry", unifi_port: "UniFi port", unifi_device: "UniFi device",
  controller_uplink: "Controller-reported uplink", controller_client_port: "Client learned on port",
  identity_match: "Identity match", security_detection: "Security detection",
};
const NO_ZABBIX_SEVERITY = ["Unclassified", "Information", "Warning", "Average", "High", "Disaster"];
const NO_ATLAS_ROLES = {
  gateway: "Gateway", firewall: "Firewall", router: "Router", switch: "Switch",
  access_point: "Access point", endpoint: "Endpoint", isp: "ISP", remote_site: "Remote site", remote_gateway: "Remote gateway",
};
const NO_ATTACHMENT_UNRESOLVED = "Reachable · attachment unresolved";
const noSiteName = (key) => String(key || "").replace(/^site:/, "");
const NO_IDENTITY_REASONS = {
  address_belongs_to_another_controller_device: "Its address belongs to a different controller device",
  several_devices_use_this_address: "Several map devices use its address",
  same_name_only: "Only the name matches a map device",
  verified_alias_conflict: "The verified alias also identifies another inventory device",
  controller_address_conflict: "The controller MAC and management address identify different devices",
  several_devices_report_this_interface_mac: "Multiple infrastructure devices report this interface MAC",
  not_on_the_map: "No map device has its address or MAC",
  neighbor_not_on_the_map: "LLDP reports this neighbor, and no map device matches it",
  several_devices_match: "Several map devices match this monitored host",
  no_device_with_this_address: "No map device has this host's address",
  host_reports_no_address: "The monitored host has no usable address",
};

function noAtlasSource(source) {
  if (!source) return "";
  if (source.startsWith("proxmox:")) return "Proxmox";
  if (source.startsWith("unifi_")) return "UniFi";
  if (source.startsWith("zabbix_")) return "Zabbix";
  if (source.startsWith("tap:") || source === "manual_tap") return "TAP verification";
  return NO_TOPOLOGY_SOURCE[source] || source.replace(/_/g, " ");
}

const noManagementText = (row) => [row.context.ip, noAtlasSource(row.source), noSentence(row.freshness), noAge(row.observed_at)].join(" · ");

function noAtlasEvidenceKey(row) {
  const c = row.context || {};
  return JSON.stringify([row.source, row.relationship_type, row.local_device, row.local_interface,
    row.remote_device, row.remote_interface, c.event_id, c.item_id, c.map_id, c.subnet,
    c.bssid, c.observed_direction, c.fdb_id, c.output, c.port, c.key, c.record_id, c.policy_id, c.vdom, c.vrf,
    c.collection_vdom, c.gateway, c.destination_object, c.configured, c.reported_device]);
}

const noWords = (value) => String(value == null ? "" : value).replace(/_/g, " ");
const noSentence = (value) => { const text = noWords(value); return text.charAt(0).toUpperCase() + text.slice(1); };
const noMap = (map, key, make) => { if (!map.has(key)) map.set(key, make()); return map.get(key); };
const noNatural = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true });

function noBits(bps) {
  if (bps == null || !Number.isFinite(Number(bps))) return "";
  const v = Number(bps), abs = Math.abs(v);
  const [size, unit] = abs >= 1e9 ? [1e9, "Gb/s"] : abs >= 1e6 ? [1e6, "Mb/s"] : abs >= 1e3 ? [1e3, "kb/s"] : [1, "b/s"];
  return `${+(v / size).toPrecision(3)} ${unit}`;
}

function noDuration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 120) return `${s} s`;
  if (s < 7200) return `${Math.round(s / 60)} min`;
  return s < 172800 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} days`;
}

/** A metric value with a readable unit. Zabbix units keep their meaning. */
function noMeasure(value, units) {
  if (value == null) return "";
  const v = Number(value), unit = String(units || "").replace(/^!/, "");  // Zabbix: "!" means don't scale.
  if (!Number.isFinite(v)) return `${value} ${unit}`.trim();
  if (unit === "bps") return noBits(v);
  const magnitude = Math.abs(v);
  if (unit === "s" && magnitude > 0 && magnitude < 1) return noMeasure(v * 1000, "ms");
  if (unit === "ms" && magnitude > 0 && magnitude < 1) return `${+(v * 1000).toPrecision(3)} µs`;
  if (unit === "unixtime") return v > 0 ? new Date(v * 1000).toLocaleString() : "Not reported";
  if (unit === "uptime" || unit === "s" && v >= 120) return noDuration(v);
  if (unit === "B") {
    const step = v >= 1073741824 ? [1073741824, "GiB"] : v >= 1048576 ? [1048576, "MiB"] : v >= 1024 ? [1024, "KiB"] : [1, "B"];
    return `${+(v / step[0]).toFixed(1)} ${step[1]}`;
  }
  const formatted = magnitude > 0 && magnitude < 1 ? +v.toPrecision(3) : +v.toFixed(magnitude < 10 ? 2 : 1);
  return `${formatted.toLocaleString(undefined, { maximumSignificantDigits: 10 })}${unit === "%" ? "%" : unit ? " " + unit : ""}`;
}

const NO_ATLAS_INDEX = new WeakMap();

/** Sources spell the same MAC-named port with different case and separators. */
const noMacPort = (value) => value == null || !/^(?:(?:[0-9a-f]{2}([:-]))(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}|(?:[0-9a-f]{4}\.){2}[0-9a-f]{4})$/i.test(value) ? value
  : value.toLowerCase().replace(/[^0-9a-f]/g, "").match(/../g).join(":");

/** One identity, one name and one port name per device, shared by every Atlas view. */
function netorbitAtlasIndex(entities, names = () => null) {
  const saved = NO_ATLAS_INDEX.get(entities);
  if (saved && saved.names === names) return saved;
  const states = new Map(entities.filter((s) => s.attributes.node_key).map((s) => [s.attributes.node_key, s]));
  const blocked = new Set(), claims = new Map(), reportedPorts = new Map(), portClaims = new Map(), discovered = new Set();
  const macKey = (key) => typeof key === "string" && /^(?:0x)?[0-9a-f:.\- ]{12,23}$/i.test(key) ? key.toLowerCase().replace(/^0x|[:.\- ]/g, "") : "";
  const macs = new Map();
  for (const key of states.keys()) {
    const mac = macKey(key);
    if (mac.length === 12) noMap(macs, mac, () => new Set()).add(key);
  }
  const rows = [], aliases = new Map(), members = new Map(), identities = [], reported = new Map(), roles = new Map(), addresses = new Map(), management = new Map();
  for (const state of entities) for (const row of state.attributes.relationship_evidence || []) rows.push(row);
  const suggest = (key, label, rank) => {
    if (!key || !label) return;
    const prior = reported.get(key);
    if (!prior || rank < prior.rank) reported.set(key, { label: String(label), rank });
  };
  for (const row of rows) {
    const c = row.context || {}, key = row.local_device, peer = row.remote_device;
    if (row.freshness === "current" && row.classification !== "conflicting") {
      const canonical = c.canonical_endpoints || {};
      for (const side of ["local", "remote"]) {
        const raw = row[`${side}_device`], target = canonical[`${side}_device`];
        if (target && target !== raw) noMap(claims, raw, () => new Set()).add(target);
      }
      for (const side of ["local", "remote"]) if (canonical[`${side}_interface`] != null && row[`${side}_interface`] != null) {
        const raw = row[`${side}_interface`], owner = row[`${side}_device`];
        noMap(portClaims, JSON.stringify([owner, String(raw).trim().toLowerCase()]), () => new Set()).add(canonical[`${side}_interface`]);
      }
      if (c.remote_declared) discovered.add(peer);
      if (["unifi_device", "virtual_host", "guest_placement", "interface_inventory"].includes(row.relationship_type)) discovered.add(key);
    }
    switch (row.relationship_type) {
      case "identity_match":
        identities.push(row);
        if (row.freshness === "current") {
          if (row.classification === "conflicting") blocked.add(key);
          if (peer && ["confirmed", "inferred"].includes(row.classification)) noMap(claims, key, () => new Set()).add(peer);
        }
        suggest(key, c.label, 4);
        if (c.ip) addresses.set(key, c.ip);
        break;
      case "virtual_host":
        suggest(key, c.name || key.split(":").pop(), 1);
        if (c.ip) addresses.set(key, c.ip);
        break;
      case "guest_placement": suggest(key, c.name || `${c.kind === "lxc" ? "LXC" : "VM"} ${c.vmid}`, 1); break;
      case "virtual_host_interface": suggest(key, c.host, 2); break;
      case "unifi_device":
        suggest(key, c.controller_name || c.model, 2);
        if (c.device_role) roles.set(key, c.device_role);
        if (c.ip) addresses.set(key, c.ip);
        break;
      case "unifi_port":
      case "interface_configuration":
      case "interface_inventory":
        if (row.relationship_type === "interface_inventory") suggest(key, c.device_label, 3);
        if (row.local_interface != null) noMap(reportedPorts, key, () => []).push({ ...c, name: row.local_interface,
          alias: c.alias || c.description, controller_port: row.relationship_type === "unifi_port" ? c.port : null,
          source: row.source, observed_at: row.observed_at, freshness: row.freshness, up: c.up == null ? c.link_up : c.up });
        break;
      case "monitoring_host": if (!states.has(key)) suggest(key, c.name || c.technical_name, 5); break;
      case "management_address": if (c.ip) noMap(management, key, () => []).push(row); break;
      case "physical_cabling":
        if (c.remote_declared) {
          suggest(peer, c.remote_reference || peer, 3);
          // A role the controller reports for the same device wins, whichever row comes first.
          if (!roles.has(peer)) roles.set(peer, "declared_endpoint");
        }
        break;
      case "protocol_adjacency": suggest(peer, c.system_name, 5); break;
      case "wireless_association": suggest(key, c.client_name, 5); break;
      case "controller_client_port": suggest(peer, c.system_name, 5); break;
    }
  }
  for (const [key, targets] of claims) if (!blocked.has(key) && targets.size === 1) aliases.set(key, [...targets][0]);
  const canon = (key) => {
    const seen = new Set(), original = key, matched = macs.get(macKey(key));
    if (!states.has(key) && !aliases.has(key) && matched && matched.size === 1) key = [...matched][0];
    while (aliases.has(key) && !seen.has(key)) {
      seen.add(key);
      key = aliases.get(key);
    }
    return seen.has(key) || blocked.has(key) ? original : key;
  };
  for (const key of aliases.keys()) noMap(members, canon(key), () => []).push(key);
  const find = (key) => {
    const home = canon(key);
    if (states.has(home)) return states.get(home);
    if (states.has(key)) return states.get(key);
    const other = (members.get(home) || []).find((alias) => states.has(alias));
    return other ? states.get(other) : undefined;
  };
  const label = (key) => {
    if (key == null) return "";
    if (String(key).startsWith("site:")) return noSiteName(key);
    const state = find(key);
    if (state) return names(state.entity_id) || state.attributes.label || state.attributes.friendly_name || key;
    const known = reported.get(key) || reported.get(canon(key));
    if (known) return known.label;
    const text = String(key);
    if (text.startsWith("isp:")) return `ISP next hop ${text.slice(4)}`;
    if (text.startsWith("ip:") || text.startsWith("tap:")) return text.slice(text.indexOf(":") + 1);
    if (text.startsWith("unifi:")) return `UniFi device ${text.slice(6)}`;
    if (text.startsWith("zabbix:host:")) return "Unnamed monitored host";
    if (text.startsWith("detection:")) return "Address not on the map";
    if (text.startsWith("proxmox:")) return `Proxmox ${text.split(":").slice(-2).join(" ")}`;
    return /^([0-9a-f]{2}:){5}[0-9a-f]{2}$/i.test(text) ? `Unknown device ${text}` : text;
  };
  const inventories = new Map();
  const inventory = (key) => noMap(inventories, canon(key), () => {
    const home = canon(key), records = new Map();
    for (const owner of [home, ...(members.get(home) || [])]) {
      const state = states.get(owner);
      for (const info of [...(reportedPorts.get(owner) || []), ...(state && state.attributes.interfaces || [])]) {
        const id = JSON.stringify([String(info.name == null ? `if-index:${info.if_index}` : info.name).toLowerCase(),
          info.collection_vdom ? info.vdom || info.collection_vdom : ""]);
        const prior = records.get(id) || {};
        const facts = Object.fromEntries(Object.entries(info).filter(([, value]) => value != null));
        records.set(id, { ...prior, ...facts, altnames: [...new Set([...(prior.altnames || []), ...(info.altnames || []), prior.alias, info.alias].filter(Boolean))] });
      }
    }
    return [...records.values()];
  });
  const reportedPort = (key, value) => {
    if (value == null) return null;
    const text = String(value), index = /^(?:(.+):)?if-index:(\d+)$/.exec(text);
    const verified = portClaims.get(JSON.stringify([key, text.trim().toLowerCase()]));
    if (verified) return verified.size === 1 ? String([...verified][0]) : text;
    const fold = (value) => {
      const name = String(value).trim().toLowerCase(), number = /^(?:local\s+)?port\s*(\d+)$/.exec(name);
      const mac = name.replace(/^0x|[:.\- ]/g, "");
      return number ? `port ${Number(number[1])}` : /^[0-9a-f]{12}$/.test(mac) ? mac : name;
    };
    const folded = fold(text), records = inventory(key);
    const exact = records.find((i) => i.name && String(i.name).toLowerCase() === text.toLowerCase());
    if (exact) return String(exact.name);
    const candidates = records.filter((i) => {
      if (index) return String(i.if_index) === index[2] && (!index[1] || (i.if_index_source || i.source) === index[1]);
      const own = fold(i.name || ""), slot = /^0\/(\d+)$/.exec(own), numbered = /^port (\d+)$/.exec(own);
      const equivalent = i.freshness !== "stale" && (i.physical === true || i.if_type === 6)
        ? slot ? `Port ${slot[1]}` : numbered ? `0/${numbered[1]}` : null : null;
      return [i.name, i.id, i.mac, i.alias, i.description, equivalent,
        i.controller_port != null ? `Port ${i.controller_port}` : null, ...(i.altnames || [])].some((name) => name != null && fold(name) === folded);
    });
    const matches = new Set(candidates.map((i) => i.name).filter(Boolean));
    return matches.size === 1 ? String([...matches][0]) : index && !index[1] ? `ifIndex ${index[2]}` : text;
  };
  const port = (key, value) => noMacPort(reportedPort(key, value));
  const endpoint = (row, side) => {
    const c = row.context || {}, canonical = c.canonical_endpoints || {};
    const key = row[`${side}_device`], name = row[`${side}_interface`];
    const resolution = c[`${side}_interface_resolution`];
    return [canon(key), canonical[`${side}_interface`] != null ? noMacPort(String(canonical[`${side}_interface`]))
      : resolution === "ambiguous" || resolution === "unresolved" || (side === "local" && c.interface_resolution === "ambiguous")
        ? name == null ? null : noMacPort(String(name)) : port(key, name)];
  };
  const role = (key) => {
    const state = find(key), home = canon(key);
    const text = String(home);
    if (/^proxmox:.*:node:/.test(text)) return "Proxmox host";
    if (text.startsWith("proxmox:")) return text.includes(":lxc:") ? "LXC" : "VM";
    const kind = roles.get(key) || roles.get(home) || (members.get(home) || []).map((alias) => roles.get(alias)).find(Boolean);
    const own = state && state.attributes.topology_role;
    // The controller knows its own hardware. A generic endpoint role does not override it.
    if (own === "endpoint" && state.attributes.endpoint_type) {
      return state.attributes.endpoint_type === "gaming" ? "Gaming endpoint" : "Endpoint";
    }
    return NO_ATLAS_ROLES[own && own !== "endpoint" ? own : kind || own] || (kind === "declared_endpoint" ? "Verified cable endpoint" : "");
  };
  const siteRows = new Map();
  for (const row of rows) if (row.relationship_type === "site_membership" && row.freshness === "current") {
    noMap(siteRows, canon(row.local_device), () => []).push(row);
  }
  const site = (key) => {
    const memberships = siteRows.get(canon(key)) || [];
    const ids = new Set(memberships.map((row) => row.remote_device));
    return ids.size === 1 && memberships.every((row) => ["confirmed", "inferred"].includes(row.classification)) ? noSiteName([...ids][0]) : "";
  };
  const crossesSites = (a, b) => !!(site(a) && site(b) && site(a) !== site(b));
  const attachmentUnresolved = (key) => {
    const state = find(key);
    return !!state && state.attributes.connectivity === "reachable_attachment_unresolved";
  };
  const issue = new Map();
  for (const row of identities) if (row.freshness === "current" && !["confirmed", "inferred"].includes(row.classification)) issue.set(row.local_device, row);
  const managed = (key) => [canon(key), ...(members.get(canon(key)) || [])].flatMap((owner) => management.get(owner) || []);
  const portKey = (device, name) => JSON.stringify([canon(device), port(device, name)]), aggregates = new Set();
  for (const row of rows) {
    const c = row.context || {};
    if (row.relationship_type === "aggregate_membership" && row.remote_device != null && row.remote_interface != null) {
      aggregates.add(portKey(row.remote_device, row.remote_interface));
    } else if (row.relationship_type === "interface_configuration") {
      if (/^(?:aggregate|bond|lag|trunk|802\.3ad)$/i.test(c.interface_type) || (row.source || "").startsWith("fortiswitch_port_config") && (c.members || []).length) {
        aggregates.add(portKey(row.local_device, row.local_interface));
      }
      if (c.isl_trunk) aggregates.add(portKey(row.local_device, c.isl_trunk));
    }
  }
  const index = { names, states, rows, aliases, members, identities, issue, canon, state: find, label, port, endpoint, role, inventory, managed,
    site, siteRows, crossesSites, attachmentUnresolved,
    aggregate: (device, name) => aggregates.has(JSON.stringify([canon(device), name])),
    discovered: (key) => discovered.has(key) || discovered.has(canon(key)),
    known: (key) => !!find(key) || reported.has(key) || reported.has(canon(key)),
    address: (key) => { const state = find(key), ip = managed(key).find((row) => row.freshness === "current");
      return (ip && ip.context.ip) || (state && state.attributes.ip) || addresses.get(key) || addresses.get(canon(key)) || null; } };
  NO_ATLAS_INDEX.set(entities, index);
  return index;
}

function netorbitAtlasRows(entities, view, filters = {}, friendlyName = () => null) {
  const index = netorbitAtlasIndex(entities, friendlyName);
  const nodes = index.states, name = index.label;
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
    const c = row.context || {}, layer = c.layer || "physical", kind = row.relationship_type;
    if (kind === "application_ingestion") return false; // Receipts are shown once in the sensor panel.
    if (view === "overview") return query.length > 0;
    const issue = ["monitoring_problem", "monitoring_event"].includes(kind);
    if (category && category !== c.category) return false;
    if (view === "security") return kind === "security_detection" || kind === "monitoring_problem" && c.category === "security_control";
    if (view === "performance") return layer === "performance" || ["monitoring_metric", "monitoring_host", "monitoring_map"].includes(kind)
      || issue && !["security", "security_control"].includes(c.category);
    if (view === "monitoring") return layer === "monitoring" && !issue && !["monitoring_metric", "monitoring_host", "monitoring_map"].includes(kind)
      || kind === "tap_port";
    return layer === view;
  }
  for (const [key, state] of nodes) {
    const a = state.attributes;
    const home = index.canon(key), site = index.site(key), role = index.role(key);
    const namesAndAddresses = [home, ...(index.members.get(home) || [])].flatMap((alias) => {
      const state = nodes.get(alias), attrs = state ? state.attributes : {};
      return [alias, attrs.label, attrs.ip, attrs.mac];
    });
    const device = [name(key), a.hostname, a.fqdn, a.ip, index.address(key), a.mac, a.topology_role, role, site, key, ...namesAndAddresses];
    if (view === "overview" && index.state(home) === state && matches(device)) {
      rows.push({ id: home, kind: "device", title: name(home), node: key,
        detail: [role, site, a.fqdn || a.hostname, index.address(key), index.attachmentUnresolved(key) && NO_ATTACHMENT_UNRESOLVED].filter(Boolean).join(" · "), state });
    }
    if (view === "overview" || view === "physical" || view === "performance") {
      const interfaces = a.interfaces && a.interfaces.length ? a.interfaces : a.ports || [];
      for (const iface of interfaces) {
        if (view === "overview" && !query.length || category) continue;
        if (view === "performance" && !iface.traffic && !iface.speed_mbps && !iface.speed) continue;
        if (!matches([...device, iface.name, iface.description, iface.alias, iface.if_index, iface.port, iface.id, ...(iface.bridge_ports || []), ...(iface.altnames || [])])) continue;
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
      const local = [name(row.local_device), index.endpoint(row, "local")[1]].filter((x) => x != null && x !== "").join(" · ");
      const peer = String(row.remote_device || "").startsWith("zabbix:host:") ? null : row.remote_device;
      const remote = [name(peer), index.endpoint(row, "remote")[1]].filter((x) => x != null && x !== "").join(" · ");
      const label = NO_ATLAS_LABELS[row.relationship_type] || noSentence(row.relationship_type);
      const vlans = [c.vlan_id, c.native_vlan, ...(c.vlan_indices || []), ...(c.trunk_vlans || []), ...(c.allowed_vlans || [])].filter((x) => x != null);
      const subnets = [c.subnet, c.address, ...(c.addresses || [])].filter(Boolean);
      if (!matches([...device, local, remote, label, c.name, c.description, c.ssid, c.zone, c.model, c.if_index, c.mac, c.ip, c.device_label, c.management_reference, c.remote_reference, c.remote_interface_reference, row.local_device, row.remote_device, c.cluster, c.host,
        c.status, c.status_value, c.category, c.sample_state, c.reported_interface, c.interface_label, c.interface_alias, c.guest_name, c.bridge, c.area_id, c.controller_name, c.client_name, c.client_mac, c.bssid, c.alias, c.technical_name,
        c.source_ip, c.destination_ip, c.source_host, c.destination_host, c.source_port, c.destination_port, c.protocol, c.reason, c.system_name, c.chassis_id,
        index.site(row.local_device), index.site(peer), c.vdom, c.collection_vdom, c.vrf != null ? `VRF ${c.vrf}` : "", c.peer_gateway, c.operational_state,
        row.local_interface, row.remote_interface, ...(c.bridge_ports || []), ...(c.altnames || []), ...subnets], vlans, subnets)) continue;
      rows.push({
        id: noAtlasEvidenceKey(row), kind: "evidence",
        title: c.name && !["interface_configuration", "unifi_port"].includes(row.relationship_type) ? c.name : label,
        detail: [local, remote].filter(Boolean).join(" → "), node: nodes.has(row.local_device) ? row.local_device : nodes.has(row.remote_device) ? row.remote_device : null,
        row, state, vlans, subnets,
      });
    }
  }
  rows.sort((a, b) => {
    const severity = (item) => !item.row ? 0 : item.row.relationship_type === "security_detection" ? 100 + (item.row.context.severity_rank || 0)
      : item.row.relationship_type === "monitoring_problem" ? (item.row.context.severity || 0) + 1 : 0;
    return severity(b) - severity(a) || a.title.localeCompare(b.title) || a.id.localeCompare(b.id);
  });
  return { rows, failures };
}

function noAtlasLink(url, text) {
  return typeof url === "string" && url.startsWith("https://")
    ? ` <a href="${noEsc(url)}" target="_blank" rel="noopener noreferrer">${noEsc(text)}</a>` : "";
}

/** What an unusual sample state means for the reader. */
function noSampleState(state) {
  return { pre_reboot: "Recorded before the last restart. Waiting for a new sample", clock_mismatch: "Sample time is in the future. Check the sensor clock",
    stale: "Stale", unavailable: "No value reported", fresh: "", incomplete: "Incomplete: some sources could not be read",
    unconfigured: "Not configured on the sensor", unsupported: "Unsupported", not_yet_collected: "Waiting for the first sample" }[state] || (state === "" || state == null ? "" : noSentence(state));
}

function noAtlasDetail(item) {
  if (item.kind === "device") return noEsc(item.state.state);
  if (item.kind === "interface") {
    const info = item.iface;
    return info.id || info.if_index != null || info.controller_port != null ? noInterfaceDetails(info)
      : noEsc([info.alias, info.up === true ? "Link up" : info.up === false ? "Link down" : "", noSpeedText(info.speed)].filter(Boolean).join(" · "));
  }
  const row = item.row, c = row.context || {};
  if (c.layer === "virtual") return noEsc(noVirtualDetails(row).join(" · "));
  if (row.relationship_type === "security_detection") return noEsc(noDetectionFacts(c).map(([k, v]) => `${k} ${v}`).join(" · "));
  const capture = c.capture_interface || {}, traffic = capture.traffic || {};
  const fields = [
    noSentence(row.classification), row.freshness === "stale" ? "Stale" : "", noAtlasSource(row.source),
    row.relationship_type === "management_address" && c.ip,
    c.capture_link && `Capture link ${c.capture_link}`, c.capture_delivery && `Delivery ${c.capture_delivery}`,
    noWords(c.verification_status), c.verification_reference, noWords(c.category), c.event_value,
    noSampleState(c.sample_state), c.trigger_mapping_freshness === "unresolved" ? "Trigger host unresolved" : "",
    c.map_elements == null ? "" : `${c.map_elements} map elements`, c.map_links == null ? "" : `${c.map_links} map links`,
    c.interface_resolution === "unresolved" && c.reported_interface ? `Unmatched monitored interface ${c.interface_label || c.reported_interface}` : "",
    c.mapping_reason && (NO_IDENTITY_REASONS[c.mapping_reason] || noWords(c.mapping_reason)),
    capture.speed_mbps && noSpeedText(capture.speed_mbps),
    traffic.rx_bps != null ? `Receive ${noBits(traffic.rx_bps)}` : "",
    c.area_id, c.poe_enabled == null ? "" : c.poe_enabled ? "PoE enabled" : "PoE disabled",
    c.poe_watts == null ? "" : `${c.poe_watts.toLocaleString()} W PoE`,
    row.observed_at ? new Date(row.observed_at).toLocaleString() : "", c.vdom && `VDOM ${c.vdom}`,
    c.collection_vdom && c.collection_vdom !== c.vdom && `Collection VDOM ${c.collection_vdom}`,
    c.vrf != null && `VRF ${c.vrf}`, c.zone, c.ssid, c.band, c.channel == null ? "" : `Channel ${c.channel}`, c.description,
    ...item.vlans.map((vlan) => `VLAN ${vlan}`), ...item.subnets, c.detail,
    c.severity == null ? "" : NO_ZABBIX_SEVERITY[c.severity],
    c.signal_dbm == null ? "" : `${c.signal_dbm} dBm`,
    c.rx_rate_kbps == null ? "" : `Receive ${noBits(c.rx_rate_kbps * 1000)}`,
    c.tx_rate_kbps == null ? "" : `Transmit ${noBits(c.tx_rate_kbps * 1000)}`,
    c.previous_ap_mac ? `Previous AP ${c.previous_ap_mac}` : "", c.previous_host ? `Previous host ${c.previous_host}` : "",
    c.exact_value != null ? [c.exact_value, c.units].filter(Boolean).join(" ") : noMeasure(c.value, c.units),
    c.utilization_pct == null ? "" : `${c.utilization_pct}% utilization`,
    c.monitoring_enabled == null ? "" : c.monitoring_enabled ? "Monitoring enabled" : "Monitoring disabled",
    ...(row.relationship_type === "monitoring_host" ? c.interfaces || [] : []).map((i) => `${i.ip || i.dns || i.id} ${i.availability}`),
    c.acknowledged ? "Acknowledged" : "", c.suppressed ? "Suppressed" : "",
    ...Object.entries(c.counters || Object.fromEntries(["rx_bytes", "tx_bytes", "rx_errors", "tx_errors", "rx_dropped", "tx_dropped"]
      .filter((key) => c[key] != null).map((key) => [key, c[key]]))).map(([key, value]) => `${noWords(key)} ${value}`),
    c.status ? String(c.status) : "", c.route_type, c.configured != null ? (c.configured ? "Configured" : "Active table") : "",
    c.parent_interface ? `Parent ${c.parent_interface}` : "", c.bridge ? `Bridge ${c.bridge}` : "",
    c.operational_state && `Operational state ${noWords(c.operational_state)}`, c.peer_gateway && `Configured peer ${c.peer_gateway}`,
    c.physical_switch && `Hardware switch ${c.physical_switch}`, c.measurement_state && `Measurements ${noWords(c.measurement_state)}`,
    c.parallel_interfaces > 1 ? `${c.parallel_interfaces} reported interfaces to peer` : "",
    c.aggregation_configured ? "Aggregation configured" : "",
  ].filter(Boolean).join(" · ");
  return noEsc(fields) + noAtlasTrend(c.history, c.units) + noAtlasLink(c.url, "Open in Zabbix");
}

function noAtlasCollectionMessage(source, result) {
  const method = source.slice(7);
  const api = { hosts: "host.get", problems: "problem.get", items: "item.get", triggers: "trigger.get", events: "event.get", history: "history.get", maps: "map.get" }[method];
  const hints = {
    authentication_or_role_denied: "Check the read-only token and its role",
    method_not_allowed_by_role: `The token's role does not allow ${api || "this method"}. In Zabbix, open Users > User roles and allow it for the read-only role`,
    token_rejected: "Zabbix rejected the token. Check that it is enabled and has not expired",
    tls_verification_failed: "Check the trusted certificate and server name",
    api_method_or_parameters_rejected: "The server rejected the request. Check the Zabbix version",
    invalid_or_unsupported_response: "Check API availability and response size",
    request_timeout: "Collection timed out. Check server response time",
    dns_resolution_failed: "The collector hostname did not resolve",
    tcp_connection_failed: "The collector TCP connection failed",
    http_response_failed: "The collector HTTP response was interrupted",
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
    no_maps_shared: "No Zabbix map is shared with this user",
    controller_observations_stale: "Check the Home Assistant UniFi connection and device timestamps",
    controller_port_table_missing: "The Home Assistant UniFi cache did not provide port tables",
    controller_entry_not_loaded: "This UniFi entry is not loaded in Home Assistant. Other entries are not affected",
    controller_disconnected: "Home Assistant has lost this controller. Other entries are not affected",
    capture_path_limit: "Some configured capture paths exceed the diagram collection limit",
    detection_limit: "There are more than Atlas keeps. Open and severe ones come first, so counts of closed ones are a minimum",
    api_key_rejected: "UTMStack rejected the API key",
    missing_loganalyzer_read: "The UTMStack API key needs the loganalyzer.read permission",
    alert_search_not_available: "This UTMStack server has no version 12 alert search",
    alert_search_rejected: "UTMStack rejected the alert search. Check the server version",
    server_error: "The server reported an internal error",
    alert_limit: "The last 24 hours hold more alerts than Atlas reads. The newest are read, so counts are a minimum",
    pagination_short_page: "The server returned a short page before the reported total",
    pagination_oversized_page: "The server returned more rows than the requested page size",
    pagination_total_changed: "The reported count changed during pagination",
    pagination_duplicate_alerts: "Alert IDs overlapped between or within pages",
    pagination_no_progress: "Pagination stopped after a page added no new alerts",
    unsupported_utmstack_version: "Choose UTMStack 11.4.8, 11.4.11 or 12 in NetOrbit options",
    alert_schema_incompatible: "The reply does not match the selected UTMStack version",
    alert_search_access_denied: "Check the API key's user and alert search access",
    some_alerts_unreadable: "Some alerts had an unexpected format and were skipped",
  };
  const reasons = (result.reasons || []).map((reason) => hints[reason] || noWords(reason));
  const label = source.startsWith("zabbix_") ? `Zabbix ${method}` : [noAtlasSource(source), result.label && `"${result.label}"`].filter(Boolean).join(" ");
  return [`${label} ${result.status}`, ...new Set(reasons)].join(" · ");
}

function noCollectorCoverage(entities) {
  const results = new Map();
  const severity = { failed: 3, partial: 2, unknown: 1, success: 0 };
  for (const state of entities) for (const [source, reading] of Object.entries(state.attributes.topology_collections || {})) {
    const prior = results.get(source);
    if (!prior) { results.set(source, reading); continue; }
    const stamp = String(reading.last_attempt_at || ""), previous = String(prior.last_attempt_at || "");
    const worst = severity[reading.status] > severity[prior.status];
    const current = stamp > previous || stamp === previous && worst ? reading : prior;
    results.set(source, { ...current, last_success_at: [prior.last_success_at, reading.last_success_at].filter(Boolean).sort().pop(),
      reasons: stamp === previous ? [...new Set([...(prior.reasons || []), ...(reading.reasons || [])])] : current.reasons });
  }
  return results;
}

function noAtlasTrend(points, units, wide = false, history = {}) {
  const clean = (points) => Array.isArray(points) ? points.slice(wide ? -120 : -24)
    .filter((p) => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1])).sort((a, b) => a[0] - b[0]) : [];
  const samples = clean(points), overlay = clean(history.overlay && history.overlay.points);
  if (!samples.length) return "";
  const times = samples.map(([stamp]) => stamp), values = samples.map(([, value]) => value);
  const since = wide && history.window ? history.window[0] : times[0];
  const end = wide && history.window ? history.window[1] : times[times.length - 1];
  const plotValues = values.concat(overlay.map(([, value]) => value));
  const low = Math.min(0, ...plotValues), high = Math.max(0, ...plotValues);
  const gaps = wide ? history.gaps || [] : [];
  const pad = wide ? 57 : 4, W = wide ? 520 : 140, H = wide ? 150 : 32, bottom = H - (wide ? 23 : 4);
  const x = (clock) => +(pad + (W - pad - 12) * (clock - since) / (end - since || 1)).toFixed(1);
  const y = (value) => +(bottom - (bottom - 14) * (high === low ? 0 : (value - low) / (high - low))).toFixed(1);
  const time = (stamp) => new Date(stamp * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const path = (series, breaks) => series.map(([clock, value], i) => {
    const split = !i || breaks.some(([from, to]) => series[i - 1][0] <= from && clock >= to);
    return `${split ? "M" : "L"}${x(clock)},${y(value)}`;
  }).join(" ");
  const title = `${history.samples || samples.length} samples, ${noMeasure(low, units)} to ${noMeasure(high, units)}`;
  const stats = history.summary || { latest: values[values.length - 1], minimum: low, maximum: high,
    average: values.reduce((sum, value) => sum + value / values.length, 0) };
  const exact = new Map(!history.averaged && history.points_exact || []);
  const axes = wide ? [
    `<path class="atlas-axis" d="M${pad},13V${bottom}H${W - 12}"/>`,
    `<text x="${pad - 4}" y="15" text-anchor="end">${noEsc(noMeasure(high, units))}</text>`,
    `<text x="${pad - 4}" y="${bottom}" text-anchor="end">${noEsc(noMeasure(low, units))}</text>`,
    `<text x="${pad}" y="${H - 5}">${noEsc(time(since))}</text><text x="${W - 12}" y="${H - 5}" text-anchor="end">${noEsc(time(end))}</text>`,
    ...gaps.map(([start, stop]) => `<rect class="atlas-sample-gap" x="${x(start)}" y="13" width="${Math.max(0, x(stop) - x(start))}" height="${bottom - 13}"><title>No samples in this interval</title></rect>`),
    ...samples.map(([stamp, value]) => `<circle cx="${x(stamp)}" cy="${y(value)}" r="3"><title>${noEsc(`${new Date(stamp * 1000).toLocaleString()} · ${exact.has(stamp) ? [exact.get(stamp), units].filter(Boolean).join(" ") : noMeasure(value, units)}`)}</title></circle>`),
  ].join("") : "";
  const svg = `<svg class="atlas-trend${wide ? " wide" : ""}" role="img" aria-label="${noEsc(title)}" viewBox="0 0 ${W} ${H}"><title>${noEsc(title)}</title>${axes}<path class="atlas-series" d="${path(samples, gaps)}"/>${overlay.length ? `<path class="atlas-series tx" d="${path(overlay, history.overlay.gaps || [])}"/>` : ""}</svg>`;
  const summary = (data, exact = {}) => [["Latest", "latest"], ["Min", "minimum"], ["Avg", "average"], ["Raw peak", "maximum"]]
    .map(([label, key]) => `${label} ${exact[key] ? [exact[key], units].filter(Boolean).join(" ") : noMeasure(data[key], units)}`).join(" · ");
  return wide ? `${svg}<div class="atlas-meta">${noEsc(`${overlay.length ? "RX · " : ""}${summary(stats, history.summary_exact)}`)}${gaps.length ? ` · ${gaps.length} gap${gaps.length === 1 ? "" : "s"} in reported samples` : ""}</div>${overlay.length && history.overlay.summary ? `<div class="atlas-meta">TX · ${noEsc(summary(history.overlay.summary, history.overlay.summary_exact))}</div>` : ""}` : svg;
}

/** Wireless evidence the drawn map does not already show: one line per client and access point. */
function noAtlasLinks(rows, positions, view, parents = {}) {
  if (view !== "wireless") return "";
  const best = new Map();
  for (const { row } of rows) {
    if (!row || row.relationship_type !== "wireless_association" || !positions[row.local_device] || !positions[row.remote_device]
      || row.local_device === row.remote_device) continue;
    const prior = best.get(row.local_device);
    if (!prior || prior.freshness !== "current" && row.freshness === "current") best.set(row.local_device, row);
  }
  return [...best.values()].filter((row) => parents[row.local_device] !== row.remote_device).slice(0, 60).map((row) => {
    const a = positions[row.local_device], b = positions[row.remote_device];
    const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
    const x = (a.x + b.x) / 2 + (b.y - a.y) / length * 18, y = (a.y + b.y) / 2 - (b.x - a.x) / length * 18;
    const cls = row.freshness === "stale" ? "stale" : row.classification === "conflicting" ? "conflict" : "";
    return `<path class="${cls}" d="M${a.x},${a.y} Q${x.toFixed(1)},${y.toFixed(1)} ${b.x},${b.y}"><title>${noEsc(NO_ATLAS_LABELS[row.relationship_type])}</title></path>`;
  }).join("");
}

const noFiltered = (filters) => Object.values(filters || {}).some((value) => value && value.trim());

function noGraphPort(node, value, extra) {
  const label = value == null ? "Port not reported" : String(value), key = value == null ? null : label;
  const port = noMap(node.ports, key, () => ({ key, label, unresolved: false, used: false }));
  return extra ? Object.assign(port, extra) : port;
}

/** Shared node facts: name, role, address and whether its identity is settled. */
function noGraphNode(index, key, extra = {}) {
  const home = index.canon(key), issue = index.issue.get(key) || index.issue.get(home), state = index.state(key);
  const virtual = String(home).startsWith("proxmox:");
  const reason = issue && (NO_IDENTITY_REASONS[issue.context.reason] || noWords(issue.context.reason));
  const details = index.managed(key).map((row) => `Management IP ${noManagementText(row)}`);
  if (reason) details.push(reason);
  const site = index.site(key);
  if (site) details.push(`Verified site ${site}`);
  return { key: home, label: index.label(key), role: index.role(key), ports: new Map(), details, lines: [],
    state, unresolved: !state && !virtual && !index.discovered(key), identity: issue ? noWords(issue.classification) : "", address: index.address(key),
    jump: virtual ? { view: "virtual", query: index.label(key) } : null, ...extra };
}

const NO_LINK_RANK = { physical_cabling: 0, protocol_adjacency: 1, controller_uplink: 2 };

/** Devices, inline TAP pairs and one line per link. Every observation of a link stays on that line. */
function netorbitEvidenceGraph(entities, view, filters = {}, names = () => null, expanded = new Set()) {
  if (view === "monitoring") return noCaptureGraph(entities, filters, names);
  if (view === "security") return noSecurityGraph(netorbitAtlasIndex(entities, names), filters);
  if (view === "wireless") return noWirelessGraph(netorbitAtlasIndex(entities, names), filters, expanded);
  const index = netorbitAtlasIndex(entities, names);
  const nodes = new Map(), edges = [], management = new Map(), pairOf = new Map();
  const device = (key) => noMap(nodes, index.canon(key), () => noGraphNode(index, key));
  const passivePorts = new Set();
  for (const row of index.rows) {
    if (row.relationship_type === "tap_port" && row.context.management_node_key) management.set(index.canon(row.context.management_node_key), row.local_device);
    if (row.relationship_type === "tap_port" && row.context.port_role === "monitor_output") passivePorts.add(JSON.stringify(index.endpoint(row, "local")));
    if (row.relationship_type === "monitor_cabling" && row.classification === "confirmed" && row.freshness === "current" && row.remote_interface != null) {
      passivePorts.add(JSON.stringify(index.endpoint(row, "remote")));
    }
  }
  const passive = (row) => passivePorts.has(JSON.stringify(index.endpoint(row, "local"))) ||
    passivePorts.has(JSON.stringify(index.endpoint(row, "remote")));
  // One box per inline pair, so a chassis with several pairs does not join unrelated links in one node.
  const pairNode = (tap, ports) => {
    const sorted = ports.slice().sort(noNatural), key = `${tap}#${sorted.join("|")}`;
    const node = noMap(nodes, key, () => ({ key, label: `${index.label(tap)} · ${sorted.join(" ↔ ")}`, role: sorted.length > 1 ? "TAP inline pair" : "TAP port",
      ports: new Map(), details: [], lines: [], chassis: true, tap, unresolved: false, jump: { view: "monitoring", query: "" } }));
    for (const port of sorted) { noGraphPort(node, port); pairOf.set(JSON.stringify([tap, port]), node); }
    return node;
  };
  for (const row of index.rows) if (row.relationship_type === "tap_forwarding") pairNode(row.local_device, [row.local_interface, row.remote_interface]);
  for (const row of index.rows) {
    if (row.relationship_type !== "tap_port" || row.context.port_role === "monitor_output") continue;
    const key = JSON.stringify([row.local_device, row.local_interface]);
    const node = pairOf.get(key) || pairNode(row.local_device, [row.local_interface]);
    node.model = row.context.model;
    node.details = [`Model ${row.context.model}`, row.context.reference && `Verified in ${row.context.reference}`,
      row.context.management_resolution && row.context.management_resolution !== "unconfigured" ? `Management ${row.context.management_resolution}` : ""].filter(Boolean);
  }
  const end = (key, port) => {
    if (String(key).startsWith("tap:")) {
      const node = pairOf.get(JSON.stringify([key, String(port)])) || pairNode(key, [String(port)]);
      return { node, port: String(port) };
    }
    return { node: device(key), port };
  };
  const same = (a, b) => a != null && b != null && String(a).toLowerCase() === String(b).toLowerCase();
  const cabled = new Map();
  const links = index.rows.filter((row) => row.relationship_type in NO_LINK_RANK && row.local_device
    && ((row.context || {}).layer || "physical") === "physical" && !passive(row)
    && (row.relationship_type === "physical_cabling" || !index.crossesSites(row.local_device, row.remote_device)))
    .sort((a, b) => NO_LINK_RANK[a.relationship_type] - NO_LINK_RANK[b.relationship_type]
      || Number(b.classification === "confirmed") - Number(a.classification === "confirmed")
      || Number(b.local_interface != null && b.remote_interface != null) - Number(a.local_interface != null && a.remote_interface != null));
  for (const row of links) {
    const kind = row.relationship_type, managed = management.get(index.canon(row.local_device));
    if (managed && kind === "protocol_adjacency") continue;
    if (row.remote_device == null && kind !== "protocol_adjacency") continue;
    const pair = row.context && row.context.inline_pair;
    if (kind !== "physical_cabling" && pair) {
      const inline = pairOf.get(JSON.stringify(pair.slice(0, 2)));
      for (const edge of edges) if (edge.kind === "physical_cabling" && (edge.from === inline || edge.to === inline)) edge.passed.push(row);
      continue;
    }
    const from = end(...index.endpoint(row, "local"));
    const to = row.remote_device == null ? null : end(...index.endpoint(row, "remote"));
    if (kind === "protocol_adjacency" && (index.aggregate(row.local_device, from.port)
      || to && index.aggregate(row.remote_device, to.port))) continue;
    const unknown = to || { node: noMap(nodes, `unknown:${from.node.key}:${from.port}`, () => ({ key: `unknown:${from.node.key}:${from.port}`,
      label: "Unidentified neighbor", role: "", ports: new Map(), details: ["The port reports a neighbor without an identity"], lines: [], unresolved: true })), port: null };
    if (from.node === unknown.node) continue;
    const ends = [from, unknown];
    if (kind !== "physical_cabling" && row.classification !== "conflicting") {
      // A passive TAP passes LLDP and learned addresses. They belong to the cable on that port.
      const through = ends.map((side) => side.port != null && cabled.get(JSON.stringify([side.node.key, side.port.toLowerCase()]))).filter(Boolean)
        .filter((edge) => (edge.from.chassis || edge.to.chassis) && !(ends.some((e) => e.node === edge.from) && ends.some((e) => e.node === edge.to)));
      if (through.length) { for (const edge of through) edge.passed.push(row); continue; }
    }
    const equivalent = edges.filter((edge) => {
      const [p, q] = edge.from === from.node && edge.to === unknown.node ? [edge.p, edge.q]
        : edge.to === from.node && edge.from === unknown.node ? [edge.q, edge.p] : [];
      if (!p) return false;
      const a = same(p.key, from.port), b = same(q.key, unknown.port);
      return (a || p.key == null || from.port == null) && (b || q.key == null || unknown.port == null);
    });
    const prior = equivalent.length === 1 ? equivalent[0] : null;
    if (prior) {
      prior.observations.push(row);
      if (row.classification === "conflicting" && prior.kind !== "physical_cabling") prior.classification = "conflicting";
      if (row.freshness !== "stale") prior.stale = false;
      for (const [side, seen] of prior.from === from.node ? [["p", from], ["q", unknown]] : [["q", from], ["p", unknown]]) {
        if (prior[side].key == null && seen.port != null) prior[side] = noGraphPort(seen.node, seen.port, { used: true });
      }
      continue;
    }
    const c = row.context || {}, vague = (state) => ["unresolved", "ambiguous"].includes(state);
    const p = noGraphPort(from.node, from.port, { used: true }), q = noGraphPort(unknown.node, unknown.port, { used: true });
    if (vague(c.local_interface_resolution)) p.unresolved = true;
    if (vague(c.remote_interface_resolution)) q.unresolved = true;
    if (c.remote_device_resolution && c.remote_device_resolution !== "resolved" && !c.remote_declared && !unknown.node.chassis) unknown.node.unresolved = true;
    const edge = { from: from.node, to: unknown.node, p, q, kind, directional: false, classification: row.classification,
      stale: row.freshness === "stale", observations: [row], passed: [], speed: c.speed_mbps };
    if (!edge.stale && row.classification === "confirmed" && kind === "protocol_adjacency") for (const peer of edges) {
      if (peer.stale || peer.kind !== kind || peer.classification === "unknown") continue;
      const shared = peer.from === edge.from && peer.to === edge.to ? [peer.p, peer.q]
        : peer.to === edge.from && peer.from === edge.to ? [peer.q, peer.p] : [];
      const [near, far] = shared.length ? [same(shared[0].key, p.key), same(shared[1].key, q.key)] : [];
      // A hardware address is another name for the port, not a second port.
      const renamed = near && noIsMacPort(shared[1].key) !== noIsMacPort(q.key) || far && noIsMacPort(shared[0].key) !== noIsMacPort(p.key);
      if ((near || far) && !renamed) {
        edge.classification = peer.classification = "conflicting";
      }
    }
    edges.push(edge);
    if (kind === "physical_cabling" && row.classification === "confirmed" && row.freshness === "current") {
      for (const side of ends) if (side.port != null) cabled.set(JSON.stringify([side.node.key, side.port.toLowerCase()]), edge);
    }
  }
  const cables = noFoldMacPorts(edges);
  edges.splice(0, edges.length, ...cables);
  for (const row of index.rows) {
    if (row.relationship_type !== "tap_forwarding") continue;
    const node = pairOf.get(JSON.stringify([row.local_device, row.local_interface]));
    const prior = edges.find((edge) => edge.from === node && edge.to === node && edge.p.key === row.remote_interface && edge.q.key === row.local_interface);
    if (prior) { prior.observations.push(row); prior.both = true; continue; }
    edges.push({ from: node, to: node, p: noGraphPort(node, row.local_interface, { used: true }), q: noGraphPort(node, row.remote_interface, { used: true }),
      kind: "tap_forwarding", directional: true, classification: row.classification, stale: row.freshness === "stale", observations: [row], passed: [] });
  }
  if (view === "physical") for (const row of index.rows) {
    // A mesh access point has no cable. Its radio uplink still places it on the network.
    if (row.relationship_type !== "controller_uplink" || !row.remote_device || row.context.layer !== "wireless"
      || index.crossesSites(row.local_device, row.remote_device)) continue;
    const from = device(row.remote_device), to = device(row.local_device);
    if (from === to) continue;
    const prior = edges.find((edge) => edge.kind === "wireless_uplink" && edge.from === from && edge.to === to);
    if (prior) { prior.observations.push(row); if (row.freshness !== "stale") prior.stale = false; continue; }
    edges.push({ from, to, p: noGraphPort(from, "Mesh", { used: true, bus: true }), q: noGraphPort(to, "Mesh uplink", { used: true, bus: true }),
      kind: "wireless_uplink", directional: false, classification: row.classification, stale: row.freshness === "stale", observations: [row], passed: [] });
  }
  for (const [key, state] of index.states) {
    const a = state.attributes;
    if (key === "hub:gateway" || index.attachmentUnresolved(key) || a.topology_role !== "endpoint" &&
      (a.kind === "hub" || a.hub_type || ["switch", "router", "firewall", "access_point", "remote_gateway"].includes(a.topology_role))) device(key);
  }
  for (const row of index.rows) if (["unifi_device", "interface_inventory"].includes(row.relationship_type) && row.local_device) device(row.local_device);
  for (const row of index.rows) {
    const kind = row.relationship_type, layer = (row.context || {}).layer;
    if (!row.remote_device || layer === "monitoring" || !["controller_client_port", "mac_reachability"].includes(kind) || passive(row)) continue;
    const [local, localPort] = index.endpoint(row, "local"), [key, remotePort] = index.endpoint(row, "remote");
    if (key === local || index.crossesSites(local, key) || kind === "mac_reachability" && !/endpoint$|^Proxmox host$/i.test(index.role(key))) continue;
    const from = device(local), to = device(key);
    const p = noGraphPort(from, localPort, { used: true }), q = noGraphPort(to, remotePort, { used: true });
    const type = layer === "wireless" ? "wireless_uplink" : "endpoint_reachability";
    const existing = edges.find((e) => e.from === from && e.to === to && e.p === p && (e.kind === type || e.kind === "physical_cabling"));
    if (existing) existing.observations.push(row);
    else edges.push({ from, to, p, q, kind: type, directional: false, classification: row.classification === "conflicting" ? "conflicting" : "inferred",
      stale: row.freshness === "stale", observations: [row], passed: [] });
  }
  if (view === "physical") {
    // A Wi-Fi client is on the access point it is connected to, whichever switches hear its address behind that.
    const latest = new Map();
    for (const row of index.rows) {
      if (row.relationship_type !== "wireless_association" || !row.remote_device || row.freshness !== "current" || index.crossesSites(row.local_device, row.remote_device)) continue;
      const key = index.canon(row.local_device), prior = latest.get(key);
      if (!prior || String(row.observed_at) > String(prior.observed_at)) latest.set(key, row);
    }
    for (const [key, row] of latest) {
      if (key === index.canon(row.remote_device) || index.role(key) && !/endpoint$/i.test(index.role(key))) continue;
      const ap = device(row.remote_device), client = device(key);
      edges.push({ from: ap, to: client, p: noGraphPort(ap, "Wi-Fi clients", { used: true, bus: true }), q: noGraphPort(client, "Wi-Fi", { used: true, bus: true }),
        kind: "endpoint_reachability", directional: false, classification: row.classification, stale: false, observations: [row], passed: [] });
    }
    // A guest has no cable of its own. It is on the network through the Proxmox host it runs on.
    for (const row of index.rows) {
      if (row.relationship_type !== "guest_placement" || !row.remote_device || row.freshness !== "current" || (row.context || {}).status !== "running") continue;
      const host = device(row.remote_device), guest = device(row.local_device);
      if (host === guest || edges.some((edge) => edge.kind === "guest_host" && edge.to === guest)) continue;
      edges.push({ from: host, to: guest, p: noGraphPort(host, "Guests", { used: true, bus: true }), q: noGraphPort(guest, "Host", { used: true, bus: true }),
        kind: "guest_host", directional: false, classification: row.classification, stale: false, observations: [row], passed: [] });
    }
    // Nothing reports the port of these devices, but the map knows what they are behind, for example a router on its own firewall port.
    const linked = new Set(edges.flatMap((edge) => edge.kind === "guest_host" ? [edge.to] : [edge.from, edge.to]));
    for (const node of [...nodes.values()]) {
      if (linked.has(node) || node.role !== "Proxmox host" && !(index.attachmentUnresolved(node.key) && (!node.role || /endpoint$/i.test(node.role)))) continue;
      const state = [node.key].concat(index.members.get(node.key) || []).map((key) => index.states.get(key))
        .find((item) => item && ["manual", "controller", "snmp", "fortigate"].includes(item.attributes.placement) && item.attributes.link);
      const parent = state && index.canon(state.attributes.link);
      if (!parent || parent === "hub:gateway" || parent === node.key || !index.states.has(parent) || index.crossesSites(parent, node.key)) continue;
      const hub = device(parent), how = state.attributes.placement;
      node.placed = hub.label;
      edges.push({ from: hub, to: node, p: noGraphPort(hub, "Learned endpoints", { used: true, bus: true }), q: noGraphPort(node, "Port not reported", { used: true, bus: true }),
        kind: "endpoint_reachability", directional: false, classification: "inferred", stale: false, passed: [],
        observations: [{ relationship_type: "map_placement", local_device: parent, local_interface: null, remote_device: node.key, remote_interface: null,
          source: "netorbit_map", classification: "inferred", freshness: "current", observed_at: null, context: { layer: "physical", placement: how } }] });
    }
  }
  for (const key of management.keys()) {
    const node = nodes.get(key);
    if (node && !edges.some((edge) => edge.from === node || edge.to === node)) nodes.delete(key);
  }
  for (const node of nodes.values()) noPhysicalFacts(index, node);
  if (view === "physical") noLinkPerformance(edges, noPerformance(index).devices);
  const graph = noFilterGraph(entities, "physical", filters, names, { view: "physical", nodes: [...nodes.values()], edges, expanded });
  return view === "performance" ? graph : noGroupLeaves(graph);
}

const noIsMacPort = (key) => /^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$/i.test(key == null ? "" : key);

/** A device can report one port by name in one source and by its hardware address in another. Two links that share
    a port on the same pair of devices are then one cable, drawn once under the port's name. */
function noFoldMacPorts(edges) {
  const kinds = ["physical_cabling", "protocol_adjacency", "controller_uplink"], kept = new Set(edges);
  const view = (edge, from) => edge.from === from ? [edge.p, edge.q] : [edge.q, edge.p];
  const fold = (edge, into) => {
    kept.delete(edge);
    into.observations.push(...edge.observations);
    into.stale = into.stale && edge.stale;
    if (edge.kind === "physical_cabling" && into.kind !== "physical_cabling") Object.assign(into, { kind: edge.kind, classification: edge.classification });
    else if (edge.classification === "conflicting" && into.kind !== "physical_cabling") into.classification = "conflicting";
  };
  const links = edges.filter((edge) => kinds.includes(edge.kind) && edge.from !== edge.to);
  const between = (edge) => links.filter((o) => o !== edge && kept.has(o) && [o.from, o.to].includes(edge.from) && [o.from, o.to].includes(edge.to));
  // One end named by address, then both ends.
  for (const both of [false, true]) for (const edge of links) {
    const macs = [edge.p, edge.q].map((port) => noIsMacPort(port.key));
    if (!kept.has(edge) || !macs.some(Boolean) || both && !macs.every(Boolean)) continue;
    const same = between(edge).filter((o) => {
      const other = view(o, edge.from);
      if (both) return other.every((port) => !noIsMacPort(port.key));
      return [0, 1].some((i) => macs[i] && !noIsMacPort(other[i].key) && other[i].key != null && other[1 - i] === [edge.p, edge.q][1 - i]);
    });
    if (same.length === 1) fold(edge, same[0]);
  }
  for (const edge of edges) if (!kept.has(edge)) for (const [node, port] of [[edge.from, edge.p], [edge.to, edge.q]]) {
    if (![...kept].some((o) => o.p === port || o.q === port)) for (const [key, value] of node.ports) if (value === port) node.ports.delete(key);
  }
  return kept;
}

function noWirelessGraph(index, filters, expanded) {
  const nodes = new Map(), edges = new Map(), clients = new Map(), collapsed = new Set();
  const device = (key) => noMap(nodes, index.canon(key), () => noGraphNode(index, key));
  const terms = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean);
  const searching = terms.length || filters.vlan;
  for (const row of index.rows) {
    if (row.relationship_type === "unifi_device" && row.context.device_role === "access_point") device(row.local_device);
    if (row.relationship_type === "wireless_association" && row.remote_device && !index.crossesSites(row.local_device, row.remote_device)) {
      const key = index.canon(row.local_device), prior = clients.get(key);
      if (!prior || Number(row.freshness === "current") > Number(prior.freshness === "current")
        || row.freshness === prior.freshness && String(row.observed_at) > String(prior.observed_at)) clients.set(key, row);
    }
  }
  const add = (from, to, kind, row, a, b) => {
    const wired = kind !== "wireless_uplink" && kind !== "endpoint_reachability";
    const peers = [...edges.values()].filter((edge) => wired && edge.from === from && edge.to === to && edge.kind in NO_LINK_RANK &&
      (a == null || edge.p.key == null || a === edge.p.key) && (b == null || edge.q.key == null || b === edge.q.key));
    const edge = peers.length === 1 ? peers[0] : noMap(edges, JSON.stringify([from.key, to.key, kind, a, b]), () => ({
      from, to, p: kind === "wireless_uplink" ? noGraphPort(from, "Mesh", { used: true, bus: true }) : noGraphPort(from, a, { used: true }),
      q: kind === "wireless_uplink" ? noGraphPort(to, "Mesh uplink", { used: true, bus: true }) : noGraphPort(to, b, { used: true }), kind,
      directional: false, classification: row.classification, stale: true, observations: [], passed: [],
    }));
    edge.observations.push(row);
    edge.stale = edge.stale && row.freshness !== "current";
    if (edge.p.key == null && a != null) edge.p = noGraphPort(from, a, { used: true });
    if (edge.q.key == null && b != null) edge.q = noGraphPort(to, b, { used: true });
    if (row.classification === "conflicting") edge.classification = "conflicting";
  };
  const rank = (row) => row.relationship_type in NO_LINK_RANK ? NO_LINK_RANK[row.relationship_type] : 3;
  for (const row of index.rows.slice().sort((a, b) => rank(a) - rank(b))) {
    if (!row.remote_device || row.context.inline_pair || row.context.layer === "monitoring" ||
        index.crossesSites(row.local_device, row.remote_device)) continue;
    if (row.relationship_type === "controller_uplink" && row.context.layer === "wireless") {
      add(device(row.remote_device), device(row.local_device), "wireless_uplink", row,
        index.endpoint(row, "remote")[1], index.endpoint(row, "local")[1]);
      continue;
    }
    if (["controller_uplink", "protocol_adjacency", "physical_cabling"].includes(row.relationship_type)
        && (row.context.layer || "physical") === "physical") {
      const from = index.canon(row.local_device), to = index.canon(row.remote_device);
      if (from === to || ![from, to].some((key) => index.role(key) === "Access point")) continue;
      const reverse = index.role(from) === "Access point" && row.relationship_type === "controller_uplink"
        || index.role(from) === "Access point" && index.role(to) !== "Access point";
      const ports = [index.endpoint(row, "local")[1], index.endpoint(row, "remote")[1]];
      add(device(reverse ? to : from), device(reverse ? from : to), row.relationship_type, row,
        ports[reverse ? 1 : 0], ports[reverse ? 0 : 1]);
    }
  }
  // Follow the wired links between switches, from the one behind each access point to the gateway.
  if (edges.size) {
    const trunk = (key) => ["Switch", "Firewall", "Router", "Gateway", "Remote gateway"].includes(index.role(key)) || key === "hub:gateway";
    const wired = new Map();
    for (const row of index.rows) {
      const c = row.context, kind = row.relationship_type;
      if (!(kind in NO_LINK_RANK) || !row.remote_device || (c.layer || "physical") !== "physical" || index.crossesSites(row.local_device, row.remote_device)) continue;
      const a = index.canon(row.local_device), b = index.canon(row.remote_device);
      if (a === b || !trunk(a) || !trunk(b)) continue;
      const [near, far] = [index.endpoint(row, "local")[1], index.endpoint(row, "remote")[1]];
      noMap(wired, a, () => []).push({ peer: b, row, own: near, other: far });
      noMap(wired, b, () => []).push({ peer: a, row, own: far, other: near });
    }
    for (const list of wired.values()) list.sort((x, y) => rank(x.row) - rank(y.row));
    // Each site has its own gateway. The links of a remote site end at that one.
    const queue = ["hub:gateway", ...[...wired.keys()].filter((key) => index.role(key) === "Remote gateway")];
    const toward = new Map(queue.map((key) => [key, null]));
    for (let i = 0; i < queue.length; i++) for (const { peer } of wired.get(queue[i]) || []) {
      if (!toward.has(peer)) { toward.set(peer, queue[i]); queue.push(peer); }
    }
    const placed = new Set();
    for (const start of [...nodes.keys()]) for (let key = start; toward.get(key) && !placed.has(key); key = toward.get(key)) {
      placed.add(key);
      for (const link of wired.get(key)) if (link.peer === toward.get(key)) {
        add(device(link.peer), device(key), link.row.relationship_type, link.row, link.other, link.own);
      }
    }
  }
  const groups = new Map();
  for (const [key, row] of clients) {
    const c = row.context, ap = device(row.remote_device);
    if (searching && (!terms.every((term) => [ap.label, index.label(key), index.site(ap.key), c.ssid, c.band].join(" ").toLowerCase().includes(term))
      || filters.vlan && String(c.vlan_id) !== filters.vlan.trim())) continue;
    noMap(groups, ap, () => []).push([key, row]);
  }
  for (const [ap, members] of groups) {
    ap.group = true;
    ap.lines = [`${members.length} associated ${members.length === 1 ? "client" : "clients"}`];
    if (!expanded.has(ap.key) && !searching || expanded.has(`!${ap.key}`)) {
      collapsed.add(ap.key);
      continue;
    }
    for (const [key, row] of members.slice(0, 30)) {
      const c = row.context, client = device(key);
      client.lines = [[c.ssid, c.band, c.channel != null ? `ch ${c.channel}` : "", c.vlan_id != null ? `VLAN ${c.vlan_id}` : ""].filter(Boolean).join(" · ")];
      add(ap, client, "endpoint_reachability", row, c.ssid || "SSID unknown", c.band || "Radio unknown");
    }
  }
  const cables = noFoldMacPorts([...edges.values()]);
  for (const [key, edge] of edges) if (!cables.has(edge)) edges.delete(key);
  const used = new Set([...edges.values()].flatMap((edge) => [edge.p, edge.q]));
  for (const node of nodes.values()) for (const [key, port] of node.ports) if (port.used && !used.has(port)) node.ports.delete(key);
  for (const node of nodes.values()) {
    const site = index.site(node.key), home = index.site("hub:gateway");
    if (site) node.lines.unshift(`Site ${site}`);
    if (site && home && site !== home) node.remoteSite = site;
  }
  return { view: "wireless", nodes: [...nodes.values()], edges: [...edges.values()], collapsed,
    truncated: [...groups].some(([ap, members]) => !collapsed.has(ap.key) && members.length > 30) };
}

/** How well a link says where a device is plugged in. A controller names the port nearest the device. A switch that
 * learned the address on a port leading to another switch or firewall only heard it pass through. */
function noAttachmentRank(graph) {
  const trunks = new Set();
  // A switch without an interface list calls a port 25 in its forwarding table and 0/25 to its neighbors. That is close
  // enough to rank a report, but not to merge two ports.
  const at = (node, port) => {
    const slot = /^(?:0\/|port\s*)?(\d+)$/i.exec(port.key == null ? "" : port.key);
    return JSON.stringify([node.key, slot ? Number(slot[1]) : port.key]);
  };
  for (const edge of graph.edges) if (["physical_cabling", "protocol_adjacency", "controller_uplink"].includes(edge.kind)) {
    const hub = (node) => String(node.key).startsWith("hub:") || !!node.chassis;
    if (hub(edge.from) && hub(edge.to)) for (const [node, port] of [[edge.from, edge.p], [edge.to, edge.q]]) if (port.key != null) trunks.add(at(node, port));
  }
  return (edge) => trunks.has(at(edge.from, edge.p)) ? 3
    : edge.observations.some((row) => ["controller_client_port", "wireless_association"].includes(row.relationship_type)) ? 0
      : edge.observations.some((row) => row.relationship_type === "map_placement") ? 2 : 1;
}

function noGroupLeaves(graph) {
  const rank = noAttachmentRank(graph), passing = (edge) => edge.kind === "endpoint_reachability" && rank(edge) === 3;
  // Once something says where a device is plugged in, a switch that only heard it pass through adds nothing.
  const attached = new Set(graph.edges.filter((edge) => !passing(edge) && edge.kind !== "guest_host").flatMap((edge) => [edge.from, edge.to]));
  graph = { ...graph, edges: graph.edges.filter((edge) => !passing(edge) || !attached.has(edge.to)) };
  if (graph.searching) return graph;
  const connections = new Map(), branches = new Map(), closed = new Set();
  for (const edge of graph.edges) {
    noMap(connections, edge.from, () => []).push(edge);
    noMap(connections, edge.to, () => []).push(edge);
  }
  for (const node of graph.nodes) {
    const edges = connections.get(node) || [];
    const collect = (parent, kind) => noMap(branches, `${kind}:${parent ? parent.key : "standalone"}`, () => ({ parent, guests: kind === "guests", wifi: kind === "wifi", items: [] })).items.push(node);
    if (!edges.length && node.health && graph.nodes.length > 32) collect(null, "group");
    if (!edges.length && graph.view === "physical" && node.attachmentUnresolved &&
      (!node.role || /endpoint$/i.test(node.role))) collect(null, "group");
    if (edges.length && edges.every((edge) => ["endpoint_reachability", "guest_host"].includes(edge.kind) && edge.to === node)) {
      const guest = edges.find((edge) => edge.kind === "guest_host");
      const preferred = guest || edges.slice().sort((a, b) => Number(!!a.stale) - Number(!!b.stale) || rank(a) - rank(b) || noNatural(a.from.key, b.from.key))[0];
      collect(preferred.from, guest ? "guests" : preferred.observations.some((row) => row.relationship_type === "wireless_association") ? "wifi" : "group");
    }
  }
  const nodes = new Set(graph.nodes), edges = new Set(graph.edges);
  for (const [branch, { parent, guests, wifi, items }] of branches) {
    items.sort((a, b) => noNatural(a.label, b.label) || noNatural(a.key, b.key));
    if (wifi) {
      // The access point's own box counts its clients and opens to list them. A wire for each would bury the cabling.
      const names = graph.edges.filter((edge) => edge.from === parent && edge.observations.some((row) => row.relationship_type === "wireless_association"))
        .map((edge) => edge.to.label).sort(noNatural);
      parent.group = true;
      parent.lines.push(`${names.length} Wi-Fi ${names.length === 1 ? "client" : "clients"}`);
      if (graph.expanded.has(parent.key)) parent.lines.push(...names.slice(0, 40).map((name) => `– ${name}`), ...(names.length > 40 ? [`and ${names.length - 40} more`] : []));
      else closed.add(parent.key);
      for (const node of items) {
        for (const edge of connections.get(node) || []) edges.delete(edge);
        nodes.delete(node);
      }
      continue;
    }
    const key = `${graph.view}:${branch}`;
    const group = { key, label: guests ? "Virtual machines" : parent ? "Learned endpoints" : graph.view === "physical" ? "Reachable, attachment unresolved" : "Monitored devices",
      role: "Group", ports: new Map(), group: true, lines: [guests ? `${items.length} running ${items.length === 1 ? "guest" : "guests"} · see Virtual` : `${items.length} ${items.length === 1 ? "device" : "devices"}`], details: items.map((node) => node.label) };
    nodes.add(group);
    const open = graph.expanded.has(key);
    if (!open) closed.add(key);
    const reachability = [...new Set(items.flatMap((node) => connections.get(node) || []))];
    if (!open) {
      for (const edge of reachability) edges.delete(edge);
      for (const node of items) nodes.delete(node);
    }
    if (parent) {
      const port = noGraphPort(parent, guests ? "Guests" : group.label, { used: true, bus: true });
      edges.add({ from: parent, to: group, p: port, q: noGraphPort(group, guests ? "Host" : "Learned addresses"), kind: guests ? "guest_host" : "endpoint_reachability",
        classification: "inferred", observations: reachability.flatMap((edge) => edge.observations), passed: [] });
    }
  }
  const used = new Set([...edges].flatMap((edge) => [edge.p, edge.q]));
  for (const node of nodes) for (const [key, port] of node.ports) if (port.used && !used.has(port)) node.ports.delete(key);
  return { ...graph, nodes: [...nodes], edges: [...edges], collapsed: closed };
}

function noPhysicalFacts(index, node) {
  if (node.chassis) return;
  const keys = [node.key].concat(index.members.get(node.key) || []);
  const reports = index.rows.filter((row) => ["unifi_device", "controller_uplink"].includes(row.relationship_type) && keys.includes(row.local_device));
  const inventory = index.inventory(node.key).filter((iface) => noPhysicalPort(iface) && !index.aggregate(node.key, iface.name));
  const up = inventory.filter((i) => i.oper_status === 1 || i.up === true).length;
  const wireless = reports.find((row) => row.relationship_type === "controller_uplink" && row.context.layer === "wireless");
  const offline = reports.length && reports.filter((r) => r.relationship_type === "unifi_device").some((r) => r.context.connected === false)
    && !reports.some((r) => r.context.connected === true);
  const line = [node.address, inventory.length ? `${up} of ${inventory.length} ports up` : ""].filter(Boolean).join(" · ");
  node.attachmentUnresolved = index.attachmentUnresolved(node.key);
  node.lines = [line || "No address reported"];
  const guest = index.rows.find((row) => row.relationship_type === "guest_placement" && row.freshness === "current" && index.canon(row.local_device) === index.canon(node.key));
  const home = index.site("hub:gateway"), site = index.site(node.key);
  if (guest && guest.context.host) {
    node.attachmentUnresolved = false;
    node.lines.push(`Runs on ${guest.context.host} · see Virtual`);
  } else if (home && site && home !== site) {
    node.attachmentUnresolved = false;
    node.remoteSite = site;
    node.lines.push(`Remote site ${site} · see Logical`);
  }
  if (node.placed) {
    node.attachmentUnresolved = false;
    node.lines.push(`Behind ${node.placed} · port not reported`);
  }
  if (node.attachmentUnresolved) node.lines.push(NO_ATTACHMENT_UNRESOLVED);
  if (wireless && !index.crossesSites(node.key, wireless.remote_device)) node.lines.push(`Wireless uplink to ${index.label(wireless.remote_device)}`);
  if (offline) node.details.push("Disconnected from its controller");
  const model = reports.map((r) => r.context.model).find(Boolean);
  if (model) node.details.push(`Model ${model}`);
}

/** Keep matching links and devices. A matching device keeps its direct links. */
function noFilterGraph(entities, view, filters, names, graph) {
  if (!noFiltered(filters)) return graph;
  const { rows } = netorbitAtlasRows(entities, view, filters, names), index = netorbitAtlasIndex(entities, names);
  const visible = new Set(rows.map((item) => item.row).filter(Boolean));
  const found = new Set(rows.filter((item) => item.kind === "interface").map((item) => index.canon(item.node)));
  const terms = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean);
  const keep = new Set(graph.nodes.filter((node) => found.has(node.key) || terms.length && !filters.vlan && !filters.subnet
    && terms.every((term) => [node.label, node.address, node.key].join(" ").toLowerCase().includes(term))));
  const edges = graph.edges.filter((edge) => edge.observations.some((row) => visible.has(row)) || keep.has(edge.from) || keep.has(edge.to));
  for (const edge of edges) keep.add(edge.from).add(edge.to);
  return { ...graph, edges, nodes: graph.nodes.filter((node) => keep.has(node)), searching: true };
}

/** One record per TAP output: what is configured, cabled, carried and received. */
function noCaptureStates(index) {
  const outputs = new Map(), zeek = new Map();
  for (const row of index.rows) {
    const c = row.context || {};
    if (row.relationship_type === "tap_port" && c.port_role === "monitor_output") {
      outputs.set(JSON.stringify([row.local_device, row.local_interface]), { tap: row.local_device, output: row.local_interface, port: row, copies: [], cables: [], deliveries: [], counters: [], paths: [] });
    } else if (row.relationship_type === "monitoring_metric" && c.key === "corelight.zeek_processed_packets") {
      noMap(zeek, index.canon(row.local_device), () => []).push(row);
    }
  }
  const at = (tap, output) => outputs.get(JSON.stringify([tap, output]));
  const fields = { monitor_copy: "copies", monitor_cabling: "cables", capture_delivery: "deliveries",
    capture_telemetry: "counters", capture_path: "paths" };
  for (const row of index.rows) {
    const c = row.context || {}, kind = row.relationship_type;
    const record = kind === "monitor_copy" ? at(row.local_device, row.remote_interface) : ["monitor_cabling", "capture_delivery"].includes(kind) ? at(row.local_device, row.local_interface)
      : fields[kind] ? at(c.tap_id, c.output) : null;
    if (record) record[fields[kind]].push(row);
  }
  for (const record of outputs.values()) {
    const verified = (row) => row.freshness === "current" && row.classification === "confirmed";
    const processors = new Set([...record.cables.filter((row) => verified(row) && row.context.remote_device_resolution === "resolved"),
      ...record.paths.filter(verified)].map((row) => index.canon(row.remote_device)));
    record.processing = [...processors].flatMap((key) => zeek.get(key) || []);
    const same = (row, cable) => index.canon(row.local_device) === index.canon(cable.remote_device)
      && index.port(row.local_device, row.local_interface) === index.port(cable.remote_device, cable.remote_interface);
    record.same = same;
    record.receiving = new Map(record.cables.map((cable) => {
      const c = cable.context, reported = c.capture_interface || {};
      const readings = record.counters.filter((row) => same(row, cable) && verified(row) && row.context.stage === "operational_link"
        && row.context.observation && row.context.observation !== "unknown" && row.observed_at)
        .map((row) => ({ state: row.context.observation, at: row.observed_at, source: row.source }));
      if (["up", "down"].includes(c.capture_link) && reported.observed_at) {
        readings.push({ state: c.capture_link, at: reported.observed_at, source: reported.source });
      }
      readings.sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
      const latest = readings[0], simultaneous = latest && readings.filter((row) => Date.parse(row.at) === Date.parse(latest.at));
      const states = new Set((simultaneous || []).map((row) => row.state === "lower_layer_down" ? "down" : row.state));
      return [cable, states.size > 1 ? { ...latest, state: "conflicting" }
        : latest || { state: c.capture_link || "unknown", at: reported.observed_at, source: reported.source }];
    }));
    const configured = record.port.context.reported_interfaces || [];
    const values = new Set(configured.filter((row) => row.freshness === "current").map((row) =>
      row.oper_status === 1 || row.up === true ? "up" : row.oper_status === 2 || row.oper_status === 7 || row.up === false ? "down" : null).filter(Boolean));
    record.outputLink = values.size === 1 ? [...values][0] : values.size ? "conflicting" : "unknown";
  }
  return [...outputs.values()].sort((a, b) => noNatural(a.tap, b.tap) || noNatural(a.output, b.output));
}

/** Whether the receiving end of a TAP output gets traffic now, from its own counters. */
function noTapReceipt(record) {
  if (!record.copies.length) return { kind: "off", text: record.cables.length ? "Cabled, no copy configured" : record.outputLink === "up" ? "Link up, configuration unknown" : "Unused output", reading: "", at: null };
  if (!record.cables.length) return { kind: "off", text: "Not connected", reading: "", at: null };
  if (!record.cables.some((row) => row.classification === "confirmed" && row.freshness === "current")) return { kind: "warn", text: "Cabling unresolved", reading: "", at: null };
  const rate = (c) => /(?:bps|pps|\/s)$/i.test(c.units || "") && c.value != null;
  const samples = record.counters.filter((row) => { const c = row.context;
    return c.stage === "interface_ingress" && (rate(c) || c.observation) && record.cables.some((cable) => record.same(row, cable)) || c.stage === "application_processing" && String(c.key).startsWith("corelight.suricata_packets") && rate(c); });
  // Only the port the TAP cable is plugged into. A bridge behind it counts almost nothing of what it forwards.
  const wire = samples.filter((row) => row.context.stage === "interface_ingress" && record.cables.some((cable) => record.same(row, cable)));
  const order = (rows) => rows.slice().sort((a, b) => Number(b.freshness === "current") - Number(a.freshness === "current") || (Date.parse(b.observed_at) || 0) - (Date.parse(a.observed_at) || 0));
  const row = order(samples.some((item) => item.freshness === "current") ? samples.filter((item) => item.freshness === "current" && (wire.every((other) => other.freshness !== "current") || wire.includes(item))) : samples)[0];
  const down = [...record.receiving.values()].some((item) => ["down", "lower_layer_down", "not_present"].includes(item.state));
  if (down) return { kind: "bad", text: "Link down", reading: "", at: row ? row.observed_at : null };
  if (!row) return { kind: "warn", text: "No traffic counter", reading: "", at: null };
  const c = row.context, reading = rate(c) ? noMeasure(c.value, c.units) : "", at = row.observed_at;
  if (row.freshness !== "current" || row.classification !== "confirmed") return { kind: "warn", text: "No recent reading", reading, at };
  return c.observation === "observed" || c.value > 0 && rate(c) ? { kind: "good", text: "Receiving", reading, at } : { kind: "bad", text: "No traffic", reading, at };
}

/** Endpoints → inline pairs → outputs → capture interface → bridge → guest, or straight to a sensor. */
function noCaptureGraph(entities, filters, names) {
  const index = netorbitAtlasIndex(entities, names), nodes = new Map(), edges = [];
  const make = (key, col, extra) => noMap(nodes, key, () => ({ key, col, ports: new Map(), details: [], lines: [], unresolved: false, ...extra }));
  const link = (from, to, p, q, kind, row, extra = {}) => {
    p.used = q.used = true;
    const prior = edges.find((edge) => edge.from === from && edge.to === to && edge.p === p && edge.q === q && edge.kind === kind);
    if (prior) { prior.observations.push(row); return prior; }
    const edge = { from, to, p, q, kind, directional: true, classification: row.classification, stale: row.freshness === "stale", observations: [row], passed: [], ...extra };
    edges.push(edge);
    return edge;
  };
  const pairs = new Map();
  const pairNode = (tap, a, b) => {
    const ports = [a, b].sort(noNatural), key = `${tap}#${ports.join("|")}`;
    const node = make(key, 1, { label: `${index.label(tap)} · ${ports.join(" ↔ ")}`, role: "TAP inline pair", chassis: true, tap, jump: { view: "physical", query: "" } });
    for (const port of ports) { noGraphPort(node, port, { side: "left" }); pairs.set(JSON.stringify([tap, port]), node); }
    return node;
  };
  for (const row of index.rows) if (row.relationship_type === "tap_forwarding") pairNode(row.local_device, row.local_interface, row.remote_interface);
  for (const row of index.rows) if (row.relationship_type === "monitor_copy") pairNode(row.local_device, row.context.observed_direction.from, row.context.observed_direction.to);
  for (const row of index.rows) {
    if (row.relationship_type !== "physical_cabling") continue;
    for (const [tap, port, peer, peerPort] of [[row.local_device, row.local_interface, row.remote_device, row.remote_interface], [row.remote_device, row.remote_interface, row.local_device, row.local_interface]]) {
      const pair = pairs.get(JSON.stringify([tap, port]));
      if (!pair || !peer || String(peer).startsWith("tap:")) continue;
      const base = noGraphNode(index, peer);
      const node = make(base.key, 0, { ...base, unresolved: base.unresolved || !row.context.remote_declared && ["unresolved", "ambiguous"].includes(row.context.remote_device_resolution) });
      node.lines = [node.address || "Inline endpoint"];
      link(node, pair, noGraphPort(node, index.port(peer, peerPort)), noGraphPort(pair, port, { side: "left" }), "physical_cabling", row, { directional: false });
    }
  }
  for (const record of noCaptureStates(index)) {
    const tap = record.tap, cable = record.cables[0], usage = record.port.context.output_usage;
    const state = record.copies.length ? cable ? "" : "Copy configured, no cable" : cable ? "Cabled, no copy configured" :
      usage === "link_reported_without_configuration" ? "Link up, configuration unknown" : "Unused output";
    const node = make(`${tap}>${record.output}`, 2, { label: `Output ${record.output}`, role: ["TAP output", record.port.context.aggregation_configured ? "aggregated" : ""].filter(Boolean).join(", "),
      output: true, unused: !record.copies.length && !cable, uncabled: !!record.copies.length && !cable, lines: [state || "Copy configured and cabled", record.outputLink === "unknown" ? "Output link not reported" : `Output link ${noWords(record.outputLink)}`], capture: record });
    const groups = new Map();
    for (const row of record.copies) noMap(groups, [row.context.observed_direction.from, row.context.observed_direction.to].sort(noNatural).join(" ↔ "), () => []).push(row);
    for (const [title, rows] of groups) {
      const { from, to } = rows[0].context.observed_direction, pair = pairNode(tap, from, to);
      const both = new Set(rows.map((row) => row.context.observed_direction.from)).size > 1;
      const text = both ? `${title} (both ways)` : `${from} → ${to} only`;
      const out = noGraphPort(pair, both ? `Copy ${title}` : `Copy ${from} → ${to}`, { side: "right" });
      for (const row of rows) link(pair, node, out, noGraphPort(node, text, { side: "left" }), "monitor_copy", row);
    }
    for (const row of record.cables) {
      const c = row.context || {}, host = index.canon(row.remote_device), virtual = String(host).startsWith("proxmox:");
      const tool = { corelight: "Corelight sensor", netmon: "NetMon capture" }[c.tool] || "Capture device";
      const known = index.known(row.remote_device), port = index.endpoint(row, "remote")[1];
      const target = make(`${host}/${port}`, 3, { label: virtual ? `${index.label(host)} · ${port}` : known ? index.label(row.remote_device) : c.remote_reference || String(row.remote_device),
        role: virtual ? "Capture interface on host" : `${tool}, direct`, unresolved: !known && c.remote_device_resolution !== "resolved",
        details: [index.address(row.remote_device) || "", c.remote_device_resolution ? `Device ${c.remote_device_resolution}` : ""].filter(Boolean),
        jump: virtual ? { view: "virtual", query: index.label(host) } : null });
      const speed = (c.capture_interface || {}).speed_mbps, status = record.receiving.get(row);
      const down = ["down", "lower_layer_down", "not_present"].includes(status.state);
      target.lines = [status.state === "up" ? `Link up${speed ? " · " + noSpeedText(speed) : ""}`
        : down ? "Link down" : ["stale", "conflicting"].includes(status.state) ? `Link state ${status.state}` : "Link state not reported"];
      const receipt = noTapReceipt(record);
      if (record.cables.length === 1 && !down) target.lines.push([receipt.text, receipt.kind === "good" && receipt.reading].filter(Boolean).join(" · "));
      link(node, target, noGraphPort(node, "Cable", { side: "right" }), noGraphPort(target, port == null ? "Port not reported" : port), "monitor_cabling", row, { down });
    }
  }
  const paths = index.rows.filter((row) => row.relationship_type === "capture_path");
  const guest = (key) => String(key).includes(":guest:");
  const depth = new Map();
  // Rows follow the path outward from the cable, so a source is always placed before its target.
  for (let pass = 0; pass < 8; pass++) for (const row of paths) {
    const [local, localPort] = index.endpoint(row, "local"), [remote, remotePort] = index.endpoint(row, "remote");
    const a = `${local}/${localPort}`, b = `${remote}/${remotePort}`;
    const from = nodes.get(a);
    if (!from || depth.has(row)) continue;
    const c = row.context || {}, isGuest = guest(row.remote_device);
    const target = make(isGuest ? index.canon(row.remote_device) : b, from.col + 1, isGuest
      ? { label: index.label(row.remote_device), role: index.role(row.remote_device), lines: ["Configured path"], jump: { view: "virtual", query: index.label(row.remote_device) } }
      : { label: String(row.remote_interface), role: `Bridge on ${index.label(row.remote_device)}`, lines: ["Configured path"], jump: { view: "virtual", query: index.label(row.remote_device) } });
    if (isGuest) make(b, from.col + 1, { ghost: target });
    depth.set(row, true);
    const label = isGuest ? [row.remote_interface, c.vlan_id == null ? "" : `VLAN ${c.vlan_id}`].filter(Boolean).join(" · ") : "Member";
    link(from, target, noGraphPort(from, from.col === 3 ? "Bridge member" : "Guests", { side: "right" }), noGraphPort(target, label, { side: "left" }), "capture_path", row);
  }
  const graph = { view: "monitoring", nodes: [...nodes.values()].filter((node) => !node.ghost), edges, truncated: false,
    columns: ["Inline endpoints", "Inline pairs", "TAP outputs", "Capture interface", "Bridge", "Guest"] };
  if (!noFiltered(filters)) return graph;
  // Follow a match along the whole capture path, not only one step.
  const visible = new Set(netorbitAtlasRows(entities, "monitoring", filters, names).rows.map((item) => item.row));
  const terms = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean);
  const start = graph.nodes.filter((node) => terms.length && terms.every((t) => [node.label, node.address, ...node.ports.keys()].join(" ").toLowerCase().includes(t)));
  const seeds = new Set(start);
  for (const edge of edges) if (edge.observations.some((row) => visible.has(row))) seeds.add(edge.from).add(edge.to);
  for (const record of noCaptureStates(index)) if (visible.has(record.port)) seeds.add(nodes.get(`${record.tap}>${record.output}`));
  const keep = noGraphReach(graph, [...seeds]);
  return { ...graph, nodes: graph.nodes.filter((node) => keep.has(node)), edges: edges.filter((edge) => keep.has(edge.from) && keep.has(edge.to)), searching: true };
}

/** Everything upstream and downstream of the given nodes, without turning around on the way. */
function noGraphReach(graph, seeds) {
  const keep = new Set(seeds), next = new Map(), prior = new Map();
  for (const edge of graph.edges) {
    const a = noGraphRank(edge.from), b = noGraphRank(edge.to);
    const [low, high] = a <= b ? [edge.from, edge.to] : [edge.to, edge.from];
    noMap(next, low, () => []).push(high);
    noMap(prior, high, () => []).push(low);
  }
  for (const map of [next, prior]) {
    const queue = seeds.slice(), seen = new Set(seeds);
    while (queue.length) for (const node of map.get(queue.shift()) || []) if (!seen.has(node)) { seen.add(node); keep.add(node); queue.push(node); }
  }
  return keep;
}
const noGraphRank = (node) => node.rank != null ? node.rank : node.col || 0;

function noVirtualDetails(row) {
  const c = row.context || {};
  const link = c.up == null ? "" : c.up ? "Link up" : "Link down";
  const active = c.active == null ? "" : c.active ? "Active in Proxmox" : "Inactive in Proxmox";
  const list = (value) => value && value.length ? value.join(", ") : "";
  return [noSentence(row.classification), row.freshness === "stale" ? "Stale" : "", noAtlasSource(row.source),
    row.observed_at && new Date(row.observed_at).toLocaleString(), c.status_value, c.status,
    c.uptime != null ? `Uptime ${Math.floor(c.uptime / 3600)} h` : "", c.template ? "Template" : "",
    c.mac && `MAC ${c.mac}`, list(c.altnames) && `Alternate names ${list(c.altnames)}`, c.ip, ...(c.addresses || []), link, active,
    c.link_down ? "Administratively disconnected" : "", noSpeedText(c.speed_mbps),
    c.bridge && `Bridge ${c.bridge}`, c.bridge_resolution === "unresolved" ? "Bridge not resolved in host inventory" : "",
    c.member_resolution === "unresolved" ? "Member not resolved in host inventory" : "", c.vlan_id != null ? `VLAN ${c.vlan_id}` : "",
    c.vlan_aware ? "VLAN-aware" : "", c.bridge_vids && `Bridge VLANs ${c.bridge_vids}`,
    list(c.trunk_vlans) && `Trunk VLANs ${list(c.trunk_vlans)}`, list(c.bridge_ports) && `Members ${list(c.bridge_ports)}`,
    list(c.bond_members) && `Bond members ${list(c.bond_members)}`,
    c.physical_reachability && c.physical_reachability.length ? "Learned MAC reachability available in relationship records" : "",
  ].filter(Boolean);
}

const NO_VIRTUAL_ROLES = { bridge: "Bridge", OVSBridge: "Bridge", bond: "Bond", OVSBond: "Bond", eth: "Physical NIC", vlan: "VLAN interface" };

const noMac = (value) => String(value || "").toLowerCase();

/** What each host port connects to: a recorded cable or neighbor, else the switch port that hears it or the guests behind it. */
function noHostCables(index, ifaces) {
  const cables = [], capture = new Set(), id = (row, side) => JSON.stringify(index.endpoint(row, side));
  const load = new Map(), heard = new Map();
  for (const row of index.rows) {
    if (row.relationship_type === "capture_path") {
      capture.add(id(row, "local"));
      capture.add(id(row, "remote"));
    }
    const mac = noMac((row.context || {}).mac);
    if (["mac_reachability", "controller_client_port"].includes(row.relationship_type) && mac && row.local_interface != null) {
      noMap(load, id(row, "local"), () => new Set()).add(mac);
      if (row.freshness === "current") noMap(heard, mac, () => []).push(row);
    }
    if (!["physical_cabling", "protocol_adjacency", "monitor_cabling"].includes(row.relationship_type)
      || row.relationship_type === "protocol_adjacency" && (row.context || {}).layer === "monitoring") continue;
    for (const [side, other] of [["local", "remote"], ["remote", "local"]]) {
      const key = id(row, side), [peer, peerPort] = index.endpoint(row, other);
      if (ifaces.has(key) && peer && NO_VIRTUAL_ROLES[ifaces.get(key).context.interface_type] === "Physical NIC") cables.push({ key, peer, peerPort, row });
    }
  }
  // Every switch on the way hears a MAC. The port that hears the most of these, and the fewest others, is the nearest.
  const nearest = (reports, host) => {
    const ports = new Map();
    for (const { mac, row } of reports) {
      if (!row.local_device || row.local_interface == null || index.canon(row.local_device) === host) continue;
      noMap(ports, id(row, "local"), () => ({ row, macs: new Set() })).macs.add(mac);
    }
    return [...ports].sort(([a, x], [b, y]) => y.macs.size - x.macs.size || (load.get(a) || y.macs).size - (load.get(b) || x.macs).size || noNatural(a, b)).map(([, item]) => item)[0];
  };
  const guests = index.rows.filter((row) => row.relationship_type === "virtual_interface" && row.remote_interface && row.context.mac && row.freshness === "current");
  for (const [key, row] of ifaces) {
    if (NO_VIRTUAL_ROLES[row.context.interface_type] !== "Physical NIC" || cables.some((link) => link.key === key)) continue;
    const [host, name] = JSON.parse(key), mac = noMac(row.context.mac);
    let best = nearest([...(row.context.physical_reachability || []), ...(heard.get(mac) || [])].map((item) => ({ mac, row: item })), host), via = "";
    if (!best) {
      const bridges = [...ifaces].filter(([other, item]) => JSON.parse(other)[0] === host && (item.context.bridge_ports || []).some((port) => index.port(row.local_device, port) === name));
      const alone = bridges.filter(([, item]) => item.context.bridge_ports.filter((port) => (ifaces.get(JSON.stringify([host, index.port(row.local_device, port)])) || { context: {} }).context.interface_type === "eth").length === 1);
      if (alone.length === 1) {
        const macs = guests.filter((item) => id(item, "remote") === alone[0][0]).map((item) => noMac(item.context.mac));
        best = nearest(macs.flatMap((item) => (heard.get(item) || []).map((report) => ({ mac: item, row: report }))), host);
        via = "guests";
      }
    }
    if (!best) continue;
    const [peer, peerPort] = index.endpoint(best.row, "local");
    cables.push({ key, peer, peerPort, via, row: { ...best.row, relationship_type: "mac_reachability", classification: "inferred",
      remote_device: row.local_device, remote_interface: row.local_interface, context: { layer: "logical" } } });
  }
  return { cables, capture };
}

/** Addresses by MAC, from the map's devices and the firewall's ARP table. */
function noAddressesByMac(index) {
  const found = new Map(), add = (mac, ip) => { if (mac && ip) noMap(found, noMac(mac), () => new Set()).add(ip); };
  for (const { attributes } of index.states.values()) add(attributes.mac, attributes.ip);
  for (const row of index.rows) if (row.relationship_type === "ip_reachability" && row.freshness === "current" && row.classification !== "conflicting") add(row.context.mac, row.context.ip);
  return found;
}

/** Every guest: where it runs, whether it is up, its networks and addresses, and the switch port each depends on. */
function noGuestPanels(index, filters) {
  const of = (kind) => index.rows.filter((row) => row.relationship_type === kind), id = (row, side) => JSON.stringify(index.endpoint(row, side));
  const ifaces = new Map(of("virtual_host_interface").map((row) => [id(row, "local"), row]));
  const { cables } = noHostCables(index, ifaces), addresses = noAddressesByMac(index), hosts = new Map(), nics = new Map();
  const host = (key, c) => noMap(hosts, key, () => ({ key, label: c.host || c.name || index.label(key), status: "", guests: [] }));
  for (const row of of("virtual_host")) host(index.canon(row.local_device), row.context).status = row.context.status_value || "";
  for (const row of of("virtual_interface")) noMap(nics, index.canon(row.local_device), () => []).push(row);
  // The physical ports under a bridge, through any bond or VLAN interface.
  const below = (key, seen = new Set()) => {
    const row = ifaces.get(key);
    if (seen.has(key)) return [];
    seen.add(key);
    if (!row) return [key];
    const c = row.context;
    if (NO_VIRTUAL_ROLES[c.interface_type] === "Physical NIC") return [key];
    return [...(c.bridge_ports || []), ...(c.bond_members || []), c.parent_interface].filter(Boolean)
      .flatMap((name) => below(JSON.stringify([index.canon(row.local_device), index.port(row.local_device, name)]), seen));
  };
  const basis = (link) => link.via === "guests" ? "likely, its guests are heard there" : link.row.relationship_type === "mac_reachability" ? "likely, heard there"
    : link.row.relationship_type === "protocol_adjacency" ? "neighbor report" : "recorded cable";
  const terms = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean), vlan = (filters.vlan || "").trim(), subnet = (filters.subnet || "").trim();
  for (const row of of("guest_placement")) {
    const c = row.context, key = index.canon(row.local_device), lane = host(index.canon(row.remote_device), c);
    if (c.template) continue;
    const links = (nics.get(key) || []).slice().sort((a, b) => noNatural(a.local_interface, b.local_interface)).map((nic) => {
      const n = nic.context, own = (n.addresses || []).map((address) => address.split("/")[0]);
      const ports = nic.remote_interface ? below(id(nic, "remote")) : [];
      return { vlan: n.vlan_id, network: [n.bridge || "No bridge", n.vlan_id != null && `VLAN ${n.vlan_id}`].filter(Boolean).join(" · "), off: n.link_down,
        ips: [...new Set([...own, ...(addresses.get(noMac(n.mac)) || [])])],
        path: ports.map((port) => { const link = cables.find((item) => item.key === port), name = JSON.parse(port)[1];
          return link ? { name, to: `${index.label(link.peer)} ${index.port(link.peer, link.peerPort) || ""}`.trim(), basis: basis(link) } : { name }; }) };
    });
    const guest = { label: index.label(key), kind: `${c.kind === "lxc" ? "LXC" : "VM"} ${c.vmid == null ? "" : c.vmid}`.trim(), status: c.status, uptime: c.uptime, stale: row.freshness === "stale", links,
      use: [["CPU", c.cpu_pct], ["memory", c.memory_pct], ["disk", c.disk_pct]].filter(([, value]) => value != null).map(([name, value]) => `${name} ${Math.round(value)}%`) };
    const text = [guest.label, guest.kind, guest.status, lane.label, ...links.flatMap((link) => [link.network, ...link.ips, ...link.path.flatMap((path) => [path.name, path.to])])].join(" ").toLowerCase();
    guest.shown = terms.every((term) => text.includes(term)) && (!vlan || links.some((link) => String(link.vlan) === vlan)) && (!subnet || links.some((link) => link.ips.some((ip) => ip.includes(subnet))));
    lane.guests.push(guest);
  }
  const lines = (guest, cell) => guest.links.length ? [...guest.links.map(cell).reduce((seen, text) => seen.set(text, (seen.get(text) || 0) + 1), new Map())].map(([text, count]) => `<div>${text}${count > 1 ? ` × ${count}` : ""}</div>`).join("") : noMissing("No network adapter reported");
  return [...hosts.values()].sort((a, b) => noNatural(a.label, b.label)).map((lane) => {
    const shown = lane.guests.filter((guest) => guest.shown).sort((a, b) => Number(a.status !== "running") - Number(b.status !== "running") || noNatural(a.label, b.label));
    if (!shown.length && (terms.length || vlan || subnet)) return "";
    const running = lane.guests.filter((guest) => guest.status === "running").length;
    return noPanel([lane.label, lane.status && noSentence(lane.status), `${running} of ${lane.guests.length} running`].filter(Boolean).join(" · "), shown.length ? noTable(["Guest", "State", "Networks and addresses", "Depends on"], shown.map((guest) => [
      `<b>${noEsc(guest.label)}</b><br>${noMissing(guest.kind)}`,
      `${noState(guest.status === "running" ? "good" : "off", noSentence(guest.status || "not reported"))}${guest.status === "running" && guest.uptime != null ? `<br>${noMissing(`Up ${noDuration(guest.uptime)}`)}` : ""}${guest.use.length ? `<br>${noMissing(guest.use.join(" · "))}` : ""}${guest.stale ? ` ${noMissing("stale")}` : ""}`,
      lines(guest, (link) => `${noEsc(link.network)} · ${link.off ? noMissing("disconnected") : link.ips.length ? noEsc(link.ips.join(", ")) : noMissing("no address seen")}`),
      lines(guest, (link) => link.path.length ? link.path.map((path) => path.to ? `${noEsc(`${path.name} → ${path.to}`)} ${noMissing(path.basis)}` : `${noEsc(path.name)} ${noMissing("switch port not known")}`).join("<br>") : noMissing("Stays inside the host")),
    ]), `Guests on ${lane.label}`) : `<p>${noMissing("No guests reported")}</p>`);
  }).join("");
}

/** A lane per host: physical NIC → bond → bridge → guest NIC. A frame shows where a guest runs; lines show forwarding. */
function netorbitVirtualGraph(entities, filters = {}, names = () => null, collapsed = new Set()) {
  const index = netorbitAtlasIndex(entities, names), hosts = new Map(), nodes = new Map(), edges = [];
  const closed = new Set(collapsed);
  const of = (kind) => index.rows.filter((row) => row.relationship_type === kind);
  const matching = noFiltered(filters) ? new Set(netorbitAtlasRows(entities, "virtual", filters, names).rows.map((item) => item.row)) : null;
  const matched = new Set();
  const hit = (node, row) => { if (matching && matching.has(row)) matched.add(node); };
  const host = (key, c) => noMap(hosts, key, () => ({ key, label: c.host || c.name || key.split(":").pop(), cluster: c.cluster, rows: [], details: [], loose: [],
    guests: 0, running: 0, stale: false, collapsed: !matching && collapsed.has(key), status: "Status not reported" }));
  const add = (key, col, lane, label, role, row) => {
    const node = noMap(nodes, key, () => ({ key, col, lane, label, role, ports: new Map(), details: [], lines: [], stale: false, unresolved: false, records: [] }));
    if (row) {
      node.details.push(...noVirtualDetails(row));
      node.records.push(noAtlasEvidenceKey(row));
      if (row.freshness === "stale") node.stale = true;
      if (row.classification === "conflicting") node.conflict = true;
      hit(node, row);
    }
    return node;
  };
  const wire = (from, to, p, q, kind, row, classification = row.classification) => {
    p.used = q.used = true;
    edges.push({ from, to, p, q, kind, directional: false, classification, stale: row.freshness === "stale" || !!from.stale || !!to.stale, observations: [row], passed: [] });
  };
  for (const row of of("virtual_host")) {
    const lane = host(index.canon(row.local_device), row.context);
    lane.status = noSentence(row.context.status_value || "Status not reported");
    lane.rows.push(row);
    lane.details.push(...noVirtualDetails(row));
    lane.stale = row.freshness === "stale";
  }
  const ifaces = new Map(), id = (hostKey, name) => JSON.stringify([hostKey, name]);
  const interfaceId = (row, side) => id(...index.endpoint(row, side));
  for (const row of of("virtual_host_interface")) {
    host(index.canon(row.local_device), row.context);
    ifaces.set(interfaceId(row, "local"), row);
  }
  const members = (row) => [...new Set([...(row.context.bridge_ports || []), ...(row.context.bond_members || []), row.context.parent_interface]
    .filter(Boolean).map((name) => index.port(row.local_device, name)))].filter((name) => name !== index.endpoint(row, "local")[1]);
  const memberships = new Map(of("virtual_bridge_membership").map((r) => [JSON.stringify([interfaceId(r, "local"), interfaceId(r, "remote")]), r]));
  const used = new Set();
  for (const [key, row] of ifaces) for (const name of members(row)) used.add(id(index.canon(row.local_device), name)).add(key);
  for (const row of of("virtual_interface")) if (row.remote_interface) used.add(interfaceId(row, "remote"));
  const { cables, capture } = noHostCables(index, ifaces);
  for (const link of cables) used.add(link.key);
  const column = (row, seen = new Set()) => {
    const type = NO_VIRTUAL_ROLES[row.context.interface_type];
    if (type === "Physical NIC") return 1;
    if (type === "Bridge") return 3;
    // A VLAN interface on top of a bridge belongs after it, next to the guests.
    const key = interfaceId(row, "local");
    if (seen.has(key)) return 2;
    seen.add(key);
    const below = members(row).map((name) => ifaces.get(id(index.canon(row.local_device), name))).filter(Boolean).map((item) => column(item, seen));
    return below.some((col) => col >= 3) ? 4 : 2;
  };
  const ifaceNode = (key) => {
    const row = ifaces.get(key), [hostKey, name] = JSON.parse(key), lane = hosts.get(hostKey);
    if (!lane || lane.collapsed) return null;
    if (!row) {
      const ghost = add(key, 3, hostKey, name, "Not in the host inventory", null);
      ghost.unresolved = true;
      return ghost;
    }
    const c = row.context, col = column(row);
    const node = nodes.get(key) || add(key, col, hostKey, name, NO_VIRTUAL_ROLES[c.interface_type] || "Host interface", row);
    const state = c.up != null ? (c.up ? "Link up" : "Link down") : c.active == null ? "Link not reported" : c.active ? "Active" : "Inactive";
    node.lines = [[state, noSpeedText(c.speed_mbps), c.vlan_aware ? "VLAN-aware" : "", c.vlan_id == null ? "" : `VLAN ${c.vlan_id}`, (c.addresses || [])[0] || c.address].filter(Boolean).join(" · ")];
    if (capture.has(key)) node.lines.push("Configured capture path");
    node.down = c.up === false;
    node.group = col === 3;
    return node;
  };
  for (const [key, row] of ifaces) {
    const lane = hosts.get(index.canon(row.local_device));
    if (used.has(key) || matching && matching.has(row)) ifaceNode(key);
    else if (lane) lane.loose.push({ name: row.local_interface, row });
  }
  for (const [key, row] of ifaces) {
    const node = nodes.get(key);
    for (const name of node ? members(row) : []) {
      const source = id(index.canon(row.local_device), name);
      let member = nodes.get(source) || ifaceNode(source);
      if (!ifaces.has(source)) { member.col = 1; member.role = "Not in the host inventory"; }
      const explicit = memberships.get(JSON.stringify([source, key]));
      if (explicit) { hit(member, explicit); hit(node, explicit); }
      const c = explicit ? explicit.context : {};
      wire(member, node, noGraphPort(member, "To bridge", { side: "right", bus: true }), noGraphPort(node, NO_VIRTUAL_ROLES[row.context.interface_type] === "VLAN interface" ? "Parent" : "Members", { side: "left", bus: true }),
        "bridge_membership", explicit || row, !ifaces.has(source) || c.member_resolution === "unresolved" ? "unknown" : (explicit || row).classification);
    }
  }
  for (const row of of("guest_placement")) {
    const c = row.context, lane = host(index.canon(row.remote_device), c);
    lane.guests++;
    if (c.status === "running") lane.running++;
    if (lane.collapsed) continue;
    const guest = add(index.canon(row.local_device), 4, lane.key, index.label(row.local_device), c.kind === "lxc" ? "LXC" : "VM", row);
    guest.guest = true;
    guest.role = [guest.role, c.vmid].filter((v) => v != null).join(" ");
    guest.lines = [c.status ? noSentence(c.status) : "Status not reported"];
    guest.down = c.status && c.status !== "running";
  }
  for (const row of of("virtual_interface")) {
    const guest = nodes.get(index.canon(row.local_device));
    if (!guest) continue;
    const c = row.context;
    const label = [c.guest_name || row.local_interface,
      c.vlan_id == null ? c.trunk_vlans && c.trunk_vlans.length ? "Configured trunk" : "" : `Configured VLAN ${c.vlan_id}`, (c.addresses || [])[0], c.link_down ? "disconnected" : ""].filter(Boolean).join(" · ");
    const nicName = index.endpoint(row, "local")[1];
    const nic = noGraphPort(guest, nicName, { label, side: "left", nic: row.local_interface, stale: row.freshness === "stale", title: `${guest.label} · ${row.local_interface} · ${label} · Guest NIC · ${c.bridge || "no bridge"}` });
    hit(guest, row);
    guest.details.push(`${row.local_interface}: ${noVirtualDetails(row).slice(1).join(", ")}`);
    guest.records.push(noAtlasEvidenceKey(row));
    if (!row.remote_interface) { nic.label = `${label} · no bridge`; continue; }
    const key = interfaceId(row, "remote"), bridge = nodes.get(key) || ifaceNode(key);
    if (!bridge) continue;
    wire(bridge, guest, noGraphPort(bridge, "Guests", { side: "right", bus: true }), nic, "guest_network", row, ifaces.has(key) ? row.classification : "unknown");
  }
  if (!matching) {
    const guestCounts = new Map();
    for (const edge of edges) if (edge.kind === "guest_network") noMap(guestCounts, edge.from.key, () => new Set()).add(edge.to.key);
    // The table lists every guest, so the picture shows them only for a bridge someone opens.
    for (const key of guestCounts.keys()) if (!closed.has(`!${key}`)) closed.add(key);
  }
  // A closed bridge hides guests that use no other open bridge.
  if (!matching) for (const node of [...nodes.values()].filter((n) => n.guest)) {
    const own = edges.filter((edge) => edge.to === node);
    const hidden = new Set(own.filter((edge) => closed.has(edge.from.key)).map((edge) => edge.from));
    for (const bridge of hidden) bridge.hidden = (bridge.hidden || 0) + 1;
    if (own.length && own.every((edge) => hidden.has(edge.from))) nodes.delete(node.key);
  }
  for (const node of nodes.values()) if (node.hidden) node.lines.push(`${node.hidden} guest${node.hidden === 1 ? "" : "s"}`);
  for (const { key, peer, peerPort, row, via } of cables) {
    const nic = nodes.get(key);
    if (!nic) continue;
    if (row.relationship_type === "protocol_adjacency" && cables.some((link) => link.key === key && link.row.relationship_type === "monitor_cabling")) continue;
    const pair = String(peer).startsWith("tap:");
    const external = add(`uplink:${nic.lane}:${index.canon(peer)}`, 0, nic.lane, index.label(peer), pair ? "TAP chassis" : index.role(peer) || "Connected device", null);
    external.external = true;
    external.jump = pair ? { view: "monitoring", query: "" } : { view: "physical", query: index.label(peer) };
    nic.jump = { view: "physical", query: index.label(JSON.parse(key)[0]) };
    const learned = row.relationship_type === "mac_reachability";
    const connection = learned ? "Likely" : row.relationship_type === "protocol_adjacency" ? "Adjacency" : "Cable";
    nic.details.push(`${connection} to ${index.label(peer)} ${index.port(peer, peerPort) || "(port not reported)"}`);
    hit(nic, row);
    const p = noGraphPort(external, index.port(peer, peerPort), { side: "right" });
    const existing = edges.find((edge) => edge.from === external && edge.to === nic && edge.p === p);
    if (existing) existing.observations.push(row);
    else wire(external, nic, p, noGraphPort(nic, connection, { side: "left" }), learned ? "endpoint_reachability" : row.relationship_type, row);
  }
  for (const row of of("monitoring_metric")) {
    const c = row.context || {}, node = nodes.get(interfaceId(row, "local")) || (row.local_interface == null ? nodes.get(index.canon(row.local_device)) : null);
    if (!node || c.value == null) continue;
    if (node.details.length < 48) node.details.push(`${c.name || c.metric} · ${c.exact_value != null ? c.exact_value : noMeasure(c.value, c.units)}${row.freshness === "stale" ? " (stale)" : ""}`);
    if (c.utilization_pct != null && row.freshness === "current") node.utilization = Math.max(node.utilization || 0, c.utilization_pct);
  }
  for (const node of nodes.values()) if (node.utilization != null) node.lines.push(`${node.utilization}% utilization`);
  let live = edges.filter((edge) => nodes.get(edge.from.key) === edge.from && nodes.get(edge.to.key) === edge.to &&
    (matching || edge.kind !== "guest_network" || !closed.has(edge.from.key))), selected = [...nodes.values()];
  let lanes = [...hosts.values()];
  if (matching) {
    const base = { edges: live }, hostHits = new Set(lanes.filter((lane) => lane.rows.some((row) => matching.has(row))).map((lane) => lane.key));
    const keep = noGraphReach(base, [...matched].concat(selected.filter((node) => hostHits.has(node.lane))));
    selected = selected.filter((node) => keep.has(node));
    live = live.filter((edge) => keep.has(edge.from) && keep.has(edge.to));
    lanes = lanes.filter((lane) => hostHits.has(lane.key) || selected.some((node) => node.lane === lane.key));
    for (const lane of lanes) lane.loose = [];
  }
  return { view: "virtual", nodes: selected, edges: live, collapsed: closed,
    lanes: lanes.sort((a, b) => noNatural(a.cluster || "", b.cluster || "") || noNatural(a.label, b.label)), searching: !!matching,
    columns: ["Connected to", "Physical NICs", "Bonds and VLANs", "Bridges", "Guests and their NICs"] };
}

const NO_GRAPH_WIDTH = 240;
const NO_GRAPH_EDGE = {
  physical_cabling: ["cable", "Verified cable"],
  protocol_adjacency: ["adjacency", "LLDP or FortiLink neighbor"],
  controller_uplink: ["uplink", "Uplink reported by the controller"],
  tap_forwarding: ["inline", "Inline forwarding"],
  monitor_copy: ["copy", "Configured copy →"],
  monitor_cabling: ["capture", "Capture cable →"],
  capture_path: ["capture-path", "Configured virtual path →"],
  bridge_membership: ["bridge-edge", "Configured membership"],
  guest_network: ["guest-edge", "Guest NIC on bridge"],
  wireless_uplink: ["mesh", "Wireless mesh uplink"],
  endpoint_reachability: ["adjacency", "Learned endpoint reachability"],
  guest_host: ["guest-edge", "Runs on this Proxmox host"],
  security_detection: ["security-flow", "Observed communication →"],
};

/** Ports on the side that faces their peer. */
function noPortSides(graph, colOf) {
  const lean = new Map();
  for (const { from, to, p, q } of graph.edges) {
    if (from === to) continue;
    for (const [port, own, peer] of [[p, from, to], [q, to, from]]) lean.set(port, (lean.get(port) || 0) + Math.sign(colOf(peer) - colOf(own)));
  }
  return new Map(graph.nodes.map((node) => {
    const sides = { left: [], right: [] };
    const ports = [...node.ports.values()];
    if (node.chassis && !ports.some((port) => port.side) && ports.length === 2) {
      const flip = (lean.get(ports[0]) || 0) > (lean.get(ports[1]) || 0);
      sides.left.push(ports[flip ? 1 : 0]);
      sides.right.push(ports[flip ? 0 : 1]);
    } else for (const port of ports) sides[port.side || ((lean.get(port) || 0) < 0 ? "left" : "right")].push(port);
    return [node, sides];
  }));
}

const noHeader = (node) => 46 + 17 * node.lines.length;
const noBoxHeight = (node, sides) => noHeader(node) + 21 * Math.max(sides.left.length, sides.right.length) + 10;

/** Place boxes near their wanted position without overlap, top to bottom. */
function noStack(nodes, wanted, height, gap, top) {
  const order = nodes.map((node) => [node, wanted(node)]).sort((a, b) => a[1] - b[1] || noNatural(a[0].label, b[0].label));
  const out = new Map();
  let y = top;
  for (const [node, want] of order) {
    const at = Number.isFinite(want) ? Math.max(y, want - height(node) / 2) : y;
    out.set(node, at);
    y = at + height(node) + gap;
  }
  return out;
}

/** Columns left to right, one wiring channel between each pair. Wires never cross a box. */
function noRouteColumns(graph, colOf, sides, ys, options) {
  const cols = [...new Set(graph.nodes.map(colOf))].sort((a, b) => a - b), boxes = new Map(), width = options.width || NO_GRAPH_WIDTH;
  const heights = new Map(graph.nodes.map((node) => [node, noBoxHeight(node, sides.get(node))]));
  const columns = new Map(cols.map((col) => [col, graph.nodes.filter((node) => colOf(node) === col)]));
  const portY = (node, port) => {
    const side = sides.get(node), list = side.left.includes(port) ? side.left : side.right;
    return ys.get(node) + noHeader(node) + 8 + 21 * list.indexOf(port);
  };
  const sideOf = (node, port) => sides.get(node).left.includes(port) ? "left" : "right";
  const channels = cols.concat(null).map(() => new Map());  // channel i is left of column i
  const lane = (channel, key, from, to) => {
    const lanes = channels[channel], old = lanes.get(key);
    if (old) { old.low = Math.min(old.low, from, to); old.high = Math.max(old.high, from, to); } else lanes.set(key, { low: Math.min(from, to), high: Math.max(from, to), from, to });
    return [channel, key];
  };
  const free = (col, y, taken) => {
    const blocked = columns.get(col).map((node) => [ys.get(node) - 9, ys.get(node) + heights.get(node) + 9]);
    const spots = [y, ...blocked.flatMap(([a, b]) => [a - 4, a - 12, b + 4, b + 12])].filter((v) => v > 0 && !blocked.some(([a, b]) => v > a && v < b));
    const open = spots.filter((v) => !taken.some((t) => Math.abs(t - v) < 5));
    const best = (open.length ? open : spots).sort((a, b) => Math.abs(a - y) - Math.abs(b - y))[0];
    taken.push(best);
    return best;
  };
  const crossings = new Map(cols.map((col) => [col, []]));
  const plans = graph.edges.map((edge, i) => {
    if (edge.from === edge.to) return null;
    const a = { x: 0, y: portY(edge.from, edge.p), side: sideOf(edge.from, edge.p), col: cols.indexOf(colOf(edge.from)) };
    const b = { x: 0, y: portY(edge.to, edge.q), side: sideOf(edge.to, edge.q), col: cols.indexOf(colOf(edge.to)) };
    const ca = a.col + (a.side === "right" ? 1 : 0), cb = b.col + (b.side === "right" ? 1 : 0);
    const bus = edge.p.bus && edge.kind === "guest_network" ? edge.p : edge.q.bus && edge.kind === "bridge_membership" ? edge.q : null;
    const key = bus || i, steps = [];
    let y = a.y;
    const direction = Math.sign(cb - ca);
    for (let channel = ca; channel !== cb; channel += direction) {
      const col = cols[direction > 0 ? channel : channel - 1], next = free(col, channel + direction === cb ? b.y : y, crossings.get(col));
      steps.push({ lane: lane(channel, key, y, next), y: next });
      y = next;
    }
    steps.push({ lane: lane(cb, key, y, b.y), y: b.y });
    return { edge, a, b, steps };
  });
  // Lanes that go up and lanes that go down are ordered separately, which keeps neighbors from crossing.
  const laneX = channels.map((lanes) => {
    const all = [...lanes.entries()].filter(([, l]) => l.high - l.low > 0.5);
    const down = all.filter(([, l]) => l.to >= l.from).sort((a, b) => b[1].from - a[1].from), up = all.filter(([, l]) => l.to < l.from).sort((a, b) => a[1].from - b[1].from);
    const slots = new Map(), ends = [];
    for (const [key, l] of down.concat(up)) {
      // Two lanes share a position only where their spans stay apart.
      let slot = ends.findIndex((spans) => spans.every(([low, high]) => l.high + 6 < low || l.low - 6 > high));
      if (slot < 0) { slot = ends.length; ends.push([]); }
      ends[slot].push([l.low, l.high]);
      slots.set(key, slot);
    }
    return { slots, count: ends.length };
  });
  const edgeChannel = (i) => i === 0 || i === cols.length;
  const widths = laneX.map(({ count }, i) => edgeChannel(i) ? (count ? 34 + 9 * count : 24) : Math.max(54, 38 + 9 * count));
  const lefts = [];
  let x = options.left || 0;
  cols.forEach((col, i) => { x += widths[i]; lefts.push(x); x += width; });
  for (const node of graph.nodes) {
    const left = lefts[cols.indexOf(colOf(node))], terminals = new Map();
    for (const side of ["left", "right"]) for (const port of sides.get(node)[side]) terminals.set(port, { x: side === "left" ? left : left + width, y: portY(node, port), side });
    boxes.set(node, { x: left, y: ys.get(node), w: width, h: heights.get(node), terminals });
  }
  const channelX = (channel, key) => {
    const start = channel === 0 ? (options.left || 0) : lefts[channel - 1] + width, { slots, count } = laneX[channel];
    return start + (widths[channel] - 9 * Math.max(0, count - 1)) / 2 + 9 * (slots.has(key) ? slots.get(key) : 0);
  };
  const routes = plans.map((plan) => {
    if (!plan) return null;
    const start = boxes.get(plan.edge.from).terminals.get(plan.edge.p), stop = boxes.get(plan.edge.to).terminals.get(plan.edge.q);
    const points = [{ x: start.x, y: start.y }];
    for (const step of plan.steps) {
      const lx = channelX(step.lane[0], step.lane[1]), last = points[points.length - 1];
      if (Math.abs(last.y - step.y) > 0.5) points.push({ x: lx, y: last.y }, { x: lx, y: step.y });
    }
    points.push({ x: stop.x, y: stop.y });
    return points;
  });
  const bottom = Math.max(0, ...graph.nodes.map((node) => ys.get(node) + heights.get(node)));
  return { boxes, routes, width: x + widths[cols.length], bottom, lefts, cols };
}

/** The gateway in the middle: upstream links to the left, the local network to the right, hop by hop. */
function noLayeredLayout(graph) {
  const neighbors = new Map(graph.nodes.map((node) => [node, []]));
  for (const edge of graph.edges) if (edge.from !== edge.to) {
    neighbors.get(edge.from).push({ peer: edge.to, port: edge.p });
    neighbors.get(edge.to).push({ peer: edge.from, port: edge.q });
  }
  const order = { Firewall: 0, "Remote gateway": 0, Router: 1, Gateway: 0, Switch: 2, "Access point": 3, "TAP inline pair": 4 };
  const weight = (node) => node.key === "hub:gateway" ? -1 : order[node.role] == null ? 5 : order[node.role];
  const anchors = graph.nodes.slice().sort((a, b) => weight(a) - weight(b) || neighbors.get(b).length - neighbors.get(a).length || noNatural(a.label, b.label));
  const boxes = new Map(), routes = [], captions = [], seenAll = new Set();
  let top = 34, width = 0;
  const merge = (part, edges) => {
    for (const [node, box] of part.boxes) boxes.set(node, box);
    edges.forEach((edge, i) => { routes[graph.edges.indexOf(edge)] = part.routes[i]; });
    width = Math.max(width, part.width);
    top = part.bottom + 58;
  };
  for (const root of anchors) {
    if (seenAll.has(root) || !neighbors.get(root).length) continue;
    const parent = new Map([[root, null]]), children = new Map(), queue = [root];
    while (queue.length) {
      const node = queue.shift(), ports = [...node.ports.values()].sort((a, b) => noNatural(a.label, b.label));
      children.set(node, []);
      for (const { peer } of neighbors.get(node).slice().sort((a, b) => ports.indexOf(a.port) - ports.indexOf(b.port) || noNatural(a.peer.label, b.peer.label))) {
        if (parent.has(peer)) continue;
        parent.set(peer, node);
        children.get(node).push(peer);
        queue.push(peer);
      }
    }
    for (const node of parent.keys()) seenAll.add(node);
    const tree = (node) => [node].concat(children.get(node).flatMap(tree));
    const upstream = (child) => neighbors.get(root).some(({ peer, port }) => peer === child && /^(x?wan|ppp|internet|isp)/i.test(port.label)) || tree(child).some((node) => node.role === "ISP");
    const level = new Map([[root, 0]]);
    const assign = (node, depth, sign) => { level.set(node, depth * sign); for (const child of children.get(node)) assign(child, depth + 1, sign); };
    const sign = new Map(children.get(root).map((child) => [child, (root.key === "hub:gateway" || root.role === "Remote gateway") && upstream(child) ? -1 : 1]));
    for (const child of children.get(root)) assign(child, 1, sign.get(child));
    for (const [node, depth] of level) node.rank = Math.abs(depth);
    const part = { nodes: [...parent.keys()], edges: graph.edges.filter((edge) => parent.has(edge.from)) };
    const tiers = new Map(), columns = new Map();
    for (const node of part.nodes) noMap(tiers, level.get(node), () => []).push(node);
    const room = Math.max(3, Math.floor((graph.viewportHeight || 650) / 120));
    let column = 0;
    for (const [, list] of [...tiers].sort(([a], [b]) => a - b)) {
      list.sort((a, b) => weight(a) - weight(b) || noNatural(a.label, b.label) || noNatural(a.key, b.key));
      const count = Math.ceil(list.length / room), capacity = Math.ceil(list.length / count);
      list.forEach((node, i) => columns.set(node, column + Math.floor(i / capacity)));
      column += count;
    }
    const colOf = (node) => columns.get(node), sides = noPortSides(part, colOf);
    for (const node of part.nodes) for (const side of ["left", "right"]) {
      const place = (port) => { const peer = children.get(node).findIndex((child) => neighbors.get(node).some((n) => n.peer === child && n.port === port)); return peer < 0 ? 1e6 : peer; };
      sides.get(node)[side].sort((a, b) => place(a) - place(b) || noNatural(a.label, b.label));
    }
    const height = (node) => noBoxHeight(node, sides.get(node));
    const groups = new Map(), ys = new Map(), rootColumn = colOf(root);
    for (const node of part.nodes) noMap(groups, colOf(node), () => []).push(node);
    // Pack each tier independently. A leaf fan-out does not reserve space in preceding tiers.
    for (const col of [...groups.keys()].sort((a, b) => Math.abs(a - rootColumn) - Math.abs(b - rootColumn) || a - b)) {
      const list = groups.get(col), desired = noMeanPeer(part, ys, height);
      const near = (node) => Math.min(desired(node), top + 60);
      for (const [node, y] of noStack(list, col !== rootColumn ? near : () => top, height, 16, top)) ys.set(node, y);
    }
    const bottom = Math.max(...part.nodes.map((node) => ys.get(node) + height(node)));
    for (const list of groups.values()) {
      const first = Math.min(...list.map((node) => ys.get(node)));
      const last = Math.max(...list.map((node) => ys.get(node) + height(node)));
      const shift = (top + bottom - first - last) / 2;
      for (const node of list) ys.set(node, ys.get(node) + shift);
    }
    if (root.key !== "hub:gateway" && boxes.size) captions.push({ x: 24, y: top - 14, text: root.remoteSite ? `Remote site ${root.remoteSite}` : "No reported link to the gateway" });
    merge(noRouteColumns(part, colOf, sides, ys, { width: 200 }), part.edges);
  }
  const alone = graph.nodes.filter((node) => !boxes.has(node) && !neighbors.get(node).length).sort((a, b) => weight(a) - weight(b) || noNatural(a.label, b.label));
  if (alone.length) {
    const perRow = Math.max(3, Math.min(8, Math.floor((Math.max(width, graph.viewportWidth || 0) - 24) / (NO_GRAPH_WIDTH + 22)) || 3));
    captions.push({ x: 24, y: top - 12, text: "Devices with no reported cable, neighbor, uplink or map placement" });
    for (let i = 0; i < alone.length; i += perRow) {
      const line = alone.slice(i, i + perRow), part = { nodes: line, edges: graph.edges.filter((edge) => line.includes(edge.from)) };
      const col = new Map(line.map((node, j) => [node, j])), sides = noPortSides(part, (node) => col.get(node));
      for (const node of line) { node.rank = 0; }
      const placed = noRouteColumns(part, (node) => col.get(node), sides, new Map(line.map((node) => [node, top])), {});
      for (const [node, box] of placed.boxes) {
        const x = 24 + col.get(node) * (NO_GRAPH_WIDTH + 22), shift = x - box.x;
        box.x = x;
        for (const terminal of box.terminals.values()) terminal.x += shift;
      }
      merge(placed, part.edges);
      width = Math.max(width, 24 + line.length * (NO_GRAPH_WIDTH + 22));
      top -= 40;
    }
    top += 40;
  }
  return { boxes, routes, captions, frames: [], width, height: Math.max(60, top - 34) };
}

/** Desired height of a node: the mean of what it connects to in the next placed column. */
function noMeanPeer(graph, ys, height) {
  return (node) => {
    const own = graph.edges.filter((edge) => edge.from === node || edge.to === node).map((edge) => edge.from === node ? edge.to : edge.from).filter((peer) => ys.has(peer));
    return own.length ? own.reduce((sum, peer) => sum + ys.get(peer) + height(peer) / 2, 0) / own.length : Infinity;
  };
}

function noCaptureLayout(graph) {
  const boxes = new Map(), routes = [], captions = [], col = (node) => node.col, sides = noPortSides(graph, col);
  const height = (node) => noBoxHeight(node, sides.get(node)), top = 62, ys = new Map();
  const columns = new Map();
  for (const node of graph.nodes) noMap(columns, node.col, () => []).push(node);
  const pairs = (columns.get(1) || []).slice().sort((a, b) => noNatural(a.label, b.label));
  const first = (node) => {
    const own = graph.edges.filter((edge) => edge.to === node && edge.from.col === 1).map((edge) => pairs.indexOf(edge.from));
    return own.length ? own.reduce((a, b) => a + b, 0) / own.length : 1e3;
  };
  const put = (list, wanted) => { for (const [node, y] of noStack(list, wanted, height, 20, top)) ys.set(node, y); };
  const outputs = (columns.get(2) || []).slice().sort((a, b) => Number(!!a.unused) - Number(!!b.unused) || first(a) - first(b) || noNatural(a.label, b.label));
  let at = top;
  for (const node of outputs) { ys.set(node, at); at += height(node) + 20; }
  for (const c of [3, 4, 5, 6, 7, 8]) if (columns.has(c)) put(columns.get(c), noMeanPeer({ edges: graph.edges.filter((edge) => Math.min(edge.from.col, edge.to.col) === c - 1) }, ys, height));
  if (pairs.length) put(pairs, noMeanPeer({ edges: graph.edges.filter((edge) => edge.kind === "monitor_copy") }, ys, height));
  if (columns.has(0)) put(columns.get(0), noMeanPeer(graph, ys, height));
  const placed = noRouteColumns(graph, col, sides, ys, {});
  placed.cols.forEach((c, i) => captions.push({ x: placed.lefts[i], y: 38, text: graph.columns[Math.min(c, graph.columns.length - 1)], heading: true }));
  return { ...placed, captions, frames: [], height: placed.bottom + 28 };
}

function noVirtualLayout(graph) {
  const boxes = new Map(), routes = [], captions = [], frames = [], outer = 24;
  let top = 20, width = 0;
  for (const lane of graph.lanes) {
    const part = { nodes: graph.nodes.filter((node) => node.lane === lane.key) };
    part.edges = graph.edges.filter((edge) => part.nodes.includes(edge.from));
    const state = [lane.status, lane.stale ? "Stale" : "", `${lane.guests} guest${lane.guests === 1 ? "" : "s"}, ${lane.running} running`].filter(Boolean).join(" · ");
    const frame = { x: outer, y: top, lane, title: lane.label, text: [lane.cluster && lane.cluster !== lane.label ? `Cluster ${lane.cluster}` : "", state].filter(Boolean).join(" · ") };
    frames.push(frame);
    if (!part.nodes.length) {
      frame.h = lane.collapsed ? 58 : 78;
      if (!lane.collapsed) captions.push({ x: outer + 16, y: top + 64, text: lane.loose.length ? `Interfaces not used by a bridge or guest: ${lane.loose.map((l) => l.name).join(", ")}` : "No interface inventory reported" });
      top += frame.h + 20;
      continue;
    }
    const col = (node) => node.col, sides = noPortSides(part, col), height = (node) => noBoxHeight(node, sides.get(node)), start = top + 82, ys = new Map();
    const columns = new Map();
    for (const node of part.nodes) noMap(columns, node.col, () => []).push(node);
    const bridges = (columns.get(3) || []).slice().sort((a, b) => noNatural(a.label, b.label));
    const nicOrder = (node) => {
      const own = part.edges.filter((edge) => edge.to === node && edge.from.col === 3).map((edge) => bridges.indexOf(edge.from));
      return own.length ? Math.min(...own) : 1e3;
    };
    // Guests follow their first bridge, and their NICs follow the bridges, so the wires stay in order.
    for (const node of columns.get(4) || []) sides.get(node).left.sort((a, b) => {
      const at = (port) => { const edge = part.edges.find((e) => e.q === port); return edge ? bridges.indexOf(edge.from) : 1e3; };
      return at(a) - at(b) || noNatural(a.label, b.label);
    });
    const guests = (columns.get(4) || []).slice().sort((a, b) => nicOrder(a) - nicOrder(b) || Number(!!a.down) - Number(!!b.down) || noNatural(a.label, b.label));
    let y = start;
    for (const node of guests) { ys.set(node, y); y += height(node) + 14; }
    const put = (c, edges) => { if (columns.has(c)) for (const [node, at] of noStack(columns.get(c), noMeanPeer({ edges }, ys, height), height, 16, start)) ys.set(node, at); };
    put(3, part.edges.filter((edge) => edge.kind === "guest_network"));
    put(2, part.edges);
    put(1, part.edges.filter((edge) => edge.kind === "bridge_membership"));
    put(0, part.edges);
    // Fixed column numbers keep the same kind of object in one column across hosts.
    const placed = noRouteColumns(part, col, sides, ys, { left: outer + 12, width: 232 });
    for (const [node, box] of placed.boxes) boxes.set(node, box);
    part.edges.forEach((edge, i) => { routes[graph.edges.indexOf(edge)] = placed.routes[i]; });
    placed.cols.forEach((c, i) => captions.push({ x: placed.lefts[i], y: top + 70, text: graph.columns[Math.min(c, 4)], heading: true }));
    let bottom = placed.bottom + 20;
    if (lane.loose.length) {
      captions.push({ x: outer + 16, y: bottom + 8, text: `Interfaces not used by a bridge or guest: ${lane.loose.map((l) => l.name).join(", ")}` });
      bottom += 22;
    }
    frame.h = bottom - top;
    width = Math.max(width, placed.width + 12);
    top = bottom + 22;
  }
  width = Math.max(width, 620);
  for (const frame of frames) frame.w = width - 2 * outer + 12;
  return { boxes, routes, captions, frames, width: width + outer, height: Math.max(60, top) };
}

function netorbitEvidenceLayout(graph) {
  return graph.view === "virtual" ? noVirtualLayout(graph) : graph.view === "monitoring" ? noCaptureLayout(graph) : noLayeredLayout(graph);
}

function noGraphEdgeDescription(edge) {
  const { from, to, p, q, kind, directional, classification, stale, observations, passed } = edge;
  const evidence = observations.map((row) => {
    const c = row.context || {}, flow = c.observed_direction;
    return [NO_ATLAS_LABELS[row.relationship_type], noAtlasSource(row.source), flow && `Copied ${flow.from} → ${flow.to}`,
      row.observed_at && new Date(row.observed_at).toLocaleString(), c.remote_reference, c.remote_interface_reference,
      c.capture_link && `Capture link ${c.capture_link}`, c.capture_delivery && `Delivery ${c.capture_delivery}`, noWords(c.verification_status)].filter(Boolean).join(" · ");
  });
  return [`${from.label} · ${p.label}${directional && !edge.both ? " → " : " ↔ "}${to.label} · ${q.label}`,
    NO_GRAPH_EDGE[kind][1].replace(" →", ""), noSentence(classification), stale ? "Stale" : "", ...new Set(evidence),
    passed && passed.length ? `${passed.length} more observation${passed.length === 1 ? "" : "s"} pass through this cable` : ""].filter(Boolean).join(" · ");
}

function netorbitEvidenceSvg(graph, view) {
  if (!graph.nodes.length && !(graph.lanes && graph.lanes.length)) return '<div class="atlas-meta">No matching topology evidence.</div>';
  const { boxes, routes, captions, frames, width, height } = netorbitEvidenceLayout(graph);
  const points = routes.flat().filter(Boolean);
  const startX = Math.floor(Math.min(0, ...points.map((p) => p.x - 12)));
  const startY = Math.floor(Math.min(0, ...points.map((p) => p.y - 12)));
  const canvasWidth = Math.ceil(Math.max(width, ...points.map((p) => p.x + 12)) - startX);
  const canvasHeight = Math.ceil(Math.max(height, ...points.map((p) => p.y + 12)) - startY);
  const edges = graph.edges.map((edge, i) => {
    const { from, to, p, q, kind, directional, stale, classification } = edge;
    let points = routes[i];
    const inside = from === to;
    if (inside) {
      const a = boxes.get(from).terminals.get(p), b = boxes.get(to).terminals.get(q), y = Math.max(a.y, b.y) + 11;
      points = [{ x: a.x + (a.side === "left" ? 8 : -8), y }, { x: b.x + (b.side === "left" ? 8 : -8), y }];
    }
    const path = points.map(({ x, y }, j) => `${j ? "L" : "M"}${+x.toFixed(1)},${+y.toFixed(1)}`).join(" ");
    const [style] = NO_GRAPH_EDGE[kind];
    const cls = [classification === "conflicting" ? " conflict" : ["confirmed", "inferred"].includes(classification) ? "" : " uncertain",
      edge.down ? " link-down" : "", stale ? " stale" : "", edge.load ? ` load-${edge.load}` : ""].join("");
    const details = noEsc([noGraphEdgeDescription(edge), edge.loadText].filter(Boolean).join(" · "));
    return { inside, markup: `<g class="atlas-wire ${style}${cls}" role="button" tabindex="0"
      data-edge="${i}" data-kind="${kind}" data-classification="${noEsc(classification)}" aria-label="${details}">
      <title>${details}</title><path class="wire-hit" d="${path}"/><path class="wire-line" d="${path}"/>${directional ? `<path class="wire-head" d="${noArrow(points[points.length - 2], points[points.length - 1])}"/>` : ""}${edge.both ? `<path class="wire-head" d="${noArrow(points[1], points[0])}"/>` : ""}</g>` };
  });
  const nodes = graph.nodes.map((node, i) => {
    const { x, y, w, h, terminals } = boxes.get(node), chars = Math.floor(w / 6.7), toggles = node.group && !graph.searching;
    const info = [node.role || (node.unresolved ? "" : "Device"), node.stale ? "Stale" : "", node.conflict ? "Conflicting" : "", node.identity ? `identity ${node.identity}` : "", node.unresolved && graph.view !== "virtual" ? "not on the map" : ""].filter(Boolean).join(" · ");
    const text = (p) => [p.label, p.unresolved ? "unresolved" : "", p.load || ""].filter(Boolean).join(" · ");
    const longest = (side) => Math.max(0, ...[...terminals].filter(([, t]) => t.side === side).map(([p]) => text(p).length));
    const right = Math.min(longest("right"), Math.max(Math.floor(chars / 2), chars - 2 - longest("left")));
    const ports = [...terminals].map(([p, point]) => {
      const left = point.side === "left", label = text(p);
      return `<g class="atlas-port${p.unresolved ? " unresolved" : ""}${p.stale ? " stale" : ""}" data-port="${noEsc(p.key)}">
        <title>${noEsc(p.title || label)}</title><circle cx="${point.x}" cy="${point.y}" r="4"/>
        <text x="${point.x + (left ? 10 : -10)}" y="${point.y + 4}" text-anchor="${left ? "start" : "end"}">${noEsc(noTrunc(label, left ? chars - (right ? right + 2 : 0) : right))}</text></g>`;
    }).join("");
    const closed = graph.collapsed && graph.collapsed.has(node.key);
    const action = graph.view === "virtual" ? closed ? "Show guests of" : "Hide guests of" : closed ? "Expand" : "Collapse";
    const toggle = toggles ? noGroupToggle(x + w - 34, y + 8, closed, `${action} ${node.label}`, node.key) : "";
    const spoken = noEsc([node.label, info, ...node.lines].filter(Boolean).join(" · "));
    const cls = [node.chassis ? " chassis" : "", node.unresolved ? " unresolved" : "", node.stale ? " stale" : "", node.identity ? " doubtful" : "", node.unused ? " unused" : "", node.uncabled ? " uncabled" : "",
      node.down ? " down" : "", node.overlay ? ` overlay-${node.overlay}` : ""].join("");
    return {
      box: `<rect class="atlas-box${cls}" data-box="${i}" x="${x}" y="${y}" width="${w}" height="${h}" rx="10"/>`,
      content: `<g class="atlas-node" data-node="${noEsc(node.key)}"><g class="atlas-node-label" tabindex="0" role="button" data-device="${i}" aria-label="${spoken}">
        <title>${spoken}</title><rect class="atlas-hit" x="${x}" y="${y}" width="${w}" height="${noHeader(node)}"/>
        <text x="${x + 12}" y="${y + 21}">${noEsc(noTrunc(node.label, Math.floor((w - (toggles ? 56 : 22)) / 7.6)))}</text>
        <text class="atlas-node-info" x="${x + 12}" y="${y + 38}">${noEsc(noTrunc(info, chars))}</text>
        ${node.lines.map((line, j) => `<text class="atlas-node-info${node.overlay && j === node.lines.length - 1 ? " atlas-state" : ""}" x="${x + 12}" y="${y + 56 + 17 * j}">${noEsc(noTrunc(line, chars))}</text>`).join("")}</g>${toggle}${ports}</g>`,
    };
  });
  const lanes = frames.map((frame) => {
    const { lane } = frame, closed = lane.collapsed;
    return `<g class="atlas-lane" data-lane="${noEsc(lane.key)}"><rect class="atlas-frame${lane.stale ? " stale" : ""}" x="${frame.x}" y="${frame.y}" width="${frame.w}" height="${frame.h}" rx="14"/>
      <text class="atlas-lane-title" x="${frame.x + 16}" y="${frame.y + 25}">${noEsc(frame.title)}</text>
      <text class="atlas-node-info" x="${frame.x + 16}" y="${frame.y + 42}">${noEsc(frame.text)}</text>
      ${graph.searching ? "" : noGroupToggle(frame.x + frame.w - 40, frame.y + 10, closed, `${closed ? "Expand" : "Collapse"} ${frame.title}`, lane.key)}</g>`;
  }).join("");
  const kinds = { physical: ["physical_cabling", "protocol_adjacency", "controller_uplink", "wireless_uplink", "endpoint_reachability", "guest_host", "tap_forwarding"], performance: [], wireless: ["physical_cabling", "protocol_adjacency", "controller_uplink", "wireless_uplink", "endpoint_reachability"], virtual: ["physical_cabling", "protocol_adjacency", "endpoint_reachability", "monitor_cabling", "bridge_membership", "guest_network"],
    monitoring: ["physical_cabling", "monitor_copy", "monitor_cabling", "capture_path"],
    security: ["security_detection"] }[view] || [];
  const present = new Set(graph.edges.map((edge) => edge.kind));
  const legend = kinds.filter((kind) => present.has(kind)).map((kind) => `<span><i class="${NO_GRAPH_EDGE[kind][0]}"></i>${NO_GRAPH_EDGE[kind][1]}</span>`)
    .concat(view === "virtual" ? ['<span><i class="frame"></i>Frame: runs on this host</span>'] : [])
    .concat(view === "performance" ? [["low", "Under 50%"], ["mid", "50 to 80%"], ["high", "Over 80%"], ["none", "Load not reported"]].map(([id, text]) => `<span><i class="load-${id}"></i>${text}</span>`) : [])
    .concat(graph.edges.some((e) => e.classification === "conflicting") ? ['<span><i class="conflict"></i>Conflicting</span>'] : [])
    .concat(graph.edges.some((e) => !["confirmed", "inferred", "conflicting"].includes(e.classification)) ? ['<span><i class="uncertain"></i>Not resolved</span>'] : [])
    .concat(graph.edges.some((e) => e.stale) ? ['<span><i class="stale"></i>Stale</span>'] : [])
    .concat(graph.edges.some((e) => e.down) ? ['<span><i class="link-down"></i>Capture link down</span>'] : []).join("");
  const center = boxes.get(graph.nodes.find((node) => node.key === "hub:gateway") || graph.nodes[0]) || { x: 0, y: 0, w: 0, h: 0 };
  const home = view === "physical" || view === "performance" ? [center.x + center.w / 2, center.y + center.h / 2] : [0, 0];
  return `<div class="atlas-key">${legend}<span class="atlas-zoom-tools"><button type="button" data-atlas-zoom="out" aria-label="Zoom out">−</button><button type="button" class="atlas-fit" aria-pressed="false">Fit diagram</button><button type="button" class="atlas-fit-selection" disabled>Fit selection</button><button type="button" data-atlas-zoom="in" aria-label="Zoom in">+</button></span></div>
    ${graph.truncated ? '<div class="atlas-meta">Graph display limit reached. Search to narrow the graph.</div>' : ""}
    <div class="atlas-graph-scroll" tabindex="0" aria-label="Scrollable topology diagram"><svg data-view="${view}"
      width="${canvasWidth}" height="${canvasHeight}" style="--atlas-width:${canvasWidth}px;--atlas-height:${canvasHeight}px" data-center-x="${home[0] - startX}" data-center-y="${home[1] - startY}" viewBox="${startX} ${startY} ${canvasWidth} ${canvasHeight}" role="group" aria-label="${NO_ATLAS_VIEWS[view]} topology">
      ${lanes}${captions.map((c) => `<text class="atlas-caption${c.heading ? " heading" : ""}" x="${c.x}" y="${c.y}">${noEsc(c.text)}</text>`).join("")}
      ${edges.filter((e) => !e.inside).map((e) => e.markup).join("")}
      ${nodes.map((n) => n.box).join("")}${edges.filter((e) => e.inside).map((e) => e.markup).join("")}
      ${nodes.map((n) => n.content).join("")}</svg></div>`;
}

/** An arrowhead that ends at the port. Drawn as a shape, because WebKit cannot color a marker like its line. */
function noArrow(from, to) {
  const way = Math.sign(to.x - from.x) || 1, x = to.x - way * 4;
  return `M${+x.toFixed(1)},${+to.y.toFixed(1)} l${-9 * way},-5 v10 Z`;
}

function noGroupToggle(x, y, closed, label, key) {
  return `<g class="atlas-group-toggle" role="button" tabindex="0" data-group="${noEsc(key)}" aria-expanded="${!closed}" aria-label="${noEsc(label)}">
    <rect x="${x}" y="${y}" width="26" height="22" rx="5"/><text x="${x + 13}" y="${y + 16}" text-anchor="middle">${closed ? "+" : "−"}</text></g>`;
}

const NO_LOGICAL_PORT = /^(lo|loopback|vlan|br|bridge|docker|veth|virbr|vmbr|tap|tun|fwbr|fwpr|fwln|ssl|l2t|gre|ipsec|null|bond|aggregate|lag|po|port-channel|ae|cpu|mgmt-vlan|naf|modem|wg|dummy|ifb|wlan|wifi|radio|vap)([-_.:\d]|$)/i;
const NO_PHYSICAL_NAME = /^(?:\d+\/\d+(?:\/\d+)?|(?:port\s*|eth|enp|eno|ens|gigabitethernet|gi|xe-|ge-|te|wan|lan|internal|sfp)\d[\da-z/]*|mgmt)$/i;

/** A socket on the device, as opposed to a VLAN, bridge, tunnel or aggregate. */
function noPhysicalPort(iface) {
  const type = String(iface.interface_type || "").toLowerCase(), name = String(iface.name || "");
  if (/aggregate|bond|bridge|switch|tunnel|vlan|wireless|wifi|loopback|virtual|software|vap/.test(type)
    || iface.vlan_id != null || NO_LOGICAL_PORT.test(name) || /[.:]\d+$/.test(name)) return false;
  if (iface.physical != null) return iface.physical;
  if (iface.if_type != null) return [6, 62, 69, 117].includes(Number(iface.if_type));
  if (["physical", "eth", "ethernet"].includes(type) || iface.controller_port != null) return true;
  return NO_PHYSICAL_NAME.test(name);
}

const noAge = (iso) => (iso ? noRel(iso) : "time not reported");

function noSetReading(port, field, value, units, evidence, utilization = null) {
  if (!Number.isFinite(value) || value < 0) return;
  const prior = port.readings[field], freshness = evidence.freshness || "unknown";
  const rank = { current: 2, unknown: 1, stale: 0 };
  const observed = evidence.observed_at, source = noAtlasSource(evidence.source);
  if (prior) {
    const freshnessOrder = rank[freshness] - rank[prior.freshness];
    const sourceOrder = field === "speed" ? 0 : Number(source === "Zabbix") - Number(prior.source === "Zabbix");
    if ((freshnessOrder || sourceOrder || String(observed || "").localeCompare(String(prior.observed || ""))) <= 0) return;
  }
  port.readings[field] = { value, units, observed, freshness, source,
    utilization: freshness === "current" && Number.isFinite(utilization) ? utilization : null };
}

const NO_RATE_UNITS = new Set(["bps", "b/s", "pps", "packets/s", "octets/s", "bytes/s", "/s", "eps"]);
const noDirectionalMetric = (c) => /^net\.if\.(?:get\.)?(in|out)(?:\.(errors|discards|dropped|octets|bytes|packets))?(?:\.total)?$/.exec(c.metric);

function noZabbixPortReading(port, row) {
  const c = row.context, directional = noDirectionalMetric(c);
  if (c.supported === false) return;
  if (c.measurement_kind === "administrative_state" || c.metric === "net.if.adminstatus") {
    noSetReading(port, "admin", c.value, "", row);
  } else if (c.measurement_kind === "operational_state" || c.metric === "net.if.status") {
    noSetReading(port, "operational", c.value, "", row);
  } else if ((c.measurement_kind === "link_speed" || c.metric === "net.if.speed") && c.units === "bps" && c.value > 0) {
    noSetReading(port, "speed", c.value / 1e6, "Mbps", row);
  } else if (directional) {
    const side = c.direction || (directional[1] === "in" ? "rx" : "tx");
    const parameter = /,(errors|discards|dropped)\]$/.exec(c.key);
    const kind = directional[2] || parameter && parameter[1];
    const field = kind === "errors" ? `${side}_errors` : ["discards", "dropped"].includes(kind) ? `${side}_discards` : side;
    if (c.measurement_kind === "rate" || !c.measurement_kind && NO_RATE_UNITS.has(c.units)) {
      if (field !== side || c.units === "bps" || c.units === "b/s") noSetReading(port, field, c.value, c.units, row, c.utilization_pct);
    } else {
      port.totals.push(row);
    }
  }
}

function noReadingText(reading) {
  const { value, units, freshness, utilization } = reading;
  const text = units === "Mbps" ? noSpeedText(value) : noMeasure(value, units);
  return `${text}${utilization == null ? "" : ` (${utilization}%)`}${freshness === "current" ? "" : ` · ${noSentence(freshness)}`}`;
}

const NO_PORT_READINGS = { speed: "Link speed", rx: "Receive", tx: "Transmit", rx_errors: "Receive errors", tx_errors: "Transmit errors",
  rx_discards: "Receive discards", tx_discards: "Transmit discards" };

function noPortPerformance(port) {
  if (!port) return "";
  return Object.entries(NO_PORT_READINGS).map(([field, label]) => {
    const reading = port.readings[field];
    return reading ? [`${label} ${noReadingText(reading)}`, reading.source, noAge(reading.observed)].filter(Boolean).join(" · ") : "";
  }).filter(Boolean).map((text) => `<div class="atlas-meta">${noEsc(text)}</div>`).join("");
}

/** Device and port health from every monitoring source, on the same identities as the topology. */
function noPerformance(index) {
  if (index.performance) return index.performance;
  const devices = new Map();
  const of = (key) => noMap(devices, index.canon(key), () => ({ key: index.canon(key), hosts: [], problems: [], metrics: [], ports: new Map(), controller: null }));
  const portOf = (key, name) => noMap(of(key).ports, name, () => ({ name, metrics: [], totals: [], readings: {} }));
  let monitored = false;
  const keys = new Set([...index.states.keys(), ...index.rows.filter((row) => ["interface_inventory", "interface_configuration", "unifi_port"].includes(row.relationship_type)).map((row) => row.local_device)].map(index.canon));
  for (const key of keys) {
    for (const iface of index.inventory(key)) {
      const label = index.port(key, iface.name || (iface.if_index != null ? `if-index:${iface.if_index}` : `Port ${iface.port}`)), traffic = iface.traffic || {};
      const port = portOf(key, label);
      Object.assign(port, { iface, physical: noPhysicalPort(iface), up: typeof iface.up === "boolean" ? iface.up : iface.oper_status === 1 ? true : iface.oper_status === 2 ? false : null,
        observed: iface.observed_at, stale: iface.freshness === "stale", source: noAtlasSource(iface.source) });
      const speed = iface.speed_mbps || iface.speed;
      if (speed > 0) noSetReading(port, "speed", speed, "Mbps", iface);
      const sample = { ...iface, ...traffic, freshness: iface.freshness === "stale" ? "stale" : traffic.freshness || iface.freshness };
      for (const side of ["rx", "tx"]) noSetReading(port, side, traffic[`${side}_bps`], "bps", sample, traffic[`${side}_utilization_pct`]);
    }
  }
  for (const row of index.rows) {
    const c = row.context || {}, key = row.local_device;
    if (row.relationship_type === "monitoring_host") { monitored = true; if (!String(key).startsWith("zabbix:")) of(key).hosts.push(row); }
    else if (row.relationship_type === "performance_inventory") of(key).switchInventory = row;
    else if (row.relationship_type === "monitoring_problem" && !["security", "security_control", "administrative_change"].includes(c.category)) of(key).problems.push(row);
    else if (row.relationship_type === "unifi_device") { const d = of(key); if (!d.controller || row.freshness === "current") d.controller = row; }
    else if (row.relationship_type === "unifi_port" || row.relationship_type === "interface_counters") {
      const port = portOf(key, index.endpoint(row, "local")[1]);
      for (const field of ["poe_enabled", "poe_watts", "poe_class", "media"]) if (c[field] != null) port[field] = c[field];
      if (row.relationship_type === "interface_counters" && c.counters) {
        port.switchCounters = row;
        for (const side of ["rx", "tx"]) {
          const rate = c.counter_rates || {};
          if (row.freshness !== "current") continue;
          noSetReading(port, side, rate[`${side}_bytes`], "bps", row);
          noSetReading(port, `${side}_errors`, rate[`${side}_errors`], "/s", row);
          const discards = rate[`${side}_discards`];
          noSetReading(port, `${side}_discards`, discards == null ? rate[`${side}_dropped`] : discards, "/s", row);
        }
      } else {
        for (const side of ["rx", "tx"]) {
          noSetReading(port, `${side}_errors`, c[`${side}_errors`], null, row);
          noSetReading(port, `${side}_discards`, c[`${side}_dropped`], null, row);
        }
      }
      if (port.physical == null) port.physical = noPhysicalPort({ ...c, name: port.name, controller_port: row.relationship_type === "unifi_port" ? c.port : null });
      if (port.up == null && c.up != null) port.up = c.up;
      if (!port.observed) { port.observed = row.observed_at; port.source = noAtlasSource(row.source); }
    } else if (row.relationship_type === "monitoring_metric") {
      const d = of(key);
      if (row.local_interface == null || ["unresolved", "ambiguous"].includes(c.interface_resolution)) { d.metrics.push(row); continue; }
      const port = portOf(key, index.endpoint(row, "local")[1]);
      port.metrics.push(row);
      if (port.physical == null) port.physical = noPhysicalPort({ name: port.name });
      noZabbixPortReading(port, row);
    }
  }
  for (const d of devices.values()) {
    for (const port of d.ports.values()) {
      const operational = port.readings.operational;
      if (operational && operational.freshness === "current") {
        port.up = operational.value === 1 ? true : [2, 7].includes(operational.value) ? false : null;
      }
      if (index.aggregate(d.key, port.name)) port.physical = false;
      if (port.up === false && port.iface && String(port.iface.interface_id).startsWith("fortiswitch:")) delete port.readings.speed;
      const loads = [port.readings.rx, port.readings.tx].filter(Boolean).map((reading) => reading.utilization).filter(Number.isFinite);
      if (loads.length) port.load = Math.max(...loads);
    }
    const active = d.problems.filter((row) => !row.context.suppressed), all = d.metrics.concat(...[...d.ports.values()].map((p) => p.metrics));
    const unifi = d.controller && d.controller.context;
    d.active = active;
    d.stale = all.length > 0 && all.every((row) => row.freshness !== "current");
    d.unsupported = all.filter((row) => row.context.supported === false).length;
    d.partial = d.unsupported > 0 || all.some((row) => row.freshness !== "current") ||
      !!d.switchInventory && d.switchInventory.context.measurement_state === "unavailable";
    const worst = Math.max(0, ...[...d.ports.values()].filter((p) => p.physical !== false).map((p) => p.load || 0));
    d.load = worst;
    d.state = active.length ? "problem" : d.hosts.some((row) => row.context.monitoring_enabled === false) ? "disabled" : d.stale ? "stale"
      : d.partial ? "partial" : d.hosts.length ? all.length ? "healthy" : "empty" : d.switchInventory ? "fortiswitch" : unifi ? "controller" : "unmonitored";
    const find = (pattern) => d.metrics.filter((r) => r.freshness === "current" && pattern.test(r.context.key) && r.context.units === "%" && r.context.value != null)
      .sort((a, b) => String(b.observed_at).localeCompare(String(a.observed_at)) || noNatural(a.context.key, b.context.key))[0];
    d.cpuReading = find(/^system\.cpu\.util(?:\[(?:(?:all)?,(?:util|system,user)?(?:,avg1)?|snmp)?\])?$|^fgate\.cpu\.util/);
    d.memoryReading = find(/^(?:vm\.memory\.(?:util|utilization)\b|vm\.memory\.size\[pused\]|fgate\.memory\.util)/);
    const controller = d.controller && d.controller.freshness === "current" ? unifi : {};
    d.cpu = d.cpuReading ? d.cpuReading.context.value : controller.cpu_pct;
    d.memory = d.memoryReading ? d.memoryReading.context.value : controller.memory_pct;
    d.text = { problem: `${active.length} open problem${active.length === 1 ? "" : "s"}`, disabled: "Monitoring disabled in Zabbix", stale: "Monitoring data is stale",
      partial: "Partial monitoring coverage", fortiswitch: "Reported by FortiSwitch", healthy: "No open problems", empty: "Monitored, no readable items",
      controller: monitored ? "UniFi only, not in Zabbix" : "Reported by UniFi", unmonitored: "Not monitored" }[d.state];
  }
  return index.performance = { devices, monitored };
}

const noLoadBand = (load) => (load == null ? "none" : load >= 80 ? "high" : load >= 50 ? "mid" : "low");

function noLinkPerformance(edges, devices, showMissing = false) {
  for (const edge of edges) {
    if (edge.from === edge.to || edge.classification === "conflicting" || !["physical_cabling", "protocol_adjacency", "controller_uplink"].includes(edge.kind)) continue;
    const endpoints = [[edge.from, edge.p], [edge.to, edge.q]];
    edge.performance = endpoints.flatMap(([node, terminal]) => {
      const device = devices.get(node.key), port = !terminal.unresolved && device && device.ports.get(terminal.key);
      if (!port || !port.physical || !Object.keys(port.readings).length) return [];
      terminal.title = [terminal.label, ...Object.entries(NO_PORT_READINGS).filter(([field]) => port.readings[field])
        .map(([field, label]) => `${label} ${noReadingText(port.readings[field])}`)].join(" · ");
      if (port.load != null) terminal.load = `${port.load}%`;
      return [{ node, port }];
    });
    const loads = edge.performance.map(({ port }) => port.load).filter(Number.isFinite);
    const load = !edge.stale && loads.length ? Math.max(...loads) : null;
    if (load != null || showMissing) {
      edge.load = noLoadBand(load);
      edge.loadText = load == null ? "Load not reported" : `Peak port utilization ${load}%`;
    }
  }
}

/** The Physical graph with current health on devices and load on links. */
function noPerformanceGraph(entities, filters, names, expanded = new Set(), path = null) {
  const index = netorbitAtlasIndex(entities, names), { devices, monitored } = noPerformance(index);
  const category = filters.category || "", plain = { ...filters, category: "" };
  const scope = filters.scope || "infrastructure";
  let graph = scope === "path" ? noPerformancePath(index, path)
    : netorbitEvidenceGraph(entities, "performance", plain, names, expanded);
  if (scope === "device" && !plain.query) graph = { ...graph, nodes: [], edges: [] };
  if (scope === "segment" && !plain.vlan && !plain.subnet) graph = { ...graph, nodes: [], edges: [] };
  const nodes = new Map(graph.nodes.map((node) => [node.key, node]));
  // Monitored guests and servers without a reported link still have health to show.
  const extra = [...devices.values()].filter((d) => !nodes.has(d.key) && (d.hosts.length || d.active.length) && !String(d.key).startsWith("zabbix")).sort((a, b) => b.active.length - a.active.length);
  const terms = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean);
  for (const d of extra) {
    if (scope === "path" || scope === "segment" || scope === "device" && !terms.length
      || scope === "infrastructure" && !terms.length && !["Router", "Remote gateway", "Switch", "Firewall", "Access point", "Proxmox host", "ISP"].includes(index.role(d.key))) continue;
    const node = noGraphNode(index, d.key, {}), text = [node.label, node.address, d.key, ...d.metrics.map((r) => r.context.name), ...d.problems.map((r) => r.context.name)].join(" ").toLowerCase();
    if (!terms.every((term) => text.includes(term)) || filters.vlan || filters.subnet) continue;
    node.lines = [node.address || "No address reported"];
    nodes.set(node.key, node);
  }
  for (const node of nodes.values()) {
    if (node.chassis) { node.overlay = "neutral"; continue; }
    const d = devices.get(node.key);
    node.health = d;
    node.overlay = !d ? "unmonitored" : d.state === "problem" ? "problem" : ["stale", "disabled", "empty", "partial"].includes(d.state) ? "stale"
      : d.state === "healthy" ? "healthy" : ["controller", "fortiswitch"].includes(d.state) ? "neutral" : "unmonitored";
    node.lines = [[d && d.cpu != null ? `CPU ${noMeasure(d.cpu, "%")}` : "", d && d.memory != null ? `Memory ${noMeasure(d.memory, "%")}` : "", node.address].filter(Boolean).join(" · ") || "No device metrics",
      d ? d.text : "Not monitored"];
  }
  noLinkPerformance(graph.edges, devices, true);
  const result = { ...graph, view: "performance", nodes: [...nodes.values()], monitored, devices, category };
  return scope === "path" ? result : noGroupLeaves(result);
}

function noPerformancePath(index, path) {
  const nodes = new Map(), edges = [];
  const device = (key) => noMap(nodes, key, () => noGraphNode(index, key, { col: nodes.size, chassis: String(key).startsWith("tap:") }));
  for (const hop of path && path.hops || []) {
    const from = device(hop.source_device), to = device(hop.destination_device);
    const kind = hop.relationship in NO_GRAPH_EDGE ? hop.relationship : hop.layer === "virtual" ? "guest_network" : "endpoint_reachability";
    edges.push({ from, to, p: noGraphPort(from, hop.source_interface, { used: true }), q: noGraphPort(to, hop.destination_interface, { used: true }),
      kind, directional: true, classification: hop.classification, stale: hop.freshness !== "current", observations: [],
      passed: [], candidate: true });
  }
  return { view: "performance", nodes: [...nodes.values()], edges, columns: [] };
}

const noTable = (heads, rows, label) => `<div class="atlas-table"><table aria-label="${noEsc(label)}"><thead><tr>${heads.map((h) => `<th scope="col">${noEsc(h)}</th>`).join("")}</tr></thead>
  <tbody>${rows.map((row) => `<tr>${row.map((cell) => `<td>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const noState = (kind, text) => `<span class="atlas-pill ${kind}">${noEsc(text)}</span>`;
const noMissing = (text = "Not reported") => `<span class="atlas-none">${noEsc(text)}</span>`;
const noPanel = (title, body, note) => `<section class="atlas-panel"><h3>${noEsc(title)}</h3>${note ? `<p class="atlas-meta">${noEsc(note)}</p>` : ""}${body}</section>`;

/** What a monitor problem is about, from its own wording. Anything else is a configuration or housekeeping warning. */
const NO_PROBLEM_TOPICS = [
  ["services", /licen[cs]e status|startup type|windows updates|bitlocker|defender|ntpsec|telemetry is missing|dhcp is disabled|dns replies/i],
  ["down", /unavailable by icmp|agent is not available|active checks are not available|nodata for|no snmp data|not responding|host is unreachable/i],
  ["link", /link down|\b(?:port|interface)\b.*(?:error|discard|speed|utili|bandwidth|usage)|error rate/i],
  ["slow", /latency|response time|ping loss|packet loss|\bslow|round.?trip/i],
  ["memory", /memory|\bswap\b/i],
  ["disk", /\bspace\b|\binodes?\b|disk (?:is|usage|utili)|\bfs \[/i],
  ["cpu", /\bcpu\b|processor load|load average/i],
  ["service", /stopped|is down|degraded|failed|unhealthy|last seen more than|has been restarted|ratio of non-2xx|uptime below/i],
];
const NO_TOPIC_STATE = { down: "Not responding", link: "Link trouble", slow: "Slow", disk: "Filling up", memory: "Memory high", cpu: "CPU high", service: "Failing", guest: "Overloaded" };
const NO_USAGE_LIMITS = { cpu: 85, memory: 90, disk: 80 };

/** Whether use is rising, against the same hour a week ago or, failing that, yesterday. */
function noUsageTrend(c) {
  const [then, days] = c.average_7d_ago != null ? [c.average_7d_ago, 7] : [c.average_1d_ago, 1];
  if (then == null || c.average_1h == null) return null;
  const change = c.average_1h - then, matters = c.usage === "disk" ? 1 : 10;
  return { change, days, way: change >= matters ? "worse" : change <= -matters ? "better" : "steady" };
}
const noTrendText = (trend) => !trend ? noMissing("Not enough history")
  : `${trend.way === "steady" ? noEsc("Steady") : noState(trend.way === "worse" ? "warn" : "good", trend.way === "worse" ? "Getting worse" : "Improving")} ${
    noEsc(`${trend.change >= 0 ? "+" : "−"}${Math.abs(trend.change).toFixed(1)} points in ${trend.days === 1 ? "a day" : "7 days"}`)}`;
const noUsageName = (c) => c.usage !== "disk" ? { cpu: "CPU", memory: "Memory" }[c.usage] : `Disk ${(/\[["']?([^"',\]]+)/.exec(/\bFS \[(.+?)\]:/.test(c.name || "") ? `[${/\bFS \[(.+?)\]:/.exec(c.name)[1]}` : c.key || "") || [])[1] || ""}`.trim();

/** One line per device and trouble, worst first, with whether it is getting worse. */
function noPerformanceFindings(index, filters, topologyOpen, wirelessLimits = {}) {
  const { devices } = noPerformance(index), groups = new Map(), readings = [], filling = [];
  const terms = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean), application = filters.category === "application";
  const link = (key, port) => `<button type="button" data-performance-device="${noEsc(key)}" data-performance-port="${noEsc(port)}">${noEsc(index.label(key))}</button>`;
  const wide = terms.length || (filters.scope || "infrastructure") !== "infrastructure";
  const infrastructure = (key) => ["Router", "Switch", "Firewall", "Gateway", "Access point", "Proxmox host", "ISP"].includes(index.role(key));
  const asleep = (key) => { const state = index.states.get(key); return !!state && state.attributes.sleepy === true; };
  const matches = (key, text) => terms.every((term) => [key, index.label(key), index.address(key), text].join(" ").toLowerCase().includes(term));
  const group = (key, topic) => noMap(groups, JSON.stringify([key, topic]), () => ({ key, topic, members: [], rank: 0, since: null, port: null, trend: null, value: "" }));
  const add = (key, topic, member) => {
    const item = group(key, topic);
    item.members.push(member);
    if (member.port && !item.port) item.port = member.port;
    if (member.rank > item.rank) item.rank = member.rank;
    if (member.since && (!item.since || member.since < item.since)) item.since = member.since;
  };
  const source = (row) => [noAtlasSource(row.source), noAge(row.observed || row.observed_at), row.freshness === "current" ? "" : noSentence(row.freshness)].filter(Boolean).join(" · ");
  for (const d of devices.values()) {
    for (const row of d.active) {
      const c = row.context, topic = (NO_PROBLEM_TOPICS.find(([, pattern]) => pattern.test(c.name || "")) || [c.category === "performance" ? "guest" : "services"])[0];
      if (filters.category && c.category && c.category !== filters.category) continue;
      add(d.key, topic, { text: String(c.name || "Unnamed problem").replace(/^[\w ]+: (?=Unavailable by)/, ""), rank: c.severity == null ? 1 : c.severity, since: c.started_at || row.observed_at, detail: `${NO_ZABBIX_SEVERITY[c.severity] || "Unclassified"} · ${noAtlasSource(row.source)}`, problem: true });
    }
    if (application) continue;
    for (const row of d.metrics) {
      const c = row.context;
      if (!c.usage || !Number.isFinite(c.value)) continue;
      const trend = noUsageTrend(c), value = c.average_1h == null || c.usage === "disk" ? c.value : c.average_1h, name = noUsageName(c);
      if (row.freshness === "current" && value >= NO_USAGE_LIMITS[c.usage] && (wide || infrastructure(d.key) || c.usage === "disk"))
        add(d.key, c.usage, { text: `${name} ${noMeasure(value, "%")} used`, rank: value >= 95 ? 4 : value >= 90 ? 3 : 2, detail: source(row), usage: value, trend });
      else readings.push([d.key, null, name, noMeasure(value, "%"), trend, row]);
      if (c.usage === "disk" && row.freshness === "current" && trend && trend.days === 7 && trend.change >= 0.5 && value < 100) filling.push({ key: d.key, name, value, trend, days: (100 - value) / (trend.change / 7) });
    }
    const controller = d.controller && d.controller.freshness === "current" ? d.controller : null;
    if (controller) for (const [topic, name, value, taken] of [["cpu", "CPU", controller.context.cpu_pct, d.cpuReading], ["memory", "Memory", controller.context.memory_pct, d.memoryReading]]) {
      if (!Number.isFinite(value) || taken) continue;
      if (value >= NO_USAGE_LIMITS[topic]) add(d.key, topic, { text: `${name} ${noMeasure(value, "%")} used`, rank: value >= 95 ? 4 : 3, detail: source(controller), usage: value });
      else readings.push([d.key, null, name, noMeasure(value, "%"), null, controller]);
    }
    for (const p of d.ports.values()) for (const [field, reading] of Object.entries(p.readings)) {
      const counter = /_(errors|discards)$/.test(field), rate = counter && NO_RATE_UNITS.has(reading.units);
      if (field === "speed" || !counter && reading.utilization == null || counter && !reading.value) continue;
      const current = reading.freshness === "current", name = counter ? NO_PORT_READINGS[field] : `${NO_PORT_READINGS[field]} utilization`;
      if (current && (reading.utilization >= 80 || rate && reading.value >= 1) && (wide || infrastructure(d.key)))
        add(d.key, "link", { text: `${p.name}: ${name} ${noReadingText(reading)}`, port: p.name, rank: reading.utilization >= 95 ? 4 : reading.utilization >= 80 ? 3 : 2, detail: source(reading) });
      else if (wide || infrastructure(d.key)) readings.push([d.key, p.name, name, noReadingText(reading), null, reading]);
    }
  }
  if (!application) for (const row of index.rows) {
    const c = row.context;
    if (row.relationship_type === "guest_placement" && row.freshness === "current" && c.status === "running") {
      const high = [["CPU", c.cpu_pct, 90], ["Memory", c.kind === "lxc" ? c.memory_pct : null, 90], ["Disk", c.disk_pct, 85]].filter(([, value, most]) => value >= most);
      for (const [name, value] of high) add(index.canon(row.local_device), "guest", { text: `${name} ${noMeasure(value, "%")} used`, rank: value >= 95 ? 3 : 2, detail: source(row), usage: value });
    }
    if (row.relationship_type === "wireless_association" && Number.isFinite(c.retry_pct) && Number.isFinite(wirelessLimits.maximum_retry_pct) && row.freshness === "current" && c.retry_pct >= wirelessLimits.maximum_retry_pct)
      add(index.canon(row.remote_device), "slow", { text: `Wireless retries ${noMeasure(c.retry_pct, "%")} · ${index.label(row.local_device)}`, port: c.radio || c.band, rank: 2, detail: source(row) });
  }
  // A device that doesn't answer explains its other warnings.
  for (const down of [...groups.values()].filter((item) => item.topic === "down")) for (const [id, item] of [...groups]) {
    if (item === down || item.key !== down.key || ["disk", "services"].includes(item.topic)) continue;
    down.members.push(...item.members);
    down.rank = Math.max(down.rank, item.rank);
    groups.delete(id);
  }
  const all = [...groups.values()].filter((item) => matches(item.key, item.members.map((member) => member.text).join(" ")));
  const quiet = all.filter((item) => item.topic === "services" || item.topic === "down" && asleep(item.key)), urgent = all.filter((item) => !quiet.includes(item));
  const order = (a, b) => b.rank - a.rank || String(b.since || "").localeCompare(String(a.since || "")) || noNatural(index.label(a.key), index.label(b.key));
  const rows = (items) => items.sort(order).map((item) => {
    const members = item.members.sort((a, b) => b.rank - a.rank || (b.usage || 0) - (a.usage || 0)), top = item.topic === "down" ? members.find((member) => /icmp/i.test(member.text)) || members[0] : members[0];
    const trend = (members.filter((member) => member.usage != null).sort((a, b) => b.usage - a.usage)[0] || {}).trend;
    const shown = members.map((member) => `<li>${noEsc(member.text)} ${noMissing([member.detail, member.since && `since ${new Date(member.since).toLocaleString()}`].filter(Boolean).join(" · "))}</li>`).join("");
    const state = item.topic === "services" ? NO_ZABBIX_SEVERITY[item.rank] || "Warning" : item.topic === "down" && asleep(item.key) ? "Asleep or off" : NO_TOPIC_STATE[item.topic];
    return [link(item.key, item.port), `${noEsc(top.text)}<details data-keep="${noEsc(`performance:${item.key}:${item.topic}`)}"><summary>${members.length > 1 ? `${members.length - 1} more` : "Details"}</summary><ul>${shown}</ul></details>`,
      noState(quiet.includes(item) ? "off" : item.rank >= 3 ? "bad" : "warn", state), item.since ? noEsc(noAge(item.since)) : noMissing("Now"),
      ["disk", "memory", "cpu"].includes(item.topic) ? noTrendText(trend) : noMissing("—")];
  });
  const table = (items, label) => noTable(["Device", "What's wrong", "State", "Since", "Trend"], rows(items), label);
  readings.sort((a, b) => noNatural(index.label(a[0]), index.label(b[0])) || noNatural(a[1] || "", b[1] || "") || noNatural(a[2], b[2]));
  const plain = readings.filter(([key, port, name]) => matches(key, [port, name].join(" ")));
  const soon = filling.filter((item) => item.days <= 365 && matches(item.key, item.name)).sort((a, b) => a.days - b.days);
  return noPanel("What needs attention", urgent.length ? table(urgent, "Performance findings") : "<p>Nothing is slow, overloaded or failing in the available readings.</p>",
    "Related warnings share a line. Trend compares the last hour with the same hour a week ago, or yesterday.") +
    (soon.length ? noPanel("Filling up", noTable(["Device", "Disk", "Used", "Growth", "Full in about"], soon.map((item) => [link(item.key, null), noEsc(item.name.replace(/^Disk /, "")), noEsc(noMeasure(item.value, "%")),
      noEsc(`+${item.trend.change.toFixed(1)} points in 7 days`), noState(item.days <= 30 ? "bad" : item.days <= 90 ? "warn" : "off", noDuration(item.days * 86400))]), "Disks filling up"),
      "A straight line through one week. A cleanup or a large copy changes it.") : "") +
    (quiet.length ? `<details class="atlas-panel" data-keep="performance-quiet"><summary>Other open warnings (${quiet.reduce((sum, item) => sum + item.members.length, 0)})</summary>${table(quiet, "Other open warnings")}</details>` : "") +
    `<details class="atlas-panel" data-keep="performance-snapshots"><summary>Other readings (${plain.length})</summary>${noTable(["Device", "Interface", "Reading", "Value", "Trend", "Source"], plain.map(([key, port, name, value, trend, row]) =>
      [link(key, port), port ? noEsc(port) : "—", noEsc(name), noEsc(value), trend ? noTrendText(trend) : noMissing("—"), noEsc(source(row))]), "Performance readings")}</details>
    <button type="button" data-performance-topology aria-expanded="${!!topologyOpen}">${topologyOpen ? "Hide" : "Show"} troubleshooting topology</button>`;
}

/** Which devices and collectors the readings come from. */
function noPerformanceCoverage(index, filters) {
  const terms = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean);
  const switches = [...noPerformance(index).devices.values()].filter((d) => d.switchInventory &&
    terms.every((term) => [index.label(d.key), index.address(d.key), index.site(d.key), ...d.ports.keys()].join(" ").toLowerCase().includes(term)))
    .sort((a, b) => noNatural(index.label(a.key), index.label(b.key)));
  const coverage = [...noCollectorCoverage([...index.states.values()])].filter(([source]) => /^(zabbix_|snmp|unifi_|fortiswitch_)/.test(source));
  return (switches.length ? noPanel("Managed FortiSwitches", noTable(["Switch", "Controller state", "Interfaces", "Measurement coverage"], switches.map((d) => {
    const c = d.switchInventory.context;
    return [`<button type="button" data-performance-device="${noEsc(d.key)}">${noEsc(index.label(d.key))}</button>`, c.switch_connected == null ? noMissing() : noState(c.switch_connected ? "good" : "warn", c.switch_connected ? "Connected" : "Disconnected"),
      String(d.ports.size), noEsc(`${c.measurement_state === "available" ? "FortiSwitch counters available" : "FortiSwitch measurements unavailable"} · ${d.hosts.length ? d.partial ? "Partial Zabbix or interface coverage" : "Zabbix mapped" : "No mapped Zabbix host"}`)];
  }), "Managed FortiSwitches")) : "") + noPanel("Collector coverage", coverage.length
    ? noTable(["Collector and operation", "Last successful read"], coverage.map(([source, result]) => [noEsc(noAtlasCollectionMessage(source, result)),
      noEsc(result.last_success_at ? new Date(result.last_success_at).toLocaleString() : "Unavailable")]), "Performance collector coverage")
    : "<p>No collector coverage was reported.</p>");
}

function noIdentityPanel(index) {
  const open = [...index.issue.values()].sort((a, b) => Number(b.classification === "conflicting") - Number(a.classification === "conflicting") || noNatural(index.label(a.local_device), index.label(b.local_device)));
  const conflicts = index.rows.filter((row) => row.classification === "conflicting" && !["identity_match", "monitoring_host"].includes(row.relationship_type));
  let html = "";
  if (open.length) {
    html += noPanel("Unresolved identities", noTable(["Device", "Address", "State", "Why", "Possible matches"], open.slice(0, 40).map((row) => {
      const c = row.context, where = [c.ip, c.mac].filter(Boolean).join(" · ");
      return [noEsc(index.label(row.local_device)), noEsc(where) || noMissing(), noState(row.classification === "conflicting" ? "bad" : "warn", noSentence(row.classification)),
        noEsc(NO_IDENTITY_REASONS[c.reason] || noWords(c.reason)), (c.candidates || []).map((key) => noEsc(index.label(key))).join(", ") || noMissing("None")];
    }), "Unresolved identities"), "Atlas does not merge these. Set the device's MAC or IP address in NetOrbit when you have verified which one it is.");
  }
  if (conflicts.length) {
    html += noPanel("Conflicting evidence", noTable(["Evidence", "Between", "Source", "Seen"], conflicts.slice(0, 40).map((row) => [noEsc(NO_ATLAS_LABELS[row.relationship_type] || noSentence(row.relationship_type)),
      noEsc([index.label(row.local_device), index.port(row.local_device, row.local_interface), "↔", index.label(row.remote_device), index.port(row.remote_device, row.remote_interface)].filter(Boolean).join(" ")),
      noEsc(noAtlasSource(row.source)), noEsc(noAge(row.observed_at))]), "Conflicting evidence"));
  }
  return html;
}

/** An IPv4 subnet or interface address as {base, bits, text}, or null. */
function noCidr(value) {
  const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?:\/(\d{1,2}))?$/.exec(String(value == null ? "" : value).trim());
  if (!m || m.slice(1, 5).some((part) => Number(part) > 255) || m[5] != null && Number(m[5]) > 32) return null;
  const bits = m[5] == null ? 32 : Number(m[5]), size = 2 ** (32 - bits);
  const base = Math.floor(m.slice(1, 5).reduce((sum, part) => sum * 256 + Number(part), 0) / size) * size;
  return { base, bits, size, text: `${[24, 16, 8, 0].map((shift) => Math.floor(base / 2 ** shift) % 256).join(".")}/${bits}` };
}

/** FortiOS makes these VLANs itself for its switches: 4088 NAC, 4089 to 4091, 4092 RSPAN, 4093 quarantine. */
const noFortiLinkVlan = (c) => c.vlan_id >= 4088 && c.vlan_id <= 4094;

/** The firewall's networks, the devices in each, and what its rules let one network start towards another. */
function noNetworks(index) {
  const logical = index.rows.filter((row) => (row.context || {}).layer === "logical" && row.freshness !== "expired");
  const of = (type, source) => logical.filter((row) => row.relationship_type === type && String(row.source || "").startsWith(source));
  const configured = of("interface_configuration", "fortigate_");
  const firewalls = [...new Set(configured.map((row) => JSON.stringify([index.canon(row.local_device), row.context.vdom || ""])))].sort();
  return firewalls.map((id) => {
    const [device, vdom] = JSON.parse(id), mine = (row) => index.canon(row.local_device) === device && (row.context.vdom || "") === vdom;
    const interfaces = configured.filter(mine), networks = [], disabled = [], zones = new Map();
    for (const row of of("zone_membership", "fortigate_").filter(mine)) zones.set(row.local_interface, row.context.zone);
    const rules = [...new Map(of("policy_relationship", "fortigate_").filter(mine).map((row) => [row.context.policy_id, row.context])).values()]
      .filter((c) => c.policy_status !== "disable")
      .sort((a, b) => (a.policy_order == null ? a.policy_id : a.policy_order) - (b.policy_order == null ? b.policy_id : b.policy_order));
    const routes = of("route", "fortigate_").filter((row) => mine(row) && !row.context.configured);
    const tunnels = logical.filter((row) => row.relationship_type === "vpn_tunnel" && index.canon(row.local_device) === device);
    const used = (name) => rules.some((c) => [...(c.source_interfaces || []), ...(c.destination_interfaces || [])].some((item) => item === name || item === zones.get(name)));
    const wan = new Set(routes.filter((row) => row.context.default_route && row.local_interface).map((row) => row.local_interface));
    for (const row of interfaces) {
      const c = row.context, name = row.local_interface;
      if (c.admin_status === "down") {
        const net = [c.subnet || c.address, ...(c.addresses || [])].map(noCidr).find((item) => item && item.bits < 32 && item.base);
        if ((net || c.vlan_id != null && !noFortiLinkVlan(c)) && c.role !== "wan") disabled.push([c.description || name, c.vlan_id != null && `VLAN ${c.vlan_id}`, net ? net.text : "no address"].filter(Boolean).join(" · "));
        continue;
      }
      const tunnel = tunnels.filter((item) => item.local_interface === name || item.context.bound_interface === name && item.source === "manual_site");
      const base = { name: c.description || name, iface: name, vlan: c.vlan_id, zone: zones.get(name), devices: [] };
      if (c.role === "wan" || wan.has(name) && !tunnel.length) {
        if (wan.has(name) || used(name)) networks.push({ ...base, name: "Internet", kind: "internet", via: c.description || name, subnets: [] });
        continue;
      }
      if (tunnel.length || /^tunnel$/i.test(c.interface_type || "")) {
        const subnets = [...new Set(routes.filter((item) => item.local_interface === name && !item.context.default_route).map((item) => (noCidr(item.context.subnet) || {}).text))].filter(Boolean);
        if (!subnets.length && !used(name)) continue;
        const peer = tunnel.find((item) => item.remote_device && index.role(item.remote_device)), live = tunnel.find((item) => String(item.source).startsWith("fortigate_"));
        const site = peer && index.site(index.canon(peer.remote_device));
        networks.push({ ...base, name: site ? `Remote site ${site}` : base.name, kind: "tunnel", subnets: subnets.map(noCidr), tunnel: live ? live.context.operational_state : "unknown" });
        continue;
      }
      const subnets = [...new Map([c.subnet || c.address, ...(c.addresses || [])].map(noCidr).filter((net) => net && net.bits < 32 && net.base).map((net) => [net.text, net])).values()];
      if (subnets.length) networks.push({ ...base, kind: c.fortilink ? "fortilink" : "network", builtin: !!c.fortilink || noFortiLinkVlan(c), subnets });
    }
    const every = [...index.states.values()].filter((state) => ["hub", "device"].includes(state.attributes.kind));
    const placed = new Set();
    for (const state of every) {
      const key = index.canon(state.attributes.node_key), ip = noCidr(state.attributes.ip);
      if (!ip || placed.has(key)) continue;
      let best = null;
      for (const network of networks) for (const net of network.subnets) {
        if (ip.base >= net.base && ip.base < net.base + net.size && (!best || net.bits > best.bits)) best = { network, bits: net.bits };
      }
      if (!best) continue;
      placed.add(key);
      best.network.devices.push({ key, label: index.label(key), ip: state.attributes.ip, online: state.state === "online" });
    }
    // A network the scan doesn't cover still has the addresses in the firewall's ARP table.
    const guests = new Map(index.rows.filter((row) => row.relationship_type === "virtual_interface" && row.context.mac).map((row) => [noMac(row.context.mac), row.local_device]));
    const unscanned = networks.filter((network) => network.kind === "network" && !network.devices.length);
    for (const row of index.rows) {
      if (row.relationship_type !== "ip_reachability" || row.source !== "fortigate_arp" || row.freshness !== "current" || row.classification === "conflicting" || index.canon(row.local_device) !== device) continue;
      const c = row.context, ip = noCidr(c.ip), network = ip && unscanned.find((item) => item.subnets.some((net) => ip.base >= net.base && ip.base < net.base + net.size));
      if (!network || network.devices.some((item) => item.ip === c.ip)) continue;
      const key = index.canon(guests.get(noMac(c.mac)) || row.remote_device || c.mac);
      const label = index.label(key);
      network.devices.push({ key, label: label.startsWith("Unknown device") ? `${network.name} device` : label, ip: c.ip, online: true });
    }
    for (const network of networks) network.devices.sort((a, b) => noNatural(a.label, b.label) || noNatural(a.ip, b.ip));
    const rank = { network: 0, fortilink: 1, tunnel: 2, internet: 3 };
    networks.sort((a, b) => rank[a.kind] - rank[b.kind] || noNatural(a.name, b.name) || noNatural(a.iface, b.iface));
    const names = networks.map((network) => network.name);
    for (const network of networks) if (names.filter((name) => name === network.name).length > 1) network.name += ` (${network.iface})`;
    const covers = (list, network) => (list || []).some((name) => name === "any" || name === network.iface || network.zone && name === network.zone);
    const access = (from, to) => {
      const matched = [];
      let state = "blocked";
      // The firewall uses the first rule that matches, so nothing below an unlimited rule applies.
      for (const c of rules) {
        if (!covers(c.source_interfaces, from) || !covers(c.destination_interfaces, to)) continue;
        const limits = c.policy_limits, accept = c.policy_action === "accept" || c.policy_action === "ipsec";
        matched.push(c);
        if (accept && limits && !limits.length) state = matched.length > 1 && matched.some((item) => item.policy_action === "deny") ? "exceptions" : "open";
        else if (accept && state === "blocked") state = limits ? "limited" : "allowed";
        if (limits && !limits.length) break;
      }
      return { state, rules: matched };
    };
    return { device, vdom, networks, disabled: disabled.sort(noNatural), access, rules, readable: rules.length > 0 };
  }).filter((firewall) => firewall.networks.length);
}

const NO_ACCESS = {
  open: ["good", "Open", "any address and service"], exceptions: ["good", "Open*", "everything except what a deny rule above it blocks"],
  limited: ["warn", "Limited", "only some addresses, services, times or users"], allowed: ["off", "Allowed", "the rule's limits weren't read"],
  blocked: ["off", "Blocked", "no rule allows it"],
};

function noNetworkPanels(index, filters) {
  const terms = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean), vlan = (filters.vlan || "").trim(), subnet = (filters.subnet || "").trim();
  return noNetworks(index).map(({ device, vdom, networks: every, disabled, access, readable }, i, all) => {
    // The FortiSwitch's own networks only add empty rows until something is on one.
    const quiet = terms.length || vlan || subnet ? [] : every.filter((network) => network.builtin && !network.devices.length), networks = every.filter((network) => !quiet.includes(network));
    const shown = networks.filter((network) => (!vlan || String(network.vlan) === vlan) && (!subnet || network.subnets.some((net) => net.text.includes(subnet)))
      && terms.every((term) => [network.name, network.iface, network.zone, ...network.subnets.map((net) => net.text), ...network.devices.flatMap((d) => [d.label, d.ip])].join(" ").toLowerCase().includes(term)));
    const where = all.length > 1 ? ` · ${[index.label(device), vdom].filter(Boolean).join(" · ")}` : "", id = JSON.stringify([device, vdom]);
    const devices = (network) => {
      const online = network.devices.filter((d) => d.online).length;
      return network.kind === "internet" ? "—" : !network.devices.length ? noMissing("None on the map")
        : `<details data-keep="${noEsc(`network:${id}:${network.iface}`)}"${terms.length ? " open" : ""}><summary>${online} online of ${network.devices.length}</summary><ul>${network.devices.map((d) => `<li>${noEsc(`${d.label} · ${d.ip}`)}${d.online ? "" : ` ${noMissing("not online")}`}</li>`).join("")}</ul></details>`;
    };
    const kind = (network) => network.kind === "tunnel" ? `VPN tunnel ${network.iface} ${network.tunnel === "up" ? noState("good", "Up") : network.tunnel === "down" ? noState("bad", "Down") : noState("off", noSentence(noWords(network.tunnel)))}`
      : noEsc([network.kind === "internet" ? `Through ${network.via}` : network.iface, network.vlan != null && `VLAN ${network.vlan}`, network.kind === "fortilink" && "FortiSwitch management"].filter(Boolean).join(" · "));
    const table = noTable(["Network", "Addresses", "Interface", "Devices"], shown.map((network) => [`<b>${noEsc(network.name)}</b>`,
      network.subnets.map((net) => noEsc(net.text)).join("<br>") || "—", kind(network), devices(network)]), "Networks");
    const cells = networks.map((from) => networks.map((to) => from === to ? null : access(from, to)));
    const rule = (c) => `${noEsc(c.name || `Rule ${c.policy_id}`)} ${noMissing([c.policy_action === "deny" ? "Blocks" : "Allows", c.policy_limits == null ? "limits not read" : c.policy_limits.length ? `limited by ${c.policy_limits.join(", ")}` : "everything",
      (c.policy_services || []).join(", ")].filter(Boolean).join(" · "))}`;
    const used = new Set(cells.flat().filter(Boolean).map((cell) => cell.state));
    const matrix = readable ? noPanel(`Who can start a connection to whom${where}`,
      `<div class="atlas-access">${noTable(["From ↓ To →", ...networks.map((network) => network.name)], networks.map((from, a) => [`<b>${noEsc(from.name)}</b>`,
        ...cells[a].map((cell) => cell ? noState(NO_ACCESS[cell.state][0], NO_ACCESS[cell.state][1]) : "—")]), "Access between networks")}</div>
      <p class="atlas-meta">${Object.entries(NO_ACCESS).filter(([state]) => used.has(state)).map(([, [, word, meaning]]) => noEsc(`${word}: ${meaning}.`)).join(" ")} Replies to an allowed connection always come back.</p>
      ${networks.map((from, a) => { const to = networks.map((network, b) => [network, cells[a][b]]).filter(([, cell]) => cell && cell.rules.length);
        return to.length ? `<details data-keep="${noEsc(`access:${id}:${from.iface}`)}"><summary>Rules from ${noEsc(from.name)}</summary><ul>${to.map(([network, cell]) => `<li>To <b>${noEsc(network.name)}</b><ul>${cell.rules.map((c) => `<li>${rule(c)}</li>`).join("")}</ul></li>`).join("")}</ul></details>` : ""; }).join("")}`,
      "Read from the firewall's rules, in order. Traffic was not tested, and devices on the same network reach each other without the firewall.")
      : noPanel(`Who can start a connection to whom${where}`, `<p>${noMissing("The firewall's rules weren't read")}</p>`);
    return noPanel(`Networks${where}`, (shown.length ? table : `<p>${noMissing("No network matches your search")}</p>`)
      + (disabled.length ? `<p class="atlas-meta">Switched off on the firewall: ${disabled.map(noEsc).join("; ")}</p>` : "")
      + (quiet.length ? `<p class="atlas-meta">Used by the FortiSwitches themselves, with no devices on the map: ${quiet.map((network) => noEsc([network.name, ...network.subnets.map((net) => net.text)].join(" · "))).join("; ")}. Search for one to see its access.</p>` : "")) + matrix;
  }).join("");
}

function noSitePanel(index) {
  const sites = [...index.siteRows].sort(([a], [b]) => noNatural(index.site(a), index.site(b)) || noNatural(index.label(a), index.label(b)));
  return sites.length ? noPanel("Site membership", noTable(["Device", "Role", "Site", "Evidence"], sites.map(([key, rows]) => [
    noEsc(index.label(key)), noEsc(index.role(key)) || noMissing(),
    [...new Set(rows.map((row) => noEsc(noSiteName(row.remote_device))))].join("<br>"),
    rows.map((row) => noEsc(`${noSentence(row.classification)} · ${noAge(row.observed_at)}`)).join("<br>"),
  ]), "Site membership")) : "";
}

const noEvidenceTime = (at) => at && Number.isFinite(Date.parse(at))
  ? `${new Date(at).toLocaleString()} · ${noAge(at)}` : "Time unavailable";
const noEpochTime = (seconds) => Number.isFinite(seconds) && seconds > 0 && seconds < 253402300800
  ? new Date(seconds * 1000).toISOString() : null;

function noCapturePanel(index, collections) {
  const records = noCaptureStates(index);
  const observed = (row) => row.classification === "confirmed" && row.freshness === "current";
  const direction = ({ context: { observed_direction: flow } }) => `${flow.from} → ${flow.to}`;
  const details = (title, rows) => `<div><dt>${noEsc(title)}</dt><dd>${rows.length ? rows.join("<br>") : noMissing("Unverified")}</dd></div>`;
  const sourceTime = (row) => [noAtlasSource(row.source), noEvidenceTime(row.observed_at), noSentence(row.freshness)];
  const describe = (row, observation, at) => {
    const c = row.context;
    return noEsc([index.label(row.local_device), row.local_interface, c.name || c.key,
      observation, noMeasure(c.value, c.units),
      at && `Event ${noEvidenceTime(at)}`,
      ...sourceTime(row), noSampleState(c.sample_state)].filter(Boolean).join(" · "));
  };
  const cabled = new Set();
  for (const row of index.rows) {
    if (row.relationship_type !== "physical_cabling" || !observed(row) || row.context.layer === "monitoring") continue;
    for (const [side, opposite] of [["local", "remote"], ["remote", "local"]]) {
      if (row[`${side}_interface`] == null || row[`${opposite}_interface`] == null || !index.known(row[`${opposite}_device`])) continue;
      cabled.add(JSON.stringify(index.endpoint(row, side)));
    }
  }
  const operator = index.rows.filter((row) => row.relationship_type === "span_observation" && row.source === "manual_span");
  const span = !operator.length ? "" : noPanel("FortiGate SPAN", (operator.length ? operator.map((row) => {
    const from = index.endpoint(row, "local"), to = index.endpoint(row, "remote");
    const site = index.site(row.local_device), device = index.label(row.local_device);
    const forwarding = cabled.has(JSON.stringify(from));
    return `<details class="atlas-evidence-group" data-keep="${noEsc(JSON.stringify(["span", ...from, ...to]))}">
      <summary><b>${noEsc([site, device].filter(Boolean).join(" · "))}</b> ${noEsc(`${from[1]} → ${to[1]} · ${noSentence(row.context.direction)}`)}
      ${!forwarding ? noState("warn", "Forwarding attachment unverified") : ""}</summary>
      <dl>${details("Administrator-confirmed SPAN", [noEsc(sourceTime(row).join(" · "))])}
      ${details("Forwarding coverage", [noEsc(forwarding ? `Verified cable at ${from[1]}. Forwarding beyond that attachment is unverified.`
        : `Forwarding attachment at ${from[1]} is unverified.`)])}
      ${details("Capture coverage", [noEsc(cabled.has(JSON.stringify(to)) ? `Verified cable at ${to[1]}. Packet delivery is unverified.`
        : `Receiving cable and packet delivery from ${to[1]} are unverified.`)])}</dl></details>`;
  }).join("") : "<p>Administrator-confirmed SPAN details are unavailable.</p>") +
    "<p>The configured FortiGate reads supply no SPAN evidence.</p>");
  const outputs = records.map((record) => {
    const { copies, cables, deliveries, counters, processing } = record;
    const flows = [...new Set(copies.map(direction))];
    const newest = (rows) => rows.slice().sort((a, b) => (Date.parse(b.observed_at) || 0) - (Date.parse(a.observed_at) || 0))[0];
    const latestDirections = flows.map((flow) => newest(deliveries.filter((row) => direction(row) === flow))).filter(Boolean);
    const processingStages = counters.filter((row) => row.context.stage === "application_processing");
    const ingress = counters.filter((row) => ["interface_ingress", "guest_ingress"].includes(row.context.stage));
    const stage = (type) => counters.filter((row) => row.context.stage === type).map((row) =>
      describe(row, noSentence(row.context.observation), row.context.measurement_at));
    const receipt = noTapReceipt(record);
    return `<details class="atlas-evidence-group" data-keep="${noEsc(JSON.stringify(["capture", record.tap, record.output]))}">
      <summary><b>${noEsc(`${index.label(record.tap)} · ${record.output}`)}</b> ${noState(receipt.kind, receipt.text)}</summary>
      <dl>
      ${details("Configured replication", copies.length ? copies.map((row) => noEsc([direction(row), ...sourceTime(row), row.context.reference].filter(Boolean).join(" · "))) : [noMissing("No copy configured")])}
      ${details("Cable verification", cables.length ? cables.map((row) => noEsc([...index.endpoint(row, "remote").map((item, i) => i ? item : index.label(item)),
        noSentence(row.classification), ...sourceTime(row), row.context.reference].filter(Boolean).join(" · "))) : [noMissing("No cable recorded")])}
      ${details("TAP output link", (record.port.context.reported_interfaces || []).map((row) => noEsc([
        row.oper_status === 1 || row.up === true ? "Up" : row.oper_status === 2 || row.oper_status === 7 || row.up === false ? "Down" : "State not reported",
        noAtlasSource(row.source), noEvidenceTime(row.observed_at), noSentence(row.freshness)].filter(Boolean).join(" · "))))}
      ${details("Receiving interface link", cables.map((row) => {
        const { state, at, source } = record.receiving.get(row);
        return noEsc([index.label(row.remote_device), index.port(row.remote_device, row.remote_interface), state === "unknown" ? "Not reported" : noSentence(state),
          source && noAtlasSource(source), at && noEvidenceTime(at)].filter(Boolean).join(" · "));
      }))}
      ${details("Configured virtual path", record.paths.map((row) => noEsc([index.label(row.local_device), row.local_interface, "→", index.label(row.remote_device),
        row.remote_interface, noSentence(row.classification), ...sourceTime(row)].filter(Boolean).join(" · "))))}
      ${details("Copied direction verified", latestDirections.length ? latestDirections.map((row) =>
        noEsc([direction(row), row.context.verification_reference, ...sourceTime(row)].filter(Boolean).join(" · "))) : [noMissing("Not verified")])}
      ${details("Observed ingress", ingress.map((row) => describe(row, row.context.value == null ? "RX unverified" :
        row.freshness === "stale" ? "Earlier RX sample" : row.context.observation === "observed" ? "RX observed" :
          row.context.observation === "no_ingress_in_sample" ? "No RX in this sample" : "RX unverified")))}
      ${details("Application processing", processing.map((row) => describe(row, observed(row) && row.context.value != null
        ? row.context.value > 0 ? "Zeek processed packets in the sample" : "No Zeek packets processed in this sample" : "Current processing unverified", row.context.measurement_at))
        .concat(processingStages.map((row) => describe(row, String(row.context.key).startsWith("corelight.suricata_packets") ? "Suricata kernel capture sample" : "Application counter", row.context.measurement_at))))}
      ${details("Archive publication", stage("archive_publication"))}
      ${details("Source inspection", stage("inspection_completeness"))}
      </dl></details>`;
  });
  const coverage = [...collections].filter(([source]) => /^(zabbix_(items|history)$|proxmox:|snmp_interfaces|tap:capture_paths$)/.test(source));
  const collectors = coverage.length ? `<details class="atlas-panel" data-keep="capture-collectors"><summary>Collector availability</summary><ul>${coverage.map(([source, report]) =>
    `<li>${noEsc([noAtlasCollectionMessage(source, report), report.last_attempt_at && `Last attempt ${noEvidenceTime(report.last_attempt_at)}`,
      report.last_success_at && `Last successful read ${noEvidenceTime(report.last_success_at)}`].filter(Boolean).join(" · "))}</li>`).join("")}</ul></details>` : "";
  const gaps = index.rows.filter((row) => row.relationship_type === "visibility_gap");
  const notes = new Set(gaps.map((row) => `${index.label(row.local_device)} · ${row.context.observed_direction ? direction(row) + " · " : ""}${row.context.detail}`));
  // What each output watches, by the devices on either side of the inline pair.
  const beside = new Map(), watched = new Set();
  for (const row of index.rows) {
    if (row.relationship_type !== "physical_cabling") continue;
    for (const [side, other] of [["local", "remote"], ["remote", "local"]]) {
      if (!String(row[`${side}_device`]).startsWith("tap:") || !row[`${other}_device`]) continue;
      const [peer, port] = index.endpoint(row, other);
      beside.set(JSON.stringify([row[`${side}_device`], row[`${side}_interface`]]), [index.label(peer), port].filter(Boolean).join(" "));
      watched.add(JSON.stringify([peer, port]));
    }
  }
  const summary = records.map((record) => {
    const flows = [...new Set(record.copies.map(direction))], receipt = noTapReceipt(record);
    const pairs = [...new Set(record.copies.map((row) => [row.context.observed_direction.from, row.context.observed_direction.to].sort(noNatural)
      .map((port) => beside.get(JSON.stringify([record.tap, port])) || port).join(" ↔ ")))];
    const guests = record.paths.filter((row) => String(row.remote_device).includes(":guest:")).map((row) => index.label(row.remote_device));
    const targets = record.cables.map((row) => { const [peer, port] = index.endpoint(row, "remote"); return [index.label(peer), port].filter(Boolean).join(" "); });
    // A packet check proves a direction on its date. It doesn't expire, but it says nothing about now.
    const proofs = flows.map((flow) => record.deliveries.filter((row) => direction(row) === flow).map((row) => Date.parse(row.observed_at)).filter(Number.isFinite).sort((a, b) => b - a)[0]).filter(Boolean);
    return [`<b>${noEsc(record.output)}</b>`, pairs.length ? pairs.map(noEsc).join("<br>") : noMissing("Nothing"),
      targets.length ? noEsc([...new Set(targets), ...new Set(guests)].join(" → ")) : noMissing("No cable"),
      `${noState(receipt.kind, receipt.text)}${receipt.reading ? ` ${noEsc(receipt.reading)}` : ""}`, receipt.at ? noEsc(noAge(receipt.at)) : noMissing("—"),
      !flows.length || !targets.length ? noMissing("—") : proofs.length ? noEsc(`${proofs.length} of ${flows.length} · ${new Date(Math.min(...proofs)).toLocaleDateString()}`) : noMissing("Not checked")];
  });
  const unwatched = new Map(), home = "hub:gateway";
  if (watched.size) for (const row of index.rows) {
    if (!["physical_cabling", "protocol_adjacency", "controller_uplink"].includes(row.relationship_type) || (row.context.layer || "physical") !== "physical" || row.classification === "conflicting" || !row.remote_device) continue;
    for (const [side, other] of [["local", "remote"], ["remote", "local"]]) {
      const [key, port] = index.endpoint(row, side), [peer] = index.endpoint(row, other);
      if (key !== home || peer === home || port == null || String(peer).startsWith("tap:") || !index.known(row[`${other}_device`]) || /^fortilink$/i.test(port) || watched.has(JSON.stringify([key, port]))) continue;
      noMap(unwatched, peer, () => new Set()).add(port);
    }
  }
  const behind = (top) => { let count = 0; const seen = new Set([top]), queue = [top];
    while (queue.length) { const at = queue.shift(); for (const [key, state] of index.states) if (state.attributes.link && !seen.has(key) && index.canon(state.attributes.link) === at) {
      seen.add(key); queue.push(key); if (state.attributes.kind === "device") count++; } }
    return count; };
  const remote = [...index.states.keys()].filter((key) => index.role(key) === "Remote gateway");
  const blind = [...unwatched].filter(([peer]) => !remote.includes(peer)).map(([peer, ports]) => { const count = behind(peer);
    return [`<b>${noEsc(index.label(peer))}</b>`, noEsc([...ports].sort(noNatural).join(", ")), count ? noEsc(count) : noMissing("—")]; }).sort((a, b) => noNatural(a[0], b[0]));
  return (outputs.length ? noPanel("What each TAP output delivers", noTable(["Output", "Watches", "Goes to", "Traffic now", "Read", "Directions checked"], summary, "TAP outputs") +
      `<details data-keep="capture-evidence"><summary>Evidence for each output</summary>${outputs.join("")}</details>`,
      "Traffic now comes from the counters at the receiving end. They can't tell the two directions apart, so each direction needs a packet check, shown with its date.") : "") +
    (watched.size ? noPanel("Not watched by the TAP", (blind.length ? noTable([`Connected to ${index.label(home)}`, "Port", "Devices behind it"], blind, "Links the TAP does not watch") : "<p>Every known link of the firewall is watched.</p>") +
      (remote.length ? `<p class="atlas-meta">${noEsc(remote.map((key) => index.label(key)).join(", "))}: a remote site's own traffic never crosses the TAP. Its VPN tunnel does, encrypted.</p>` : ""),
      "Traffic on these links reaches a sensor only when it also crosses a watched link. Traffic between devices on the same switch, access point or host never does.") : "") +
    span + collectors + (notes.size ? `<details class="atlas-panel" data-keep="capture-gaps"><summary>Coverage gaps (${notes.size})</summary>
    <ul>${[...notes].slice(0, 30).map((line) => `<li>${noEsc(line)}</li>`).join("")}</ul></details>` : "");
}

/** Signal at or above -67 dBm carries anything. Below -75, or the owner's own limit, a device drops out or slows down. */
const noSignal = (dbm, limit) => dbm == null ? noMissing() : noState(dbm < limit ? "bad" : dbm < -67 ? "warn" : "good", `${dbm} dBm`);

function noWirelessPanels(index, filters) {
  const aps = new Map(), query = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean);
  const ap = (key) => noMap(aps, index.canon(key), () => ({ key: index.canon(key), reports: [], clients: new Map() }));
  for (const row of index.rows) {
    if (row.relationship_type === "unifi_device" && row.context.device_role === "access_point") ap(row.local_device).reports.push(row);
    if (row.relationship_type !== "wireless_association" || !row.remote_device || index.crossesSites(row.local_device, row.remote_device)) continue;
    const clients = ap(row.remote_device).clients, mac = index.canon(row.local_device), prior = clients.get(mac);
    if (!prior || prior.freshness !== "current" && row.freshness === "current") clients.set(mac, row);
  }
  for (const key of index.states.keys()) if (index.role(key) === "Access point") ap(key);
  // A client belongs to one access point: the newest current association.
  const home = new Map(), competing = new Set(), uplinks = new Map();
  for (const row of index.rows) if (row.relationship_type === "controller_uplink" && row.remote_device
    && ["wireless", "physical"].includes(row.context.layer) && !index.crossesSites(row.local_device, row.remote_device)) {
    const [key, localPort] = index.endpoint(row, "local"), [peer, remotePort] = index.endpoint(row, "remote");
    noMap(uplinks, key, () => new Set()).add([
      `${row.context.layer === "wireless" ? "Wireless uplink to" : "Wired uplink to"} ${index.label(peer)}`,
      remotePort, localPort && `local ${localPort}`, noSentence(row.classification), noSentence(row.freshness)].filter(Boolean).join(" · "));
  }
  for (const item of aps.values()) for (const [mac, row] of item.clients) {
    const old = home.get(mac);
    if (old && old.item !== item && row.freshness === "current" && old.row.freshness === "current" && row.observed_at === old.row.observed_at) competing.add(mac);
    if (!old || (row.freshness === "current") > (old.row.freshness === "current") || row.freshness === old.row.freshness && String(row.observed_at) > String(old.row.observed_at)) home.set(mac, { item, row });
  }
  for (const item of aps.values()) for (const mac of [...item.clients.keys()]) {
    if (home.get(mac).item !== item && !competing.has(mac)) item.clients.delete(mac);
  }
  const groups = new Map(), overview = [], weak = [];
  const set = (index.wirelessLimits || {}).minimum_signal_dbm, limit = Number.isFinite(set) ? set : -75;
  const links = noWirelessGraph(index, {}, new Set()).edges;
  const back = (key) => [...new Set(links.filter((edge) => edge.to.key === key).map((edge) => edge.kind === "wireless_uplink" ? `Mesh through ${edge.from.label}`
    : `Wired to ${edge.from.label}${edge.p.key == null ? "" : ` ${edge.p.label}`}`))].join(", ");
  for (const item of [...aps.values()].sort((a, b) => noNatural(index.label(a.key), index.label(b.key)))) {
    const report = item.reports.find((row) => row.freshness === "current") || item.reports[0], c = report ? report.context : {};
    const name = index.label(item.key);
    const area = c.area_name || c.area_id;
    const collection = report && index.collections.get(report.source);
    const site = index.site(item.key) || c.site || (collection && collection.label);
    const clients = [...item.clients.values()].filter((row) => query.every((term) => [name, area, site, index.label(row.local_device), row.context.ssid, row.context.client_mac, row.context.band].join(" ").toLowerCase().includes(term))
      && (!filters.vlan || !filters.vlan.trim() || String(row.context.vlan_id) === filters.vlan.trim()));
    if ((query.length || filters.vlan) && !clients.length && !query.every((term) => [name, area, site].join(" ").toLowerCase().includes(term))) continue;
    const heard = clients.filter((row) => row.freshness === "current" && row.context.signal_dbm != null), low = heard.filter((row) => row.context.signal_dbm < limit);
    weak.push(...low.map((row) => ({ row, name })));
    // An access point no controller describes still has the devices the map places behind it.
    const behind = report || item.clients.size ? 0 : [...index.states.values()].filter((state) => state.attributes.kind === "device" && state.attributes.link && index.canon(state.attributes.link) === item.key).length;
    overview.push([`<b>${noEsc(name)}</b>${report && c.connected === false ? ` ${noState("bad", "Disconnected")}` : ""}`, noEsc(back(item.key)) || noMissing("Uplink not known"),
      !report && !item.clients.size ? noEsc(`${behind} behind it`) : noEsc(item.clients.size), !heard.length ? noMissing() : noSignal(Math.min(...heard.map((row) => row.context.signal_dbm)), limit),
      !heard.length ? noMissing() : low.length ? noEsc(low.length) : "0"]);
    const vlans = new Map();
    for (const row of item.clients.values()) if (row.context.ssid && row.context.vlan_id != null) noMap(vlans, row.context.ssid, () => new Set()).add(row.context.vlan_id);
    const radios = (c.radios || []).map((r) => [noEsc(r.band), r.channel == null ? noMissing() : noEsc(`${r.channel}${r.width_mhz ? ` (${r.width_mhz} MHz)` : ""}`), r.clients == null ? noMissing() : noEsc(r.clients),
      r.channel_utilization_pct == null ? noMissing() : noEsc(`${r.channel_utilization_pct}%`), r.retry_pct == null ? noMissing() : noEsc(`${r.retry_pct}%`), r.tx_power_dbm == null ? noMissing() : noEsc(`${r.tx_power_dbm} dBm`)]);
    const ssids = new Map();
    for (const n of c.networks || []) { const s = noMap(ssids, n.ssid, () => ({ bands: new Set(), clients: 0, known: false })); if (n.band) s.bands.add(n.band); if (n.clients != null) { s.clients += n.clients; s.known = true; } }
    const networks = [...ssids].map(([ssid, s]) => `${ssid} (${[[...s.bands].join(", "), vlans.has(ssid) ? `VLAN ${[...vlans.get(ssid)].join(", ")}` : "VLAN not reported", s.known ? `${s.clients} client${s.clients === 1 ? "" : "s"}` : ""].filter(Boolean).join(", ")})`);
    const state = !report ? noState("warn", "No controller report") : c.connected === false ? noState("bad", "Disconnected") : report.freshness === "current" ? noState("good", "Connected") : noState("warn", "Stale");
    const limits = index.wirelessLimits || {};
    const exception = (value, most) => Number.isFinite(value) && Number.isFinite(most) && value > most
      ? " " + noState("warn", "Outside configured limit") : "";
    const table = clients.length ? noTable(["Client", "SSID", "VLAN", "Band and channel", "Signal", "Retries", "Rate down / up", "Seen"], clients.sort((a, b) => noNatural(index.label(a.local_device), index.label(b.local_device))).slice(0, 60).map((row) => {
      const d = row.context, val = (v, text) => (v == null || v === "" ? noMissing() : noEsc(text == null ? v : text));
      return [noEsc(index.label(row.local_device)), val(d.ssid), val(d.vlan_id), val([d.band, d.channel == null ? "" : `ch ${d.channel}`].filter(Boolean).join(", ")), noSignal(d.signal_dbm, limit),
        val(d.retry_pct, `${d.retry_pct}%`) + exception(d.retry_pct, limits.maximum_retry_pct), d.tx_rate_kbps == null && d.rx_rate_kbps == null ? noMissing() : noEsc(`${noBits(d.tx_rate_kbps == null ? null : d.tx_rate_kbps * 1000) || "?"} / ${noBits(d.rx_rate_kbps == null ? null : d.rx_rate_kbps * 1000) || "?"}`),
        noEsc(noAge(row.observed_at)) + (d.previous_ap_mac ? `<br><span class="atlas-none">${noEsc(`Previous AP ${index.label(d.previous_ap_mac)}${d.previous_seen_at ? ` · ${noAge(new Date(d.previous_seen_at * 1000).toISOString())}` : ""}`)}</span>` : "") +
        (row.freshness === "stale" ? " " + noState("warn", "Stale") : "") +
        (competing.has(index.canon(row.local_device)) ? " " + noState("warn", "Competing association") : "")];
    }), `Clients on ${name}`) : '<p class="atlas-meta">No clients reported on this access point.</p>';
    const air = (c.radios || []).filter((r) => r.channel != null).map((r) => `${r.band} ch ${r.channel}`).join(", ");
    noMap(groups, site || area || "", () => []).push(`<details class="atlas-panel atlas-ap" data-keep="ap:${noEsc(item.key)}"${query.length || (filters.vlan || "").trim() ? " open" : ""}><summary><b>${noEsc(name)}</b> ${state} <span class="atlas-none">${noEsc([c.model, area, `${item.clients.size} client${item.clients.size === 1 ? "" : "s"}`, air || "Radios not reported", c.ip].filter(Boolean).join(" · "))}</span></summary>
      ${[...(uplinks.get(item.key) || [])].map((text) => `<p class="atlas-meta">${noEsc(text)}</p>`).join("")}
      ${radios.length ? noTable(["Radio", "Channel", "Clients", "Channel use", "Retries", "Power"], radios, `Radios of ${name}`) : '<p class="atlas-meta">Radio details are not reported for this access point.</p>'}
      ${networks.length ? `<p class="atlas-meta">${noEsc(`Networks: ${networks.join("; ")}`)}</p>` : ""}${table}</details>`);
  }
  const cells = [...groups].map(([site, cards]) => site ? noPanel(site, cards.join("")) : cards.join("")).join("");
  weak.sort((a, b) => a.row.context.signal_dbm - b.row.context.signal_dbm);
  const summary = overview.length ? noPanel("Access points", noTable(["Access point", "Connects back", "Devices", "Weakest signal", "Weak devices"], overview, "Access points"), `Weak means below ${limit} dBm.`) : "";
  const weakest = weak.length ? noPanel("Weak signals", noTable(["Device", "Access point", "Signal", "Band and channel", "Network"], weak.slice(0, 30).map(({ row, name }) => {
    const d = row.context;
    return [noEsc(index.label(row.local_device)), noEsc(name), noSignal(d.signal_dbm, limit), noEsc([d.band, d.channel == null ? "" : `ch ${d.channel}`].filter(Boolean).join(", ")) || noMissing(), d.ssid ? noEsc(d.ssid) : noMissing()];
  }), "Weak signals") + (weak.length > 30 ? `<p class="atlas-meta">${weak.length - 30} more. Search to narrow the list.</p>` : "")) : "";
  if (cells) return summary + weakest + cells;
  return noPanel("Access points", '<p class="atlas-meta">No access point or client matches. Wireless details come from the Home Assistant UniFi integration.</p>');
}

/** Monitored hosts without a device, and monitored interfaces without a port, with a way to map them. */
function noUnmappedPanel(index, form) {
  const objects = index.rows.filter((row) => row.relationship_type === "monitoring_host");
  const hosts = objects.filter((row) => String(row.local_device).startsWith("zabbix:") &&
    !["service_object", "out_of_scope"].includes(row.context.reconciliation));
  const loose = new Map();
  for (const row of index.rows) if (row.relationship_type === "monitoring_metric" && row.context.interface_resolution === "unresolved" && !String(row.local_device).startsWith("zabbix")) {
    noMap(noMap(loose, index.canon(row.local_device), () => new Map()), row.context.reported_interface, () => row.context);
  }
  const all = [...index.states].filter(([, s]) => ["hub", "device"].includes(s.attributes.kind)).map(([key]) => [key, index.label(key)]).sort((a, b) => noNatural(a[1], b[1]));
  let html = "";
  const mappings = (list, title) => noPanel(`${title} (${list.length})`, noTable(["Zabbix host", "Address", "Why", "Map to"], list.slice(0, 50).map((row) => {
    const c = row.context, picked = form[c.host_id], candidates = c.candidate_nodes || [];
    const options = candidates.map((key) => [key, `${index.label(key)} (possible match)`]).concat(all.filter(([key]) => !candidates.includes(key)));
    const addresses = (c.interfaces || []).map((i) => (i.use_ip ? i.ip : i.dns) || i.ip || i.dns).filter(Boolean);
    return [noEsc(c.name || c.technical_name || "Unnamed host") + (c.technical_name && c.technical_name !== c.name ? `<br><span class="atlas-none">${noEsc(c.technical_name)}</span>` : ""), noEsc([...new Set(addresses)].join(", ")) || noMissing(),
      noEsc(NO_IDENTITY_REASONS[c.mapping_reason] || noWords(c.mapping_reason)),
      `<span class="atlas-map-row"><select data-map-host="${noEsc(c.host_id)}" aria-label="${noEsc(`Device for ${c.name || c.technical_name || c.host_id}`)}"><option value="">Choose a device</option>${options.map(([key, text]) => `<option value="${noEsc(key)}"${key === picked ? " selected" : ""}>${noEsc(text)}</option>`).join("")}</select>
        <button type="button" data-map-save="${noEsc(c.host_id)}">Save mapping</button></span>`];
  }), title), "Saving adds the host ID to the device’s Zabbix host ID field.");
  const ambiguous = hosts.filter((row) => row.context.reconciliation === "ambiguous");
  const unmatched = hosts.filter((row) => row.context.reconciliation !== "ambiguous");
  if (unmatched.length) html += mappings(unmatched, "Monitored hosts without a device");
  if (ambiguous.length) html += mappings(ambiguous, "Ambiguous monitored hosts");
  const byHost = new Map(objects.map((row) => [row.context.host_id, row.context]));
  const dependencies = new Map();
  for (const { context: c } of index.rows.filter((row) => row.relationship_type === "monitoring_dependency"))
    noMap(dependencies, c.host_id, () => []).push((byHost.get(c.dependency_host_id) || {}).name || c.dependency_host_id);
  for (const [kind, title] of [["service_object", "Service and addressless monitoring"], ["out_of_scope", "Out-of-scope monitoring"]]) {
    const rows = objects.filter((row) => row.context.reconciliation === kind);
    if (rows.length) html += noPanel(title, noTable(["Object", "Type", "Site", "Depends on"], rows.slice(0, 50).map(({ context: c }) =>
      [c.name || c.technical_name, noSentence(c.monitored_object_kind), c.site || "", (dependencies.get(c.host_id) || []).join(", ")].map(noEsc)), title));
  }
  if (loose.size) html += noPanel("Monitored interfaces without a port", noTable(["Device", "Interface in Zabbix"], [...loose].slice(0, 40).map(([key, names]) => [noEsc(index.label(key)),
    noEsc([...names].slice(0, 12).map(([name, c]) => (c.interface_label && c.interface_label !== name ? `${c.interface_label} (${name})` : name)).join(", ")) + (names.size > 12 ? ` and ${names.size - 12} more` : "")]), "Monitored interfaces without a port"),
    "VLANs, bridges and tunnels often have no matching port. For a physical port, add the device field \"Zabbix interfaces\" with a value such as eth0=port1.");
  return html;
}

const NO_CORELIGHT_STATE = { 0: ["bad", "Missing"], 1: ["good", "Fresh"], 2: ["warn", "Delayed"], 3: ["bad", "Conflicting"], 4: ["warn", "Inspection incomplete"] };

/** Corelight items in plain groups, so old or missing evidence is not read as a healthy zero. */
function noCorelightPanel(index, compact = false) {
  const hosts = new Map();
  const sensor = (row) => noMap(hosts, row.context.host_id || index.canon(row.local_device), () =>
    ({ key: index.canon(row.local_device), items: new Map(), capabilities: [], name: "" }));
  for (const row of index.rows) {
    const c = row.context;
    if (row.relationship_type === "monitoring_host" && (c.corelight_reported_capabilities || c.monitored_object_kind === "sensor")) {
      const host = sensor(row);
      host.capabilities = c.corelight_reported_capabilities || [];
      host.name = c.name || c.technical_name || "";
    } else if (row.relationship_type === "monitoring_metric" && String(c.key).startsWith("corelight.")) {
      sensor(row).items.set(c.key, row);
    }
  }
  return [...hosts].map(([id, { key, items, capabilities, name: sensorName }]) => {
    const get = (name) => items.get(name), value = (name) => { const row = get(name); return row ? row.context.value : null; };
    const current = (row) => row && row.freshness === "current" && row.classification === "confirmed" &&
      row.context.supported !== false && row.context.sample_state !== "unsupported";
    const ageLabel = (row) => row.context.supported === false || row.context.sample_state === "unsupported" ? "Unsupported"
      : row.context.sample_state === "pre_reboot" ? "Before the last restart" : row.freshness === "stale" ? "Stale" : "Unverified";
    const boot = value("corelight.boot.uptime_s"), warming = current(get("corelight.boot.uptime_s")) && boot != null && boot < 900;
    const cell = (name) => {
      const row = get(name);
      if (!row) return noMissing("Not collected");
      const c = row.context, state = c.sample_state;
      const text = c.exact_value != null ? c.exact_value : c.value != null ? noMeasure(c.value, c.units) : noSentence(c.status_value);
      if (c.value == null && text && !["fresh", "enabled", "listening"].includes(c.status_value) && current(row)) return noState("warn", noSampleState(c.status_value) || text);
      if (!text) return noState("warn", noSampleState(state) || "No value reported");
      return noEsc(text) + (current(row) ? "" : ` ${noState("warn", `Last known · ${ageLabel(row)}`)}`);
    };
    const timeCell = (name) => {
      const row = get(name), at = noEpochTime(value(name));
      return at ? noEsc(`${noEvidenceTime(at)}${current(row) ? "" : ` · last known · ${ageLabel(row)}`}`) : noMissing("Time unavailable");
    };
    const sources = [["zeek", "Zeek workers", "corelight.zeek_drop_percent"], ["loss", "Capture loss", "corelight.loss_percent"], ["peer_loss", "Highest worker capture loss", "corelight.peer_loss_percent"],
      ["suricata", "Suricata", "corelight.suricata_drop_percent"], ["bridge", "Suricata to Zeek bridge", "corelight.bridge_unmatched_percent"], ["reporter", "Reporter", null]]
      .filter(([name, , metric]) => get(`corelight.source.${name}.state`) || get(`corelight.publication.${name}.state`) ||
        get(`corelight.source.${name}.inspection`) || metric && get(metric)).map(([name, label, metric]) => {
        const row = get(`corelight.source.${name}.state`);
        const [kind, text] = current(row) ? NO_CORELIGHT_STATE[row.context.value] || ["warn", "No value reported"]
          : ["warn", row ? ageLabel(row) : "No value reported"];
        const early = text !== "Fresh" && warming;
        const epoch = (get(`corelight.source.${name}.boot_epoch`) || { context: {} }).context.status_value;
        const publication = get(`corelight.publication.${name}.state`), publish = publication && publication.context.status_value;
        const inspected = get(`corelight.source.${name}.inspection`);
        return [noEsc(label), noState(early ? "warn" : kind, early ? `${text}, sensor restarted recently` : text) +
          (epoch === "previous" ? ` ${noState("warn", "Previous boot")}` : ""),
          metric ? cell(metric) : noMissing("No loss figure"), timeCell(`corelight.source.${name}.event_at`),
          publish ? noState(!current(publication) ? "warn" : publish === "on_schedule" ? "good" : publish === "missed" ? "bad" : "off",
            `${noSentence(publish)}${current(publication) ? "" : ` · last known · ${ageLabel(publication)}`}`) : noMissing("Not collected"),
          timeCell(`corelight.publication.${name}.last_at`),
          inspected ? cell(`corelight.source.${name}.inspection`) : noMissing("Not collected"),
          cell(`corelight.source.${name}.publication_delay_s`)];
      });
    const processes = ["supervisor", "manager", "logger", "proxy", "worker", "zeek_other", "suricata"].filter((name) => get(`corelight.process.${name}.processes`)).map((name) =>
      [noEsc(noSentence(name.replace("zeek_other", "other Zeek"))), cell(`corelight.process.${name}.processes`), cell(`corelight.process.${name}.cpu_pct`), cell(`corelight.process.${name}.rss_b`)]);
    const receivers = ["utmstack", "humio"].filter((name) => get(`corelight.export.probe_state[${name}]`) || get(`corelight.export.last_received[${name}]`)).map((name) => {
      const state = get(`corelight.export.probe_state[${name}]`);
      return [noEsc({ utmstack: "UTMStack", humio: "LogScale (Humio)" }[name]), state ? cell(`corelight.export.probe_state[${name}]`) : noMissing("Receipt check not configured"), timeCell(`corelight.export.last_received[${name}]`), cell(`corelight.export.latency_s[${name}]`)];
    });
    const transport = ["utmstack", "humio"].filter((name) => get(`corelight.tcp.established[${name}]`)).map((name) => [noEsc(name),
      cell(`corelight.tcp.established[${name}]`), cell(`corelight.tcp.close_wait[${name}]`), cell(`corelight.tcp.close_wait_with_queue[${name}]`)]);
    const system = [["corelight.service.active", "Sensor service active"], ["corelight.boot.uptime_s", "Time since restart"],
      ["corelight.zeek_packet_lag_s", "Zeek worker lag"], ["corelight.pi.temperature", "Firmware temperature"],
      ["corelight.pi_throttle_now", "Firmware throttle active"], ["corelight.yara.broker_state", "YARA Broker state"],
      ["corelight.collector.execution_ms", "Collector runtime"], ["corelight.collector.limits", "Collector read limits"],
      ["corelight.collector.read_errors", "Collector read errors"], ["corelight.processes.state", "Process inspection"], ["corelight.system.kernel_state", "Kernel counters"], ["corelight.system.disk_state", "Disk counters"], ["corelight.tcp.state", "Export connections"], ["corelight.ntp.state", "Time synchronization"]]
      .map(([name, label]) => [noEsc(label), cell(name)]);
    const storageReady = get("corelight.storage.history_ready");
    const awaitingStorage = current(storageReady) && storageReady.context.value === 0;
    const storage = [...items].filter(([name]) => /storage|filesystem|disk/.test(name) && name !== "corelight.system.disk_state").slice(0, 8).map(([name, row]) => {
      let reading = cell(name);
      if (name === "corelight.storage.history_ready" && current(row)) {
        if (row.context.value === 1) reading = noState("good", "Ready");
        if (awaitingStorage) reading = noState("warn", "Collecting the first hour of samples");
      }
      if (name === "corelight.storage.growth" && awaitingStorage) reading = noState("warn", "Waiting for an hour of history");
      return [noEsc(row.context.name || name), reading];
    });
    const labels = ["Measurement status", "Latest figure", "Measurement time", "Archive cadence", "Last published", "Inspection", "Publication delay estimate"];
    const runtime = get("corelight.collector.execution_ms");
    const reporting = current(runtime) && runtime.context.value != null;
    const collector = reporting ? "Collector reporting" : runtime && runtime.context.value != null ? "Last known collector report" : "Collector availability unverified";
    const title = `Corelight sensor: ${sensorName || index.label(key)}`;
    const body =
      (capabilities.length ? `<p class="atlas-meta">Reported capabilities · ${noEsc(capabilities.map(noSentence).join(", "))}</p>` : "") +
      (warming ? `<p class="atlas-meta">The sensor restarted ${noEsc(noDuration(boot))} ago. Loss, process and storage figures need several samples after a restart.</p>` : "") +
      (compact && runtime ? `<p>${noEsc(`Collector report · ${noAtlasSource(runtime.source)} · ${noEvidenceTime(runtime.observed_at)}`)}</p>` : "") +
      (sources.length ? compact ? sources.map(([label, ...cells]) => `<details class="atlas-evidence-group" data-keep="${noEsc(JSON.stringify(["sensor-source", id, label]))}">
        <summary><b>${label}</b> ${cells[0]}</summary><dl>${labels.map((field, i) => `<div><dt>${field}</dt><dd>${cells[i]}</dd></div>`).join("")}</dl></details>`).join("")
        : noTable(["Source", "Measurement freshness", "Latest figure", "Newest event", "Archive publication", "Last published", "Inspection"], sources.map((row) => row.slice(0, -1)), "Corelight sources") : "") +
      (processes.length ? noTable(["Process", "Running", "CPU", "Memory"], processes, "Corelight processes") : '<p class="atlas-meta">Process details are unavailable for this sensor.</p>') +
      (transport.length ? noTable(["Destination", "Established", "CLOSE-WAIT", "CLOSE-WAIT with queued bytes"], transport, "Exporter transport") : "") +
      (receivers.length ? noTable(["Receiver", "Receipt check", "Last received", "Delay"], receivers, "Corelight receivers") : '<p class="atlas-meta">Receiver ingestion is unverified.</p>') +
      noTable(["System", "State"], system.concat(storage), "Corelight system");
    return compact ? `<details class="atlas-panel" data-keep="${noEsc(JSON.stringify(["sensor", id]))}">
      <summary><b>${noEsc(title)}</b> ${noState(reporting ? "good" : "off", collector)}</summary>${body}</details>` : noPanel(title, body);
  }).join("");
}

function noSwitchCounters(port) {
  const row = port.switchCounters, c = row ? row.context : port.iface;
  if (!c || !c.counters && !String(c.interface_id).startsWith("fortiswitch:")) return "";
  const setting = typeof c.configured_speed === "number" ? noSpeedText(c.configured_speed) : c.configured_speed;
  const parent = [c.fortilink_interface, c.vdom].filter(Boolean).join(" · ");
  const label = [c.interface_kind === "logical" ? "Logical interface counters" : "Interface counters",
    setting && `Configured ${setting}`, parent].filter(Boolean).join(" · ");
  const totals = Object.entries(c.counters || {});
  const readings = totals.length ? noTable(["Counter", "Total", "Rate", "Sampled"], totals.sort().map(([key, value]) => {
    const direction = key.startsWith("rx_") ? "Ingress" : "Egress";
    const observed = row || c;
    const rate = observed.freshness === "current" ? (c.counter_rates || {})[key] : null;
    const units = key.endsWith("_bytes") ? "bps" : "/s";
    const at = c.counter_observed_at ? c.counter_observed_at[key] : observed.observed_at;
    const freshness = observed.freshness === "current" && at === observed.observed_at ? "Current" : "Last known";
    return [noEsc(`${direction} ${noWords(key.slice(3))}`), noEsc(value),
      rate == null ? noMissing((c.counter_transitions || {})[key] ? noSentence(c.counter_transitions[key]) : "No rate") : noEsc(noMeasure(rate, units)),
      noEsc([noAtlasSource(observed.source), noAge(at), freshness].join(" · "))];
  }), label) : "";
  return readings ? `<details data-keep="${noEsc(c.interface_id || c.id || port.name)}:counters"><summary>${noEsc(label)}</summary>${readings}</details>`
    : `<div class="atlas-meta">${noEsc(label)} · Measurements unavailable</div>`;
}

/** Values of one device: problems, readings with their age, ports, and history on request. */
function noHealthInspector(index, node, device, history, hours) {
  if (!device) return '<p class="atlas-meta">No monitoring source reports this device.</p>';
  const unifi = device.controller && device.controller.context;
  let html = `<p class="atlas-meta">${noEsc([device.text, device.unsupported ? `${device.unsupported} items not supported by this host` : "", ...device.hosts.map((row) =>
    [row.context.name || row.context.technical_name, row.context.site || (row.context.device_sites || []).join(", "),
      row.context.mapping_basis === "manual" ? "manual mapping" : "identity match"].filter(Boolean).join(" · "))].filter(Boolean).join(" · "))}</p>`;
  const hostIds = new Set(device.hosts.map((row) => row.context.host_id));
  const dependencies = index.rows.filter((row) => row.relationship_type === "monitoring_dependency" && hostIds.has(row.context.host_id));
  if (dependencies.length) {
    const names = new Map(index.rows.filter((row) => row.relationship_type === "monitoring_host")
      .map(({ context: c }) => [c.host_id, c.name || c.technical_name]));
    html += noTable(["Monitoring object", "Depends on"], dependencies.slice(0, 30).map(({ context: c }) =>
      [names.get(c.host_id) || c.host_id, names.get(c.dependency_host_id) || c.dependency_host_id].map(noEsc)), "Service dependencies");
  }
  if (device.problems.length) html += `<h4>Problems</h4>` + noTable(["Severity", "Problem", "Since", ""], device.problems.slice().sort((a, b) => (b.context.severity || 0) - (a.context.severity || 0)).slice(0, 20).map((row) => {
    const c = row.context;
    return [noState(c.suppressed ? "warn" : c.severity >= 3 ? "bad" : "warn", NO_ZABBIX_SEVERITY[c.severity] || "Unclassified"), noEsc(c.name), noEsc(noAge(c.started_at)) + (c.acknowledged ? " · acknowledged" : "") + (c.suppressed ? " · suppressed" : "") + (c.administrative_disposition === "planned_replacement" ? " · replacement planned" : ""), noAtlasLink(c.url, "Open in Zabbix")];
  }), "Problems");
  const ask = (row, label = "History") => {
    const c = row.context;
    return c.item_id && c.supported !== false ? `<button type="button" data-history="${noEsc(c.item_id)}">${noEsc(label)}</button>` : "";
  };
  const plot = (rows, combined = []) => {
    const overlay = new Map(combined.map(([rx, tx]) => [rx, tx]));
    const hidden = new Set(overlay.values());
    return rows.filter((row) => history[row.context.item_id] && !hidden.has(row.context.item_id)).map((row) => {
    const saved = history[row.context.item_id];
    const other = overlay.get(row.context.item_id), tx = history[other];
    const ids = [row.context.item_id, other].filter(Boolean).join(",");
    return `<div class="atlas-history"><b>${noEsc(tx ? "Receive and transmit history" : row.context.name || row.context.key)}</b> ${noEsc(`last ${saved.hours} h`)}
      <button type="button" data-dismiss-history="${noEsc(ids)}" aria-label="Dismiss history chart">Dismiss</button>
      ${saved.loading ? " · loading" : saved.points && saved.points.length ? noAtlasTrend(saved.points, row.context.units, true, { ...saved, overlay: tx }) + (saved.averaged || tx && tx.averaged ? '<div class="atlas-meta">Plotted points are averages. Raw peaks use individual readings.</div>' : "")
      : `<div class="atlas-meta">${noEsc({ no_samples_in_window: "No samples in this period", method_not_allowed_by_role: "The Zabbix role does not allow history.get", item_not_collected: "Atlas no longer collects this item" }[saved.reason] || (saved.points && saved.points.length ? "Only one sample in this period" : `History is not available: ${noWords(saved.reason || "no data")}`))}</div>`}</div>`;
    }).join("");
  };
  const rows = device.metrics.filter((row) => !String(row.context.key).startsWith("corelight.")).sort((a, b) => noNatural(a.context.name, b.context.name));
  if (rows.length) html += `<h4>Device readings</h4>` + noTable(["Reading", "Value", "Source", "Sampled", ""], rows.slice(0, 40).map((row) => {
    const c = row.context;
    return [noEsc(c.name || c.key) + (row === device.cpuReading || row === device.memoryReading ? ' <span class="atlas-none">Graph summary</span>' : "")
      + (c.interface_resolution === "unresolved" ? ' <span class="atlas-none">Unresolved interface</span>' : ""),
      c.supported === false ? noState("warn", "Not supported") : c.value == null ? noMissing(noSampleState(c.sample_state || c.status_value) || "No value reported") :
        noEsc(c.exact_value ? [c.exact_value, c.units].filter(Boolean).join(" ") : noMeasure(c.value, c.units)),
      noEsc([noAtlasSource(row.source), c.sampling_interval_s ? `every ${noDuration(c.sampling_interval_s)}` : "interval unknown"].join(" · ")),
      (c.sample_at || row.observed_at ? noEsc(new Date(c.sample_at || row.observed_at).toLocaleString()) : noMissing("No sample")) + (row.freshness === "current" ? "" : " " + noState("warn", noSampleState(c.sample_state) || "Last known")), ask(row)];
  }), "Device readings") + plot(rows);
  if (unifi && (unifi.cpu_pct != null || unifi.memory_pct != null || unifi.uptime != null)) html += `<p class="atlas-meta">${noEsc([`UniFi · ${device.controller.freshness}`, unifi.cpu_pct == null || device.cpuReading ? "" : `CPU ${noMeasure(unifi.cpu_pct, "%")}`, unifi.memory_pct == null || device.memoryReading ? "" : `Memory ${noMeasure(unifi.memory_pct, "%")}`, unifi.uptime == null ? "" : `Up ${noDuration(unifi.uptime)}`, noAge(device.controller.observed_at)].filter(Boolean).join(" · "))}</p>`;
  const ports = [...device.ports.values()].sort((a, b) => noNatural(a.name, b.name));
  const table = (list, title) => {
    if (!list.length) return "";
    const cell = (reading) => reading ? `<span title="${noEsc(`${reading.source} · ${noAge(reading.observed)}`)}">${noEsc(noReadingText(reading))}</span>` : noMissing();
    const pair = (a, b) => !a && !b ? noMissing() : `${cell(a)} / ${cell(b)}`;
    const combined = [];
    return `<h4>${title}</h4>` + noTable(["Port", "Administrative state", "Operational state", "Link speed", "Receive / transmit", "Error rate in / out", "Discard rate in / out", "PoE", "Interface seen", "History"], list.slice(0, 64).map((p) => {
      const { speed, rx, tx, rx_errors, tx_errors, rx_discards, tx_discards, admin, operational } = p.readings;
      const metrics = ["in", "out"].map((direction) => p.metrics.find(({ context: c }) => {
        const match = noDirectionalMetric(c);
        return match && match[1] === direction && ["bps", "b/s"].includes(c.units) && c.supported !== false;
      })).filter(Boolean);
      const ids = metrics.map((row) => row.context.item_id);
      if (ids.length === 2 && ids.every((item) => history[item] && history[item].group === ids.join(",") && history[item].points && history[item].points.length)) combined.push(ids);
      const errors = p.metrics.filter(({ context: c }) => noDirectionalMetric(c) &&
        /\b(?:errors|discards|dropped)\b/.test(c.metric + " " + c.key) && !p.totals.some((row) => row.context.item_id === c.item_id));
      const alias = p.iface && p.iface.alias && p.iface.alias !== p.name ? `<br><span class="atlas-none">${noEsc(p.iface.alias)}</span>` : "";
      const configState = (p.iface && p.iface.admin_status) || (p.switchCounters && p.switchCounters.context.admin_status);
      const adminLabel = admin && admin.freshness === "current" ? { 1: "Up", 2: "Down", 3: "Testing" }[admin.value] : configState && noSentence(configState);
      const liveOper = operational && operational.freshness === "current";
      const operLabel = liveOper ?
        { 1: "Up", 2: "Down", 3: "Testing", 4: "Unknown", 5: "Dormant", 6: "Not present", 7: "Lower layer down" }[operational.value] :
        p.up == null ? "" : p.up ? "Up" : "Down";
      const totals = p.totals.length ? `<details data-keep="${noEsc(p.name)}:zabbix-counters"><summary>Zabbix interface counters</summary>` +
        noTable(["Counter", "Reading", "Sampled", "History"], p.totals.map((row) => {
          const c = row.context;
          return [noEsc(c.name || c.key), c.exact_value != null ? noEsc([c.exact_value, c.units].filter(Boolean).join(" ")) : c.value == null ? noMissing() : noEsc(noMeasure(c.value, c.units)),
            noEsc(`Zabbix · ${noAge(row.observed_at)} · ${noSentence(row.freshness)}`), ask(row)];
        }), "Zabbix interface counters") + "</details>" : "";
      return [noEsc(p.name) + alias + noSwitchCounters(p) + totals, adminLabel ? noEsc(adminLabel) : noMissing(),
        operLabel ? noState(operLabel === "Up" ? "good" : "off", operLabel + (p.stale && !liveOper ? " · last known" : "")) : noMissing(),
        cell(speed), pair(rx, tx),
        pair(rx_errors, tx_errors), pair(rx_discards, tx_discards),
        p.poe_watts != null ? noEsc(`${p.poe_watts} W`) : p.poe_enabled === false ? "Off" : noMissing(), noEsc(p.observed ? `${noAge(p.observed)}, ${p.source || "source not reported"}` : "Time not reported") + (p.stale ? " " + noState("warn", "Stale") : ""),
        metrics.map((metric) => ask(metric, noDirectionalMetric(metric.context)[1] === "in" ? "RX history" : "TX history")).join(" ")
        + (ids.length === 2 ? ` <button type="button" data-history="${noEsc(ids.join(","))}">Combined RX/TX</button>` : "")
        + errors.map((metric) => ask(metric, `${metric.context.metric.includes(".in.") ? "RX" : "TX"} ${metric.context.metric.split(".").pop()} history`)).join(" ")];
    }), title) + plot(list.flatMap((p) => p.metrics), combined);
  };
  const internal = ports.filter((p) => !p.physical && /^(?:internal|cpu)(?:[-_.]?\d+)?$/i.test(p.name));
  const physical = ports.filter((p) => p.physical), logical = ports.filter((p) => !p.physical && !internal.includes(p));
  html += table(physical, "Physical ports");
  if (internal.length) html += `<details data-keep="internal-interfaces"><summary>Internal interfaces (${internal.length})</summary>${table(internal, "Internal interfaces")}</details>`;
  if (logical.length) html += `<details data-keep="logical-ports"><summary>${logical.length} logical interface${logical.length === 1 ? "" : "s"}</summary>${table(logical, "Logical interfaces")}</details>`;
  if (html.includes("data-history")) html = `<label class="atlas-hours">History period <select data-hours>${[1, 6, 24].map((h) => `<option value="${h}"${h === hours ? " selected" : ""}>${h} h</option>`).join("")}</select></label>` + html;
  return html;
}

function noDetectionFacts(c) {
  const end = (side) => [c[`${side}_host`], c[`${side}_ip`] && `${c[`${side}_ip`]}${c[`${side}_port`] ? `:${c[`${side}_port`]}` : ""}`].filter(Boolean).join(" · ");
  return [["Source", end("source") || "Not reported"], ["Destination", end("destination") || "Not reported"], ["Protocol", c.protocol || "Not reported"],
    ["Direction", c.direction ? `${noSentence(c.direction)}${c.direction_basis === "address_scope" ? " (from the addresses)" : ""}` : "Not reported"],
    ["First seen", c.first_seen ? new Date(c.first_seen).toLocaleString() : "Not reported"], ["Last seen", c.last_seen ? new Date(c.last_seen).toLocaleString() : "Not reported"],
    ["Alert status", c.workflow_status], ["Normalized severity", c.severity_label], ["Original alert severity", c.original_severity],
    ["Original event severity", c.event_severity], ["Rule title", c.rule_title], ["Subject", c.subject], ["Event message", c.event_message],
    ["Signature", c.signature], ["Protocol", c.protocol], ["Service", c.service], ["Action", c.action], ["Action result", c.action_result],
    ["Authentication result", c.authentication_result], ["Normalized authentication result", c.normalized_authentication_result],
    ["Reported direction", c.reported_direction], ["Session ID", c.session_id], ["Flow ID", c.flow_id],
    ["Traffic disposition", c.disposition], ["Normalized disposition", c.normalized_disposition],
    ["Event time", c.event_at ? new Date(c.event_at).toLocaleString() : null],
    ["Reported by", c.reported_by || (c.providers || []).join(", ")]].map(([label, value]) => [label, value == null ? "Not reported" : value]);
}

const noDetectionId = (c) => `detection:${c.provider}:${c.record_id}`;
const noUnattributedNat = (c, side) => !c[`${side}_node`] && (c[`${side}_nat_boundary`] ||
  c[`${side}_match`] === "Unresolved attribution at the NAT boundary");
function noDetectionMatches(index, filters, c) {
  return (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean).every((term) =>
    [c.name, c.reason, c.source_ip, c.destination_ip, c.source_host, c.destination_host, c.source_port, c.destination_port, c.protocol, index.label(c.source_node), index.label(c.destination_node)].join(" ").toLowerCase().includes(term));
}

function noSecurityGraph(index, filters) {
  const nodes = new Map(), edges = new Map();
  const rows = index.rows.filter((row) => row.relationship_type === "security_detection" && row.context.active
    && row.context.event_role !== "administrative_change"
    && noDetectionMatches(index, filters, row.context))
    .sort((a, b) => b.context.severity_rank - a.context.severity_rank || String(b.observed_at).localeCompare(String(a.observed_at)));
  const endpoint = (c, side) => {
    const mapped = c[`${side}_node`], ip = c[`${side}_ip`], scope = c[`${side}_scope`];
    const nat = noUnattributedNat(c, side);
    const key = mapped ? index.canon(mapped) : ip && !nat ? `ip:${ip}` : `${noDetectionId(c)}:${side}`;
    return noMap(nodes, key, () => mapped ? noGraphNode(index, mapped, { lines: [ip || index.address(mapped)].filter(Boolean) })
      : noGraphNode(index, key, { label: (nat && ip) || c[`${side}_host`] || ip || "Unreported endpoint",
        role: nat ? "NAT attribution unresolved" : scope === "external" ? "External endpoint" : "Unresolved endpoint",
        external: scope === "external", unresolved: nat || scope !== "external" }));
  };
  for (const row of rows.slice(0, 30)) {
    const c = row.context;
    if (!(c.source_ip || c.source_node || c.source_mac)) continue;
    const from = endpoint(c, "source");
    if (c.direction === "host_local") {
      from.lines = [...new Set([...from.lines, "Host-local execution"])];
      from.records = [...(from.records || []), noAtlasEvidenceKey(row)];
      continue;
    }
    if (!(c.destination_ip || c.destination_node || c.destination_mac)) continue;
    const to = endpoint(c, "destination");
    const protocol = c.protocol || "Protocol unknown", service = c.service || (c.destination_port ? `${protocol} ${c.destination_port}` : protocol);
    const key = JSON.stringify([from.key, to.key, service]);
    const edge = noMap(edges, key, () => ({ from, to, p: noGraphPort(from, protocol, { used: true, side: "right" }),
      q: noGraphPort(to, service, { used: true, side: "left" }), directional: true, kind: "security_detection",
      classification: "confirmed", stale: true, observations: [], passed: [] }));
    edge.observations.push(row);
    edge.stale = edge.stale && row.freshness !== "current";
    edge.load = c.severity_rank >= 3 || edge.load === "high" ? "high" : "mid";
  }
  return { view: "security", nodes: [...nodes.values()], edges: [...edges.values()], truncated: rows.length > 30 };
}

/** A missing protection, what to do about it, why it matters and how urgent it is (3 now, 2 soon, 1 later). */
const NO_PROTECTIONS = [
  ["antivirus", /defender|real-time protection|antivirus.*(?:off|disabled|not running)/i, 3, "Turn on Defender real-time protection", "Nothing stops malware as it arrives"],
  ["updates", /security kb|security updates?|windows updates/i, 3, "Install the Windows security updates", "Known holes stay open"],
  ["firewall", /firewall \[/i, 3, "Turn Windows Firewall back on", "Other devices on the network can reach it freely"],
  ["license", /licen[cs]e status|subscription/i, 2, "Renew the FortiGuard services", "Attack signatures and web filtering stop updating"],
  ["signatures", /signature/i, 2, "Update the attack signatures", "New attacks aren't recognized"],
  ["firmware", /firmware/i, 2, "Install the newer firmware", "Fixed holes stay open"],
  ["dns", /dns replies/i, 2, "Find out why its DNS replies aren't recognized", "Pi-hole couldn't tell what the answer was"],
  ["encryption", /bitlocker/i, 1, "Turn on BitLocker", "Anyone holding the disk can read it"],
  ["boot", /secureboot|secure boot/i, 1, "Turn on Secure Boot", "Malware can start before Windows"],
  ["dnssec", /dnssec/i, 1, "Turn on DNSSEC", "Forged DNS answers aren't noticed"],
  ["tpm", /\btpm\b/i, 1, "Add or turn on a TPM", "BitLocker and Secure Boot work best with one"],
];
const NO_URGENCY = { 3: ["bad", "Fix now"], 2: ["warn", "Fix soon"], 1: ["off", "When you can"], 0: ["off", "Known"] };

/** A FortiGuard add-on nobody bought is not a missing protection. The services a firewall needs still are. */
const noUnboughtService = (name) => /license status is (?:pending|not licensed)/i.test(name || "") && !/\[(?:antivirus|ips|web filtering|appctrl|antispam|botnet[^\]]*|malicious urls|outbreak prevention)\]/i.test(name);

/** One entry per device with everything missing on it, the most urgent first. */
function noProtectionGaps(index, matches) {
  const devices = new Map();
  for (const row of index.rows) {
    const c = row.context;
    if (row.relationship_type !== "monitoring_problem" || c.category !== "security_control" || noUnboughtService(c.name)) continue;
    const key = index.canon(row.local_device), known = NO_PROTECTIONS.find(([, pattern]) => pattern.test(c.name || ""));
    const [topic, , rank, action, why] = known || [`other:${c.name}`, null, 1, c.name || "Unnamed warning", ""];
    // Someone silenced it in Zabbix, so it is known, but it is still missing.
    const silenced = !!c.suppressed, item = noMap(noMap(devices, key, () => ({ key, gaps: new Map() })).gaps, `${topic}:${silenced}`, () => ({ topic, action, why, silenced, rank: silenced ? 0 : rank, names: [], since: null }));
    if (!item.names.includes(c.name)) item.names.push(c.name);
    if (c.started_at && (!item.since || c.started_at < item.since)) item.since = c.started_at;
  }
  return [...devices.values()].map((device) => {
    const gaps = [...device.gaps.values()].sort((a, b) => b.rank - a.rank);
    return { ...device, gaps, rank: gaps[0].rank, since: gaps.map((gap) => gap.since).filter(Boolean).sort()[0] };
  }).filter((device) => matches(device.key, device.gaps.flatMap((gap) => [gap.action, ...gap.names]).join(" ")))
    .sort((a, b) => b.rank - a.rank || b.gaps.filter((gap) => gap.rank === b.rank).length - a.gaps.filter((gap) => gap.rank === a.rank).length
      || b.gaps.length - a.gaps.length || noNatural(index.label(a.key), index.label(b.key)));
}

/** What the firewall lets the internet start a connection to, from its rules and port forwards. */
function noInternetExposure(index) {
  const open = [];
  for (const firewall of noNetworks(index)) {
    const covers = (names, network) => (names || []).some((name) => name === "any" || name === network.iface || network.zone && name === network.zone);
    const place = new Map(firewall.networks.flatMap((network) => network.devices.map((device) => [device.ip, device])));
    const inside = firewall.networks.filter((network) => network.kind !== "internet");
    for (const wan of firewall.networks.filter((network) => network.kind === "internet")) {
      const config = index.rows.find((row) => row.relationship_type === "interface_configuration" && String(row.source).startsWith("fortigate_") && row.local_interface === wan.iface
        && index.canon(row.local_device) === firewall.device && (row.context.vdom || "") === firewall.vdom);
      const address = config && (noCidr(config.context.address) ? String(config.context.address).split("/")[0] : null);
      const admin = config && config.context.admin_access || [];
      if (admin.length) open.push({ key: firewall.device, address, name: `${index.label(firewall.device)} itself`, what: `Management by ${admin.map((item) => item.toUpperCase()).join(", ")}`, ports: null, who: ["warn", "Trusted hosts not read"], rule: `Interface ${wan.iface}`, own: true });
      const denied = [];
      for (const rule of firewall.rules) {
        if (!covers(rule.source_interfaces, wan)) continue;
        if (rule.policy_action === "deny") { denied.push(rule); continue; }
        const limits = rule.policy_limits, services = rule.policy_services || [];
        const who = limits == null ? ["warn", "Limits not read"] : limits.includes("source") ? ["warn", "Listed addresses only"] : limits.includes("users") ? ["warn", "Signed-in users"] : ["bad", "Anyone"];
        const targets = inside.filter((network) => covers(rule.destination_interfaces, network)).map((network) => network.name);
        const first = denied.filter((item) => (item.destination_interfaces || []).some((name) => name === "any" || (rule.destination_interfaces || []).includes(name)));
        const base = { who, address, rule: rule.name || `Rule ${rule.policy_id}`, blocked: first.map((item) => (item.policy_services || []).join(", ") || item.name || `rule ${item.policy_id}`) };
        if (rule.forwards == null) { open.push({ ...base, key: null, name: `Something in ${targets.join(", ") || "an unknown network"}`, what: "The port forwards weren't read", ports: null, unread: true }); continue; }
        for (const forward of rule.forwards) for (const range of forward.addresses.length ? forward.addresses : [null]) {
          if (forward.interface && forward.interface !== "any" && forward.interface !== wan.iface) continue;
          const ip = String(range || "").split("-")[0], device = place.get(ip);
          const port = forward.external_port && [String(forward.protocol || "").toUpperCase(), forward.external_port].filter(Boolean).join(" ");
          open.push({ ...base, key: device && device.key, ip, name: device ? device.label : ip || "Unknown device", decoy: /honey|t-?pot|decoy/i.test([rule.name, device && device.label, ...first.map((item) => item.name)].join(" ")),
            what: port ? `${port}${forward.port && forward.port !== forward.external_port ? ` to port ${forward.port}` : ""}` : services.length ? services.join(", ") : "Every port",
            ports: forward.external_port ? forward.external_port.split(/[\s,]+/).map((part) => part.split("-").map(Number)) : null, whole: !port && !services.length });
        }
      }
    }
  }
  return open;
}

/** Alerts that say the same thing about the same device, as one entry. */
function noDetectionGroups(index, rows) {
  const groups = new Map(), home = new Map();
  for (const firewall of noNetworks(index)) for (const network of firewall.networks) for (const device of network.devices) home.set(device.ip, device);
  const ours = (c, side) => !!c[`${side}_node`] || c[`${side}_scope`] === "internal" || !!noUnattributedNat(c, side) || !!c[`${side}_address_owner`];
  const party = (c, side) => {
    const ip = c[`${side}_ip`], nat = noUnattributedNat(c, side) && (c[`${side}_nat_boundary`] || c[`${side}_address_owner`]), device = !nat && home.get(ip);
    return c[`${side}_node`] ? { key: index.canon(c[`${side}_node`]), name: index.label(c[`${side}_node`]) } : nat ? { key: `nat:${nat}`, name: `Internet address of ${index.label(nat)}` }
      : device ? { key: device.key, name: device.label } : { key: ip || c[`${side}_host`] || "unknown", name: c[`${side}_host`] || ip || "Unreported endpoint" };
  };
  for (const row of rows) {
    const c = row.context, from = ours(c, "source"), to = ours(c, "destination"), inbound = to && !from;
    const self = party(c, inbound || !from && !c.source_ip ? "destination" : "source"), other = inbound ? "source" : "destination";
    const group = noMap(groups, JSON.stringify([self.key, c.name, inbound, !!c.active]), () => ({ self, name: c.name, inbound, active: !!c.active, listed: false, rank: 0, severity: "", rows: 0, recent: 0, denied: 0, peers: new Map(), ports: new Map(), signatures: new Set(), first: null, last: null }));
    const at = c.last_seen || c.event_at || c.started_at || row.observed_at, peer = c[`${other}_ip`] || c[`${other}_host`];
    group.rows += 1;
    group.listed = group.listed || row.freshness === "current";
    if (at && Date.now() - Date.parse(at) < 864e5) group.recent += 1;
    if (c.action_result === "denied") group.denied += 1;
    // Some alert rules put the matched signature in the action.
    if (c.signature || /\S \S/.test(c.action || "")) group.signatures.add(c.signature || c.action);
    if (peer) group.peers.set(peer, c[`${other}_node`] ? index.label(c[`${other}_node`]) : (home.get(peer) || {}).label || c[`${other}_host`] || peer);
    if (c.destination_port) group.ports.set(c.destination_port, (group.ports.get(c.destination_port) || 0) + 1);
    if ((c.severity_rank || 0) >= group.rank) { group.rank = c.severity_rank || 0; group.severity = c.severity_label; }
    if (at && (!group.first || at < group.first)) group.first = at;
    if (at && (!group.last || at > group.last)) group.last = at;
  }
  return [...groups.values()].sort((a, b) => b.rank - a.rank || b.rows - a.rows || String(b.last || "").localeCompare(String(a.last || "")));
}

function noSecurityPanels(index, filters, traces, collections, pathSelection = {}, openDetections = new Set()) {
  const every = index.rows.filter((row) => row.relationship_type === "security_detection"), found = every.filter((row) => noDetectionMatches(index, filters, row.context));
  const administrative = found.filter((row) => row.context.event_role === "administrative_change");
  const active = found.filter((row) => row.context.active && row.context.event_role !== "administrative_change"),
    closed = found.filter((row) => !row.context.active && row.context.event_role !== "administrative_change");
  const peers = new Map(), idFor = noDetectionId;
  const endpoint = (c, side) => c[`${side}_node`] ? index.canon(c[`${side}_node`]) :
    noUnattributedNat(c, side) ? null : c[`${side}_ip`];
  const label = (c, side) => c[`${side}_node`] ? index.label(c[`${side}_node`]) : c[`${side}_host`] || c[`${side}_ip`] || "Unreported endpoint";
  for (const { context: c } of every) {
    if (c.event_role === "administrative_change" || c.direction === "host_local") continue;
    const a = endpoint(c, "source"), b = endpoint(c, "destination");
    if (a && b && a !== b) { noMap(peers, a, () => []).push(c); noMap(peers, b, () => []).push(c); }
  }
  const person = (c, side) => {
    const ip = c[`${side}_ip`], node = c[`${side}_node`], port = c[`${side}_port`], basis = c[`${side}_match`];
    const owner = c[`${side}_address_owner`], boundary = c[`${side}_nat_boundary`], original = c[`${side}_original_ip`];
    const facts = [owner && index.canon(owner) !== index.canon(node) && `Address owner ${index.label(owner)}`,
      boundary && `NAT boundary ${index.label(boundary)}`,
      original && [`Original endpoint ${original}`, c[`${side}_original_port`] && `port ${c[`${side}_original_port`]}`].filter(Boolean).join(" · ")].filter(Boolean);
    return `<div class="atlas-end"><span class="atlas-none">${side === "source" ? "Source" : "Destination"}</span><b>${noEsc(node ? index.label(node) : c[`${side}_host`] || ip || "Not reported")}</b>
      <span>${noEsc(ip ? `Observed ${ip}${port ? ` · port ${port}` : ""}` : "")}</span><span class="atlas-none">${noEsc([basis || (!node && ip ? c[`${side}_scope`] === "external" ? "External endpoint" : "Not on the map" : ""), ...facts].filter(Boolean).join(" · "))}</span></div>`;
  };
  const card = (row) => {
    const c = row.context, id = idFor(c), related = new Map();
    const from = endpoint(c, "source"), to = endpoint(c, "destination");
    const forwarding = c.direction !== "host_local" && c.event_role !== "administrative_change";
    const own = new Set([endpoint(c, "source"), endpoint(c, "destination")]);
    for (const key of own) for (const peer of peers.get(key) || []) {
      if (!forwarding) continue;
      const peerSide = endpoint(peer, "source") === key ? "destination" : "source";
      if (!own.has(endpoint(peer, peerSide))) {
        const flow = JSON.stringify([endpoint(peer, "source"), endpoint(peer, "destination"), peer.direction, peer.protocol, peer.service, peer.destination_port]);
        const item = noMap(related, flow, () => ({ name: label(peer, peerSide), ref: peer, reports: new Set(), times: [], providers: new Set() }));
        if (!item.reports.has(idFor(peer))) item.times.push(peer.event_at || peer.started_at);
        item.reports.add(idFor(peer));
        for (const provider of peer.providers || [peer.provider]) item.providers.add(provider);
      }
    }
    const admin = ["source", "destination"].flatMap((side) => Object.entries(c[`${side}_admin_context`] || {})
      .map(([key, value]) => [noSentence(side), key, value].map(noEsc)));
    return `<details class="atlas-threat rank-${c.severity_rank || 0}${c.active ? "" : " closed"}" data-detection-card="${noEsc(id)}"${openDetections.has(id) ? " open" : ""}>
      <summary>${noState(c.severity_rank >= 3 ? "bad" : "warn", noSentence(c.severity_label || "Severity not reported"))} ${noEsc(c.name)}</summary>
      ${c.reason && c.reason !== c.name ? `<details data-keep="${noEsc(id)}:description"><summary>Description</summary><p>${noEsc(c.reason)}</p></details>` : ""}
      <div class="atlas-flow">${person(c, "source")}${c.direction === "host_local" ? '<span>Host-local execution</span>'
        : `<div class="atlas-arrow"><span>${noEsc([c.protocol || "Protocol unknown", c.direction || "Direction unknown"].join(" · "))}</span><i></i><span class="atlas-none">Observed by the detection source</span></div>${person(c, "destination")}`}</div>
      <dl>${noDetectionFacts(c).slice(4).map(([k, v]) => `<div><dt>${noEsc(k)}</dt><dd>${noEsc(v)}</dd></div>`).join("")}</dl>
      ${row.freshness === "stale" ? `<p>${noState("warn", "Last known. It wasn't in the latest read")}</p>` : ""}
      ${related.size ? `<details data-keep="${noEsc(id)}:related"><summary>Other detections at these endpoints (${related.size})</summary>
      ${noTable(["Peer", "Direction", "Most recent", "Protocol", "Service", "Detections", "Source"], [...related.values()].slice(0, 12).map(({ name, ref, times, reports, providers }) => {
        const last = times.filter(Boolean).sort().pop();
        return [name, ref.direction || "Unknown", last ? new Date(last).toLocaleString() : "Unknown", ref.protocol || "Unknown",
          ref.service || ref.destination_port || "Unknown", reports.size, [...providers].join(", ")].map(noEsc);
      }), "Endpoint context")}</details>` : ""}
      ${admin.length ? noPanel("Administrative context", noTable(["Endpoint", "Field", "Recorded value"], admin, "Administrative context"), "Operator-provided asset context. Process attribution and authorization of this event are unverified.") : ""}
      ${c.report_count > 1 ? `<details data-keep="${noEsc(id)}:reports"><summary>${c.report_count} reports of this detection</summary>${noTable(["Source", "Detection", "Severity", "Time"], c.reports.map((r) => [noEsc({ utmstack: "UTMStack", zabbix: "Zabbix" }[r.provider] || r.provider), noEsc(r.name), noEsc(noSentence(r.severity_label)), noEsc(r.started_at ? new Date(r.started_at).toLocaleString() : "Not reported") + noAtlasLink(r.url, "Open")]), "Reports")}</details>` : ""}
      ${forwarding && from && to && (c.source_node || c.destination_node) ? `<button type="button" data-trace="${noEsc(id)}" data-from="${noEsc(from)}" data-to="${noEsc(to)}" aria-expanded="${!!traces[id]}">${traces[id] ? "Hide candidate paths" : "Show a possible network path"}</button>` : ""}${noAtlasLink(c.url, "Open in Zabbix")}
      ${forwarding && (!from || !to) ? `<p class="atlas-meta">Candidate forwarding path unavailable. ${["source", "destination"].some((side) => noUnattributedNat(c, side))
        ? "NAT attribution is unresolved for this event." : "Endpoint attribution or flow evidence is incomplete."}</p>` : ""}
      ${noTraceResult(index, traces[id], id, pathSelection[id])}</details>`;
  };
  const terms = (filters.query || "").toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (key, text) => terms.every((term) => [key, key && index.label(key), key && index.address(key), text].join(" ").toLowerCase().includes(term));
  const gaps = noProtectionGaps(index, matches), unknown = gaps.filter((device) => device.rank === 0), needed = gaps.filter((device) => device.rank > 0);
  const exposed = noInternetExposure(index).filter((item) => matches(item.key, [item.name, item.ip, item.what, item.rule].join(" ")));
  const device = (key, name) => index.states.has(key) ? `<button type="button" data-atlas-node="${noEsc(key)}">${noEsc(name || index.label(key))}</button>` : `<b>${noEsc(name || index.label(key))}</b>`;
  const plural = (count, one, many) => `${count.toLocaleString()} ${count === 1 ? one : many || `${one}s`}`;
  const gapRows = gaps.map((item) => {
    const [first, ...rest] = item.gaps, count = first.names.length > 1 ? ` (${first.names.length} warnings)` : "";
    return [device(item.key), `${noEsc(first.action + count)}${first.why ? `<br>${noMissing(first.why)}` : ""}<details data-keep="${noEsc(`security:${item.key}`)}"><summary>${rest.length ? `${rest.length} more` : "Details"}</summary><ul>${
      item.gaps.map((gap) => `<li>${noEsc(gap.action)}${gap.silenced ? ` ${noMissing("silenced in Zabbix")}` : ""}<ul>${gap.names.map((name) => `<li>${noMissing(String(name || "Unnamed warning").replace(/^FortiGate: Service \[(.+?)\]: License status is ([\w ]+?)(?: \(\d+\))?$/, "$1: $2"))}</li>`).join("")}</ul></li>`).join("")}</ul></details>`,
      noState(...NO_URGENCY[item.rank]), item.since ? noEsc(noAge(item.since)) : noMissing()];
  });
  const groupTable = (groups, name) => noTable(["Device", "What happened", "State", "Last 24 h", "Last seen"], groups.slice(0, 40).map((group) => {
    const peers = [...group.peers.values()], ports = [...group.ports].sort((a, b) => b[1] - a[1]).map(([port]) => port);
    const facts = [group.signatures.size && [...group.signatures].slice(0, 2).join("; "), peers.length && `${group.inbound ? "From" : "To"} ${peers.length > 2 ? plural(peers.length, "address", "addresses") : peers.join(", ")}`,
      ports.length && `${ports.length > 5 ? "mostly ports" : ports.length > 1 ? "ports" : "port"} ${ports.slice(0, 5).join(", ")}`, group.rows > 1 && plural(group.rows, "alert"), group.denied && (group.denied === group.rows ? "blocked" : `${group.denied} blocked`)].filter(Boolean);
    return [device(group.self.key, group.self.name), `${noEsc(group.name)}<br>${noMissing(facts.join(" · "))}`,
      group.active ? noState(group.listed && group.rank >= 3 ? "bad" : group.listed && group.rank === 2 ? "warn" : "off", `${group.listed ? "Open" : "Was open"} · ${noSentence(group.severity || "unrated")}`) : noState("off", "Closed"),
      String(group.recent), group.last ? noEsc(noAge(group.last)) : noMissing()];
  }), name);
  const openGroups = noDetectionGroups(index, active).sort((a, b) => Number(b.listed) - Number(a.listed)), listed = active.filter((row) => row.freshness === "current").length, closedGroups = noDetectionGroups(index, closed);
  const attacks = (item) => {
    const seen = found.filter(({ context: c }) => (item.address && c.destination_ip === item.address || item.ip && c.destination_ip === item.ip) && c.event_role !== "administrative_change"
      && (!item.ports || item.ports.some(([low, high]) => Number(c.destination_port) >= low && Number(c.destination_port) <= (high || low))));
    return seen.length ? noEsc(`${plural(seen.length, "alert")} from ${plural(new Set(seen.map((row) => row.context.source_ip)).size, "address", "addresses")}`) : noMissing("None seen");
  };
  const unbought = new Set(index.rows.filter((row) => row.relationship_type === "monitoring_problem" && row.context.category === "security_control" && noUnboughtService(row.context.name))
    .map((row) => JSON.stringify([index.canon(row.local_device), row.context.name]))).size;
  const readable = noNetworks(index).some((firewall) => firewall.readable);
  const now = needed.filter((item) => item.rank === 3).length, anyone = exposed.filter((item) => item.who[0] === "bad" && !item.decoy).length;
  let html = `<p class="atlas-meta atlas-verdict">${[noState(now ? "bad" : needed.length ? "warn" : "off", now ? `${plural(now, "device")} to fix now` : needed.length ? "Nothing urgent to fix" : "No missing protection reported"),
    noState(listed ? openGroups[0].rank >= 3 ? "bad" : "warn" : "off", listed ? plural(listed, "open alert") : active.length ? "No open alert in the latest read" : "No open alerts"),
    active.length > listed && noState("off", `${(active.length - listed).toLocaleString()} open when last read`),
    noState(anyone ? "bad" : exposed.length ? "warn" : "off", anyone ? `${plural(anyone, "way in", "ways in")} open to the whole internet` : exposed.length ? `${plural(exposed.length, "way in", "ways in")} from the internet` : readable ? "No way in from the internet found" : "Firewall rules not read")].filter(Boolean).join(" ")}</p>`;
  html += noPanel("Fix first", gaps.length ? noTable(["Device", "What to fix", "Urgency", "Since"], gapRows, "Fix first") : `<p>${terms.length ? "No missing protection matches your search." : "No missing protection was reported."}</p>`,
    `Zabbix finds these. A device without a check isn't listed, which doesn't mean it is protected.${unknown.length ? " Known: someone silenced the warning in Zabbix, and the protection is still missing." : ""}${unbought ? ` ${plural(unbought, "FortiGuard add-on")} not licensed or pending ${unbought === 1 ? "isn't" : "aren't"} counted.` : ""}`);
  html += active.length ? noPanel("Open alerts", groupTable(openGroups, "Open alerts") + `<details data-keep="open-detections"${openDetections.size ? " open" : ""}><summary>Each open alert (${active.length})</summary><div class="atlas-threats">${active.slice(0, 60).map(card).join("")}</div>`
    + (active.length > 60 ? `<p class="atlas-meta">${active.length - 60} more. Search to narrow the list.</p>` : "") + "</details>", `The same alert about the same device shares a line.${active.length > listed ? " Was open: too old for the latest read, so it may be closed in UTMStack by now." : ""}`)
    : `<section class="atlas-panel quiet"><h3>${every.length && !found.length ? "No detection matches your search" : "No active security detections"}</h3></section>`;
  if (exposed.length || readable) html += noPanel("Open to the internet", exposed.length ? noTable(["Device", "What can be reached", "By whom", "Attacks seen", "Firewall rule"], exposed.map((item) => [
    (item.key ? device(item.key, item.name) : `<b>${noEsc(item.name)}</b>`) + (item.decoy ? `<br>${noMissing("A honeypot, going by the names used")}` : ""),
    noEsc(item.what) + (item.blocked && item.blocked.length ? `<br>${noMissing(`A rule above it blocks ${item.blocked.join("; ")}`)}` : ""), noState(item.decoy && item.who[0] === "bad" ? "warn" : item.who[0], item.who[1]), item.own ? "—" : attacks(item), noEsc(item.rule)]), "Open to the internet")
    : "<p>No firewall rule lets the internet start a connection to a device.</p>", "Read from the firewall's rules and port forwards. Nothing was tested from outside, and VPN sign-in isn't listed.");
  if (closed.length) html += `<details class="atlas-panel" data-keep="closed"><summary>Historical and closed detections (${closed.length})</summary>${groupTable(closedGroups, "Closed alerts")}<details data-keep="closed-detections"><summary>Each closed alert${closed.length > 120 ? " (latest 120)" : ""}</summary>${closed.slice(0, 120).map(card).join("")}</details></details>`;
  if (administrative.length) html += `<details class="atlas-panel" data-keep="administrative"><summary>Administrative configuration changes (${administrative.length})</summary>${administrative.slice(0, 60).map(card).join("")}</details>`;
  const source = (name, label, absent) => {
    const result = collections.get(name);
    const coverage = result && result.adapter ? [result.adapter, `${result.unique_alerts} unique alerts in ${result.pages} pages`,
      result.reported_total == null ? "Total unavailable" : `Server reported ${result.reported_total}`,
      result.window_start && result.window_end && `${new Date(result.window_start).toLocaleString()} – ${new Date(result.window_end).toLocaleString()}`].filter(Boolean) : [];
    return [noEsc(label), !result ? noState("off", absent) : result.status === "success" ? noState("good", "Connected") : noState(result.status === "failed" ? "bad" : "warn", noSentence(result.status)),
      noEsc([...coverage, ...(result ? noAtlasCollectionMessage(name, result).split(" · ").slice(1) : [])].join(" · ")), result && result.last_success_at ? noEsc(noAge(result.last_success_at)) : noMissing("Never")];
  };
  const outputs = noCaptureStates(index), covered = outputs.filter((r) => noTapReceipt(r).kind === "good").length;
  html += `<details class="atlas-panel" data-keep="security-coverage"${terms.length || [...collections].some(([name, result]) => name === "utmstack_alerts" && result.status !== "success") || !collections.has("utmstack_alerts") ? " open" : ""}><summary>Where alerts come from</summary>` + noTable(["Source", "State", "Details", "Last read"], [source("utmstack_alerts", "UTMStack top-level alerts (24 h, up to 500)", "Not configured"), source("zabbix_problems", "Zabbix events tagged as detections", "Not configured")], "Detection sources") +
    (outputs.length ? `<p class="atlas-meta">${noEsc(`${covered} of ${outputs.filter((r) => r.copies.length && r.cables.length).length} connected capture outputs receive traffic now. See TAP/Monitoring for the details.`)}</p>` : ""),
    "</details>";
  return html;
}

const NO_PATH_GAPS = {
  forwarding_policy_unverified: "Firewall policy is not checked", protocol_adjacency_without_cable_verification: "A link is reported by LLDP, not verified by hand",
  wan_gateway_identity_unverified: "The verified WAN cables reach a peer whose advertised gateway address is unverified",
  controller_uplink_without_cable_verification: "An uplink is reported by the controller, not verified by hand", intermediate_hops_unverified: "There can be more devices in between",
  conflicting_evidence: "Some evidence conflicts", stale_or_unknown_observation: "Some evidence is old", remaining_route_hops_unknown: "The route continues outside the known network",
  vlan_coverage_incomplete: "Some links do not report their VLANs",
  interface_membership_unresolved: "An interface membership is unresolved", interface_evidence_incomplete: "Some ingress or egress interfaces are unknown",
  internal_endpoint_unresolved: "An internal address lacks a mapped endpoint",
  external_ingress_unverified: "The external ingress segment is inferred from WAN evidence",
};

function noTraceResult(index, trace, id = "manual", choice = 0) {
  if (!trace) return "";
  if (trace.loading) return '<p class="atlas-meta" role="status">Looking for a path.</p>';
  if (trace.error) return `<p class="atlas-meta" role="status">${noEsc(trace.error)}</p>`;
  if (!trace.paths || !trace.paths.length) {
    if (trace.status === "ambiguous") {
      const choices = (side, label) => (trace[`${side}_matches`] || []).length ? `<label>${label} <select data-trace-choice="${side}" aria-label="${label}" required><option value="">Choose a device</option>${trace[`${side}_matches`].map((key) => `<option value="${noEsc(key)}">${noEsc([index.label(key), index.address(key), key].filter(Boolean).join(" · "))}</option>`).join("")}</select></label>` : "";
      return `<form data-ambiguous-trace="${noEsc(id)}" data-from="${noEsc(trace.request_source)}" data-to="${noEsc(trace.request_destination)}"><p role="status">More than one device matches. Select an endpoint.</p>${choices("source", "Source device")}${choices("destination", "Destination device")}<button type="submit">Trace selected devices</button></form>`;
    }
    const message = id !== "manual" ? "Communication was reported. The collected topology does not establish its path."
      : trace.status === "unknown_endpoint" ? "One of these names or addresses is unresolved." : "The collected topology does not establish a path.";
    const gap = trace.gap, reachable = gap && gap.reachable && gap.reachable.slice(0, 6);
    const scope = gap && gap.scope === "external_boundary" ? "External routing boundary" : "Internal topology gap";
    return `<p class="atlas-meta" role="status">${message}${[trace.source_scope, trace.destination_scope].includes("unresolved_internal") ? " An internal endpoint is unresolved." : ""}</p>`
      + (gap ? `<p class="atlas-meta">${scope} · ${noEsc(index.label(gap.from_device))} → ${noEsc(index.label(gap.to_device))}
      ${reachable.length ? `<br>Reachable from source: ${reachable.map((p) => noEsc([index.label(p.device), p.arrival_interface].filter(Boolean).join(" · "))).join(", ")}` : ""}</p>` : "");
  }
  return `<div class="atlas-paths" role="status"><p class="atlas-meta">Candidate path from topology evidence. Firewall policy is unverified.</p>${trace.paths.slice(0, 4).map((path, i) => {
    const hops = path.hops.filter((hop) => hop.source_device !== hop.destination_device || String(hop.source_interface) !== String(hop.destination_interface));
    const place = (device, port) => noEsc([index.label(device), index.port(device, port)].filter(Boolean).join(" · "));
    const endpoints = hops.length ? [place(hops[0].source_device, hops[0].source_interface), ...hops.map((hop) => place(hop.destination_device, hop.destination_interface))] : [];
    const diagram = endpoints.length ? `<div class="atlas-route-strip" aria-label="Candidate route ${i + 1}">${endpoints.map((label, pos) => `${pos ? '<span aria-hidden="true">→</span>' : ''}<b>${label}</b>`).join("")}</div>` : "";
    return `<button type="button" data-atlas-route="${noEsc(id)}" data-route-index="${i}" aria-pressed="${choice === i}">Highlight path ${i + 1}</button>
      ${choice === i ? diagram : ""}<ol aria-label="Path ${i + 1}">${hops.map((hop) => `<li><span>${place(hop.source_device, hop.source_interface)}</span> → <span>${place(hop.destination_device, hop.destination_interface)}</span>
      <span class="atlas-none">${noEsc([NO_ATLAS_LABELS[hop.relationship] || noSentence(hop.relationship), noWords(hop.classification), hop.freshness === "current" ? "" : "old evidence", (hop.vlan_ids || []).length ? `VLAN ${hop.vlan_ids.join(", ")}` : ""].filter(Boolean).join(", "))}</span></li>`).join("")}</ol>
      <p class="atlas-meta">${noEsc(path.unknowns.map((gap) => NO_PATH_GAPS[gap] || noWords(gap)).join(". "))}.</p>
      ${path.policy_candidates && path.policy_candidates.length ? noTable(["Policy", "Interfaces", "Scope", "Configured action", "Evidence"],
        path.policy_candidates.map((p) => [p.name || p.policy_id, `${p.ingress} → ${p.egress}`, p.vdom, p.configured_action,
          [noAtlasSource(p.source), noSentence(p.freshness)].filter(Boolean).join(" · ")].map(noEsc)), "Policy interface matches") : ""}`;
  }).join("")}</div>`;
}

/** Facts about a selected box or line, with every observation behind it. */
function noGraphInspector(index, item, kind) {
  const records = new Set(item.records || []);
  const rows = kind === "edge" ? item.observations.concat(item.passed || []) : records.size ? index.rows.filter((row) => records.has(noAtlasEvidenceKey(row))) : [];
  const title = kind === "edge" ? `${item.from.label} · ${item.p.label} ${item.directional && !item.both ? "→" : "↔"} ${item.to.label} · ${item.q.label}` : item.label;
  const facts = kind === "edge" ? [NO_GRAPH_EDGE[item.kind][1].replace(" →", ""), noSentence(item.classification), item.stale ? "Stale" : "", item.speed ? noSpeedText(item.speed) : "", item.loadText]
    : [item.role, item.address, ...item.lines, ...item.details];
  // A line can hold several facts, so compare them one by one.
  const shown = [...new Set(facts.filter(Boolean).join(" · ").split(" · "))];
  const performance = (item.performance || []).map(({ node, port }) => `<h4>${noEsc(`${node.label} · ${port.name}`)}</h4>${noPortPerformance(port)}`).join("");
  return `<h3>${noEsc(title)}</h3><p>${noEsc(shown.join(" · "))}</p>${performance}` + (rows.length ? noTable(["Evidence", "Source", "Certainty", "Seen", "Details"], rows.slice(0, 20).map((row) => {
    const c = row.context || {}, flow = c.observed_direction;
    return [noEsc(NO_ATLAS_LABELS[row.relationship_type]) + ((item.passed || []).includes(row) ? " <span class=\"atlas-none\">(passes through)</span>" : ""), noEsc(noAtlasSource(row.source)), noEsc(noSentence(row.classification)) + (row.freshness === "stale" ? " " + noState("warn", "Stale") : ""), noEsc(noAge(row.observed_at)),
      noEsc([flow && `Copied ${flow.from} → ${flow.to}`, c.system_name && `Neighbor name ${c.system_name}`, c.reference && `Checked in ${c.reference}`, c.vlan_id != null && `VLAN ${c.vlan_id}`, c.subnet, c.gateway && `Next hop ${c.gateway}`, c.zone, c.policy_action, ...(c.addresses || []), c.mac && `MAC ${c.mac}`, noWords(c.verification_status), c.capture_link && `Link ${c.capture_link}`].filter(Boolean).join(" · "))];
  }), "Evidence")  : "");
}

/** View-specific panels under the diagram. */
function netorbitAtlasPanels(entities, view, filters, names, ui = {}) {
  const index = netorbitAtlasIndex(entities, names);
  if (view === "overview") return noSitePanel(index);
  if (view === "physical") return noIdentityPanel(index);
  if (view === "virtual") return noGuestPanels(index, filters);
  if (view === "monitoring") {
    const owner = entities.find((state) => state.attributes.snapshot_retention);
    const snapshot = owner && owner.attributes.snapshot_retention;
    const labels = { topology: "topology records", capture: "capture records", reachability: "learned reachability records", other: "other evidence records",
      nodes: "nodes", interfaces: "interfaces", collections: "collection status records" };
    const omissionList = (counts) => Object.entries(counts || {}).filter(([key, count]) => labels[key] && Number.isInteger(count) && count > 0)
      .map(([key, count]) => `<li>${noEsc(`${count.toLocaleString()} ${labels[key]}`)}</li>`).join("");
    const omissions = omissionList(snapshot && snapshot.omitted);
    const previous = omissionList(snapshot && snapshot.previous_omitted);
    const retention = omissions || previous ? `<details class="atlas-panel" data-keep="snapshot-retention">
      <summary>Snapshot retention · ${omissions ? "evidence omitted" : "prior omissions"}</summary>
      ${omissions ? `<p>Evidence omitted from the current snapshot</p><ul>${omissions}</ul>` : ""}
      ${previous ? `<p>Evidence omitted by the prior snapshot was unavailable to carry forward after restart. Later reads can restore it.</p><ul>${previous}</ul>` : ""}</details>` : "";
    return noCapturePanel(index, noCollectorCoverage(entities)) + retention + noCorelightPanel(index, true);
  }
  if (view === "performance") {
    if (filters.category === "application") return noCorelightPanel(index);
    const rest = noPerformanceCoverage(index, filters) + noUnmappedPanel(index, ui.form || {}) + noCorelightPanel(index, true);
    return `<details class="atlas-panel" data-keep="performance-coverage"><summary>Monitoring coverage and sensors</summary>${rest}</details>`;
  }
  const collections = noCollectorCoverage(entities);
  if (view === "logical") {
    const incomplete = [...collections].filter(([source, reading]) => /^forti.*(?::|routes)/.test(source) && reading.status !== "success");
    return incomplete.length ? noPanel("Firewall reads that failed", incomplete.map(([source, reading]) => `<p>${noEsc(noAtlasCollectionMessage(source, reading))}</p>`).join("")) : "";
  }
  if (view !== "security" && view !== "wireless") return "";
  return view === "wireless" ? noWirelessPanels({ ...index, collections, wirelessLimits: ui.wirelessLimits }, filters)
    : noSecurityPanels(index, filters, ui.traces || {}, collections, ui.pathSelection, ui.openDetections);
}

function noInterfaceMatches(iface, query) {
  const fields = [iface.name, iface.alias, iface.description, iface.id, iface.if_index,
    iface.port, ...(iface.bridge_ports || []), ...(iface.altnames || [])];
  const text = fields.filter((v) => v != null).join(" ").toLowerCase();
  return query.trim().toLowerCase().split(/\s+/).every((word) => text.includes(word));
}

function noInterfaceDetails(iface, includeTraffic = true) {
  const admin = { 1: "Admin up", 2: "Admin down", 3: "Admin testing" }[iface.admin_status];
  const oper = typeof iface.up === "boolean" ? iface.up ? "Link up" : "Link down"
    : { 1: "Link up", 2: "Link down", 3: "Testing", 4: "Link unknown", 5: "Dormant",
      6: "Hardware absent", 7: "Lower layer down" }[iface.oper_status];
  const fields = [iface.if_index != null ? `ifIndex ${iface.if_index}` : "", iface.description, iface.alias, admin, oper,
    iface.speed_mbps ? noSpeedText(iface.speed_mbps) : "",
    iface.duplex && iface.duplex !== "unknown" ? `${iface.duplex} duplex` : "",
    iface.freshness === "stale" ? "Stale · last known" : ""];
  for (const [direction, label] of includeTraffic ? [["rx", "Receive"], ["tx", "Transmit"]] : []) {
    const rate = (iface.traffic || {})[`${direction}_bps`];
    const utilization = (iface.traffic || {})[`${direction}_utilization_pct`];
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
  cable: "Recorded cable",
  none: "Not known yet",
};

/** The provider's router belongs between the Internet and the gateway, not below it. Only a provider with nothing
 * of its own on the map moves, and only when the map shows the Internet. */
function noProvider(model) {
  if (!model.internet) return null;
  const found = Object.values(model.hubs).filter((h) => h.topology_role === "isp" && h.key !== model.root && h.parent === model.root);
  const busy = (key) => Object.values(model.hubs).some((h) => h.parent === key) || model.devices.some((d) => d.link === key);
  return found.length === 1 && !busy(found[0].key) ? found[0] : null;
}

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
  const provider = opts.layout === "tree" ? noProvider(model) : null;
  if (provider) {
    const below = Object.assign({}, model.hubs);
    delete below[provider.key];
    model = Object.assign({}, model, { hubs: below });
  }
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
    const far = provider ? 114 : 62;
    pos.internet = { x: +(C.x + far * Math.cos(a)).toFixed(1), y: +(C.y + far * Math.sin(a)).toFixed(1) };
    if (provider) {
      pos[provider.key] = { x: +(C.x + 62 * Math.cos(a)).toFixed(1), y: +(C.y + 62 * Math.sin(a)).toFixed(1) };
      L.view = Object.assign({}, L.view, { y: L.view.y - 52, h: L.view.h + 52 });
    }
  }
  // No icon may cover another, in any layout: push apart anything that touches. The router stays put, hubs give
  // way less than devices.
  const discs = [];
  Object.values(hubs).forEach((h) => discs.push({ k: h.key, r: h.key === root ? 32 : h.kind === "group" ? 19 : 25, w: h.key === root ? 0 : 3 }));
  devices.forEach((d) => discs.push({ k: d.key, r: 15, w: 1 }));
  if (inet) discs.push({ k: "internet", r: 16, w: 2 });
  if (provider) discs.push({ k: provider.key, r: 16, w: 2 });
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
  if (provider) placedLabels.push({ x0: pos[provider.key].x - 20, y0: pos[provider.key].y - 20, x1: pos[provider.key].x + 200, y1: pos[provider.key].y + 14 });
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
      : (cfg.show_ip && h.ip) ? h.ip : h.topology_role === "isp" ? "Internet provider" : (NO_HUB_TYPE[h.hub_type] || "");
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

  if (provider) {
    const p = pos[provider.key], c = col(provider.status), text = noTrunc(provider.label, 26);
    gfx += `<g class="node hub" data-key="${noEsc(provider.key)}">` +
      `<circle cx="${p.x}" cy="${p.y}" r="16" class="disc" stroke="${c}"/>` + iconFO(p, 16, provider.icon, c) + `</g>`;
    labels += `<g class="hlabels" data-k="${noEsc(provider.key)}" pointer-events="none"><text x="${p.x + 24}" y="${p.y + 5}" class="hlab ilab" style="text-anchor:start">${noEsc(text)}</text></g>`;
    scene.nodes.push({ k: provider.key, x: p.x, y: p.y, r: 16, color: c, icon: provider.icon, hub: true, halo: false });
    scene.hubLabels.push({ k: provider.key, x: p.x + 24, y: p.y + 5, text, anchor: "start", inet: true });
  }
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

  const counts = { online: 0, recent: 0, stale: 0, offline: 0, gone: 0, asleep: 0, new: 0 };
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
  const counts = { online: 0, recent: 0, stale: 0, offline: 0, gone: 0, asleep: 0 };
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
    if (this._atlasResize) this._atlasResize.disconnect();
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
      const endpoint = a.kind === "hub" && a.topology_role === "endpoint" && a.node_key !== "hub:gateway";
      const icon = reg.icon || (endpoint && a.endpoint_type === "gaming" ? "mdi:gamepad-variant"
        : endpoint && a.endpoint_type === "smart_home_switch" ? "mdi:light-switch" : a.icon) || "mdi:lan-connect";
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
      if (n.sleepy && n.kind === "device" && ["recent", "stale"].includes(n.status)) n.status = "asleep";
      else if (offline) n.status = netorbitLiveStatus(n.status, n.last_seen, n.first_seen, now, cfg.offline_minutes);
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
      if (a.kind === "hub" && !endpoint) {
        hubs[n.key] = n;
        if (!n.link && !root) root = n.key;
      } else if (!(cfg.hide_sleepy_offline && n.sleepy && n.status !== "online")) {
        devices.push(n);
      }
    });
    const gateway = hubs["hub:gateway"] || Object.values(hubs).find((hub) =>
      !hub.link && (["router", "firewall", "gateway"].includes(hub.topology_role) || hub.hub_type === "router"));
    root = (gateway && gateway.key) || root || Object.keys(hubs)[0];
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
    // A device placed on the router by a person, a recorded cable or a switch report is where it belongs.
    const loners = devices.filter((d) => d.kind === "device" && d.link === root && (!d.placement || d.placement === "none"));
    const placed = devices.filter((d) => d.kind === "device" && d.link !== root).length;
    if (wantGroups && loners.length >= 2 && placed >= 2 * loners.length) {
      // Most of this network is placed, so the rest are exceptions. Their type says nothing about where they are.
      hubs.__grp_unplaced = { key: "__grp_unplaced", label: "Location unknown", kind: "group", parent: root, status: "group", icon: "mdi:map-marker-question-outline", count: loners.length };
      loners.forEach((d) => (d.link = "__grp_unplaced"));
    } else if (wantGroups && loners.length >= 8) {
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
    this._saveAtlasDetails(this.shadowRoot);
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
    const hanging = model.devices.filter((d) => d.link === model.root && (!d.placement || d.placement === "none")).length;
    const takeover = mode === "takeover";
    const scan = netorbitScanText(summary && summary.attributes);
    const share = cfg.show_share !== false && !takeover;
    const realDevices = devices.filter((d) => d.kind === "device" || d.kind === "more" || d.topology_role === "endpoint")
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
  .atlas-build { font-size:12px; position:relative; }
  .atlas-build summary { cursor:pointer; }
  .atlas-build > div { position:absolute; z-index:6; right:0; width:min(440px, 77vw); max-height:55vh;
    overflow:auto; background:#0f172a; border:1px solid #334155; border-radius:8px; padding:8px 12px; }
  .atlas-view, .atlas select { -webkit-appearance:none; appearance:none; padding-right:24px !important; background-image:linear-gradient(45deg,transparent 50%,#cbd5e1 50%),linear-gradient(-45deg,transparent 50%,#cbd5e1 50%) !important; background-position:right 12px center,right 8px center !important; background-size:5px 5px !important; background-repeat:no-repeat !important; }
  .atlas-search-toggle, .atlas button { cursor:pointer; }
  .atlas-search-toggle ha-icon { --mdc-icon-size:16px; }
  .atlas { margin:8px 16px 0; padding:10px; border:1px solid #334155; border-radius:12px; background:#0b1220; }
  .atlas-map-hidden, .atlas-findings[hidden], .atlas-graph[hidden], .atlas-panels[hidden], .atlas-inspect[hidden] { display:none !important; }
  .atlas-drill:not(.supplementary) > summary { display:none; }
  .atlas-drill.supplementary > summary, .atlas-tracer > summary { cursor:pointer; font-size:12px; padding:8px 0; }
  .atlas-graph { min-width:0; }
  .atlas-graph-scroll { overflow:auto; max-height: min(70vh, 760px); background:#0b1322; border:1px solid #26364e; border-radius:12px; }
  .atlas-graph-scroll svg { display:block; width:var(--atlas-width); height:var(--atlas-height); max-width:none; max-height:none; }
  .atlas-graph.is-fit svg { width:100%; max-width:var(--atlas-width); height:auto; margin:0 auto; }
  .atlas-key .atlas-fit { padding:2px 7px; font-size:11px; cursor:pointer; }
  .atlas-key .atlas-zoom-tools { margin-left:auto; gap:4px; }
  .atlas-graph-scroll { cursor:grab; overscroll-behavior:contain; }
  .atlas-graph-scroll.dragging { cursor:grabbing; user-select:none; }
  .atlas-wire.path-selected .wire-line { stroke:#fde68a; stroke-width:4; }
  .atlas-route-strip { display:flex; flex-wrap:wrap; align-items:center; gap:4px; }
  .atlas-route-strip b { border:1px solid #506380; border-radius:4px; padding:3px 5px; font-size:12px; }
  .atlas-paths [aria-pressed="true"] { background:#284363; }
  .atlas-key { display:flex; flex-wrap:wrap; gap:6px 14px; padding:8px 0; color:#cbd5e1; font-size:12px; }
  .atlas-key span { display:inline-flex; align-items:center; gap:5px; }
  .atlas-key i { width:18px; border-top:2px solid var(--wire); }
  .atlas-key i.frame { height:10px; border:1px solid #526b88; border-radius:3px; }
  .atlas-key i:is(.adjacency,.copy,.uplink,.mesh,.uncertain,.conflict) { border-top-style:dashed; }
  .atlas-key i.stale, .atlas-wire.stale { opacity:.52; }
  .atlas-graph .cable { --wire:#5eead4; }
  .atlas-graph .adjacency { --wire:#93c5fd; }
  .atlas-graph .uplink { --wire:#93c5fd; }
  .atlas-graph .mesh { --wire:#f0abfc; }
  .atlas-graph .bridge-edge { --wire:#60a5fa; }
  .atlas-graph .guest-edge { --wire:#c4b5fd; }
  .atlas-graph .inline { --wire:#86efac; }
  .atlas-graph .copy { --wire:#e9a3fa; }
  .atlas-graph .capture { --wire:#fcd34d; }
  .atlas-graph .capture-path { --wire:#c4b5fd; }
  .atlas-graph .uncertain, .atlas-key .stale { --wire:#cbd5e1; }
  .atlas-graph .conflict { --wire:#fca5a5; }
  .atlas-graph .link-down { --wire:#fb923c; }
  .atlas-graph .load-none { --wire:#64748b; }
  .atlas-graph .load-low { --wire:#4ade80; }
  .atlas-graph .load-mid { --wire:#facc15; }
  .atlas-graph .load-high { --wire:#f87171; }
  .atlas-load.load-mid { color:#fde047; } .atlas-load.load-high { color:#fca5a5; font-weight:700; }
  .atlas-frame { fill:#0f1a2c; stroke:#3b5170; }
  .atlas-frame.stale { stroke-dasharray:6 4; }
  .atlas-lane-title { font-size:15px; font-weight:700; fill:#f0f6ff; }
  .atlas-caption { font-size:11.5px; fill:#9fb0c7; }
  .atlas-caption.heading { font-weight:650; fill:#cbd5e1; }
  .atlas-group-toggle { cursor:pointer; }
  .atlas-group-toggle rect { fill:#24364d; stroke:#526b88; }
  .atlas-group-toggle text { fill:#e2e8f0; font-size:16px; }
  .atlas-trend { display:block; width:140px; height:32px; margin:3px 0; }
  .atlas-trend.wide { width:min(100%, 580px); height:auto; }
  .atlas-trend path { fill:none; stroke:#7dd3fc; stroke-width:1.7; }
  .atlas-trend .atlas-axis { stroke:#7890ac; stroke-width:1; }
  .atlas-trend text { fill:#cbd5e1; font-size:11px; }
  .atlas-trend circle { fill:#93c5fd; }
  .atlas-trend .atlas-sample-gap { fill:#fcd34d; fill-opacity:.14; }
  .atlas-trend .atlas-series { pointer-events:none; }
  .atlas-results details[data-atlas-selected] { border-left:2px solid #93c5fd; padding-left:6px; }
  .atlas-pages { display:flex; flex-wrap:wrap; align-items:center; gap:5px; }
  .atlas-status:empty { display:none; }
  .atlas-wire { cursor:pointer; outline:none; }
  .atlas a { color:#93c5fd; }
  .atlas-wire path { fill:none; }
  .atlas-wire .wire-line { stroke:var(--wire); stroke-width:2; pointer-events:none; }
  .atlas-graph .atlas-wire .wire-head { fill:var(--wire); stroke:none; pointer-events:none; }
  .atlas-wire .wire-hit { stroke:transparent; stroke-width:12; }
  .atlas-wire:is(.adjacency,.copy,.uplink) .wire-line { stroke-dasharray:6 4; }
  .atlas-wire.mesh .wire-line { stroke-dasharray:2 5; }
  .atlas-wire.load-none .wire-line, .atlas-wire.load-low .wire-line, .atlas-wire.load-mid .wire-line, .atlas-wire.load-high .wire-line { stroke-dasharray:none; }
  .atlas-wire:is(.uncertain,.conflict,.link-down) .wire-line { stroke-dasharray:2 5; }
  .atlas-wire:is(:hover,:focus,[aria-pressed="true"]) .wire-line { stroke-width:3.5; }
  .atlas-graph svg.focused :is(.atlas-wire,.atlas-box,.atlas-node):not(.in-focus) { opacity:.2; }
  .atlas-box { fill:#142238; stroke:#445a77; }
  .atlas-box.chassis { fill:#16302f; stroke:#5eead4; }
  .atlas-box.stale { stroke-dasharray:4 3; }
  .atlas-box.unused, .atlas-box.down { fill:#101a2b; stroke:#334155; }
  .atlas-box.uncabled { stroke:#fb923c; stroke-dasharray:5 3; }
  .atlas-box:is(.unresolved,.doubtful), .atlas-port.unresolved circle { stroke:#fbbf24; stroke-dasharray:3 2; }
  .atlas-box.overlay-healthy { stroke:#4ade80; stroke-dasharray:none; }
  .atlas-box.overlay-problem { stroke:#fb923c; stroke-width:2.5; stroke-dasharray:none; }
  .atlas-box.overlay-stale { stroke:#cbd5e1; stroke-dasharray:4 3; }
  .atlas-box.overlay-neutral { stroke:#38bdf8; stroke-dasharray:none; }
  .atlas-box.overlay-unmonitored { stroke:#475569; stroke-dasharray:2 4; }
  .atlas-hit { fill:transparent; }
  .atlas-node-label { cursor:pointer; font-size:13.5px; font-weight:650; fill:#f0f6ff; outline:none; }
  .atlas-node-label:is(:focus-visible,[aria-pressed="true"]) .atlas-hit { stroke:#93c5fd; stroke-width:2; }
  .atlas-node-info, .atlas-port { font-size:11.5px; font-weight:400; fill:#cbd5e1; }
  .atlas-node-info.atlas-state { font-weight:650; fill:#e2e8f0; }
  .atlas-port circle { fill:#0b1322; stroke:#94a3b8; }
  .atlas-port.stale { opacity:.65; }
  .atlas-inspect, .atlas-panel { margin-top:10px; padding:10px 12px; border:1px solid #26364e; border-radius:12px; background:#0f1a2c; font-size:12.5px; color:#d6e3f6; overflow-wrap:anywhere; }
  .atlas-inspect { border-color:#526b88; }
  .atlas :is(h3,h4) { margin:0 0 6px; font-size:13.5px; color:#f0f6ff; }
  .atlas h4 { margin-top:12px; font-size:12.5px; }
  .atlas p { margin:4px 0 8px; }
  .atlas-panel ul, .atlas-paths ol { margin:4px 0; padding-left:20px; }
  .atlas-panel summary, .atlas-inspect summary { cursor:pointer; padding:4px 0; }
  .atlas-evidence-group { border-top:1px solid rgba(148,163,184,.18); padding:4px 0; }
  .atlas-evidence-group dl { margin:4px 0 8px; }
  .atlas-evidence-group dl > div { display:grid; grid-template-columns:minmax(0,10em) minmax(0,1fr); gap:4px 10px; padding:4px 0; }
  .atlas-evidence-group dt { color:#9fb0c7; font-weight:650; }
  .atlas-evidence-group dd { margin:0; }
  @media (max-width:480px) { .atlas-evidence-group dl > div { grid-template-columns:minmax(0,1fr); } }
  .atlas-table + .atlas-table { margin-top:14px; }
  .atlas-table { overflow-x:auto; max-width:100%; }
  .atlas-table table { width:100%; border-collapse:collapse; font-size:12px; }
  .atlas-table th { text-align:left; font-weight:650; color:#9fb0c7; white-space:nowrap; }
  .atlas-table :is(th,td) { padding:5px 10px 5px 0; border-bottom:1px solid rgba(148,163,184,.16); vertical-align:top; overflow-wrap:normal; }
  .atlas-table td { min-width:64px; }
  .atlas-none { color:#93a4bb; font-weight:400; }
  .atlas-pill { display:inline-block; padding:1px 7px; border-radius:999px; font-size:11px; font-weight:650; background:#27364d; color:#e2e8f0; }
  .atlas-pill.good { background:#14432a; color:#bbf7d0; } .atlas-pill.warn { background:#4a3410; color:#fde68a; } .atlas-pill.bad { background:#5a1d1d; color:#fecaca; }
  .atlas-map-row { display:flex; flex-wrap:wrap; gap:6px; } .atlas-map-row select { max-width:190px; }
  .atlas select:not(.atlas-view) { color:#e2e8f0; background:#0f172a; border:1px solid #334155; border-radius:8px; font:inherit; padding:4px 6px; }
  .atlas-actions { display:flex; flex-wrap:wrap; gap:6px; margin-top:8px; }
  .atlas-history { margin:8px 0; }
  .atlas-series.tx { stroke:#fbbf24; }
  .atlas-threat { margin-top:10px; padding:10px 12px; border:1px solid #7c4a1e; border-left:4px solid #fb923c; border-radius:12px; background:#141d2f; font-size:12.5px; color:#d6e3f6; overflow-wrap:anywhere; }
  .atlas-threat.rank-3 { border-color:#8b2c2c; border-left-color:#f87171; } .atlas-threat.closed { border-color:#334155; opacity:.85; }
  .atlas-flow { display:flex; flex-wrap:wrap; align-items:center; gap:8px 12px; margin:8px 0; }
  .atlas-wire.security-flow { color:#cf9b68; }
  .atlas-end { display:flex; flex-direction:column; flex:1 1 170px; padding:8px 10px; border:1px solid #334155; border-radius:10px; background:#0b1322; }
  .atlas-arrow { display:flex; flex-direction:column; align-items:center; flex:0 1 150px; text-align:center; font-size:11.5px; }
  .atlas-arrow i { width:100%; min-width:70px; height:0; margin:4px 0; border-top:2px solid #fdba74; position:relative; }
  .atlas-arrow i::after { content:""; position:absolute; right:0; top:-6px; border:5px solid transparent; border-left-color:#fdba74; border-right:0; }
  .atlas-threat dl { display:flex; flex-wrap:wrap; gap:6px 20px; margin:6px 0; } .atlas-threat dt { color:#93a4bb; font-size:11px; } .atlas-threat dd { margin:0; }
  .atlas-meta { color:#a9b8cc; font-size:12px; overflow-wrap:anywhere; }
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
    ${takeover ? scanChip : `${chip("online")}${offline ? chip("offline") + chip("gone") : chip("recent") + chip("stale")}${counts.asleep ? chip("asleep") : ""}${counts.new ? chip("new") : ""}
    ${nSug ? `<span class="chip sug"><i style="background:${NO_SUGGEST.color}"></i>${nSug} possible hub${nSug > 1 ? "s" : ""}</span>` : ""}
    ${layoutSeg}
    ${atlasControls}
    ${intro ? "" : '<details class="atlas-build"><summary>Atlas status</summary><div></div></details>'}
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
      <option value="application">Application health</option></select>
      <select class="atlas-scope" aria-label="Performance scope" hidden><option value="infrastructure">Infrastructure</option>
        <option value="segment">Segment</option><option value="device">Device</option><option value="path">Communication path</option></select></div>
    <div class="atlas-status atlas-meta" role="status"></div>
    <div class="atlas-findings" hidden></div>
    <div class="atlas-graph" hidden></div>
    <div class="atlas-inspect" aria-live="polite" hidden></div>
    <div class="atlas-panels" hidden></div>
    <details class="atlas-tracer"><summary>Trace a path between two devices</summary><form class="atlas-filters">
      <input class="atlas-from" list="atlas-names" aria-label="Path from" placeholder="From: name, IP or MAC"><input class="atlas-to" list="atlas-names" aria-label="Path to" placeholder="To: name, IP or MAC">
      <datalist id="atlas-names"></datalist><button type="submit">Trace path</button></form><div class="atlas-trace-out"></div></details>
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
    ${hubs.__grp_unplaced ? `<span>Location unknown: nothing has reported where these connect</span>` : grouped ? `<span>Grouped by type until NetOrbit knows where they connect</span>` : ""}
    ${hanging ? `<span>${hanging} device${hanging === 1 ? "" : "s"} on the router: no switch or access point reports a closer connection yet</span>` : ""}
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
    this._atlasFilters = this._atlasFilters || {};
    this._atlasForm = this._atlasForm || {};
    this._atlasHistory = this._atlasHistory || {};
    this._atlasTraces = this._atlasTraces || {};
    this._atlasCollapsed = this._atlasCollapsed || new Set();
    this._atlasScales = this._atlasScales || {};
    this._atlasPathSelection = this._atlasPathSelection || {};
    this._atlasOpenDetections = this._atlasOpenDetections || new Set();
    const clear = () => { this._atlasPage = 0; this._atlasSelected = null; this._atlasPick = null; };
    const update = () => { clear(); this._renderAtlas(true); };
    const open = (view, query) => {
      this._atlasView = selector.value = view;
      for (const field of ["query", "vlan", "subnet", "category"]) this._atlasFilters[field] = q(`.atlas-${field}`).value = field === "query" ? query : "";
      update();
    };
    selector.addEventListener("change", () => {
      this._atlasView = selector.value;
      if (this._edit && this._atlasView !== "overview") {
        this._edit = false;
        this._sig = "";
        clear();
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
    const performanceScope = q(".atlas-scope");
    performanceScope.value = this._atlasFilters.scope || "infrastructure";
    performanceScope.addEventListener("change", () => {
      this._atlasFilters.scope = performanceScope.value;
      if (performanceScope.value === "path") q(".atlas-tracer").open = true;
      update();
    });
    const graph = q(".atlas-graph"), inspect = q(".atlas-inspect"), panels = q(".atlas-panels");
    q(".atlas-findings").addEventListener("click", (event) => {
      const device = event.target.closest("[data-performance-device]");
      const toggle = event.target.closest("[data-performance-topology]");
      if (toggle) this._atlasPerformanceTopology = !this._atlasPerformanceTopology;
      else if (device) this._atlasPick = { node: device.dataset.performanceDevice, port: device.dataset.performancePort };
      else return;
      this._renderAtlas(true);
    });
    const select = (event) => {
      const group = event.target.closest("[data-group]");
      if (group) {
        const key = group.dataset.group;
        if (this._atlasView === "wireless") {
          const open = group.getAttribute("aria-expanded") === "true";
          this._atlasCollapsed.delete(open ? key : `!${key}`);
          this._atlasCollapsed.add(open ? `!${key}` : key);
        } else if (this._atlasView === "virtual") {
          const open = group.getAttribute("aria-expanded") === "true";
          this._atlasCollapsed.delete(open ? `!${key}` : key);
          this._atlasCollapsed.add(open ? key : `!${key}`);
        } else if (this._atlasCollapsed.has(key)) this._atlasCollapsed.delete(key);
        else this._atlasCollapsed.add(key);
        update();
        const again = [...graph.querySelectorAll("[data-group]")].find((element) => element.dataset.group === key);
        if (again) again.focus({ preventScroll: true });
        return;
      }
      const focus = event.target.closest("[data-edge], [data-device]");
      if (!focus) {
        // Empty space clears the highlighted path.
        if ((this._atlasPick || this._atlasActivePath) && event.type === "click" && event.target.closest("svg")) {
          this._atlasActivePath = null; clear(); this._renderAtlas(true);
        }
        return;
      }
      const model = this._atlasGraphModel, edge = focus.dataset.edge != null;
      const item = edge ? model.edges[Number(focus.dataset.edge)] : model.nodes[Number(focus.dataset.device)];
      const records = edge ? item.observations.map(noAtlasEvidenceKey) : item.records || [];
      this._atlasPick = edge ? { edge: records[0], edgeIndex: Number(focus.dataset.edge) } : { node: item.key };
      this._atlasSelected = records.find((id) => this._atlasRows.some((row) => row.id === id)) || null;
      if (this._atlasSelected) this._atlasPage = Math.floor(this._atlasRows.findIndex((row) => row.id === this._atlasSelected) / 40);
      this._renderAtlas(true);
      const again = graph.querySelector(edge ? `[data-edge="${focus.dataset.edge}"]` : `[data-device="${focus.dataset.device}"]`);
      if (again) again.focus({ preventScroll: true });
    };
    let pan = null, suppressClick = false;
    graph.addEventListener("pointerdown", (event) => {
      const scroll = event.target.closest(".atlas-graph-scroll");
      if (!scroll || event.pointerType !== "mouse" || event.button || event.target.closest("[data-edge], [data-device], [data-group]")) return;
      pan = { scroll, x: event.clientX, y: event.clientY, left: scroll.scrollLeft, top: scroll.scrollTop, active: false };
    });
    graph.addEventListener("pointermove", (event) => {
      if (!pan) return;
      if (!event.buttons) { pan.scroll.classList.remove("dragging"); pan = null; return; }
      const dx = event.clientX - pan.x, dy = event.clientY - pan.y;
      if (!pan.active && Math.hypot(dx, dy) < 4) return;
      if (!pan.active) {
        pan.active = true;
        pan.scroll.setPointerCapture(event.pointerId);
        pan.scroll.classList.add("dragging");
      }
      pan.scroll.scrollTo(pan.left - dx, pan.top - dy);
    });
    const endPan = () => {
      if (!pan) return;
      suppressClick = pan.active;
      pan.scroll.classList.remove("dragging");
      pan = null;
      setTimeout(() => { suppressClick = false; }, 0);
    };
    graph.addEventListener("pointerup", endPan);
    graph.addEventListener("pointercancel", endPan);
    graph.addEventListener("click", (event) => {
      if (suppressClick) return;
      const view = this._atlasView;
      const zoom = event.target.closest("[data-atlas-zoom]");
      if (event.target.closest(".atlas-fit-selection")) {
        const scroll = graph.querySelector(".atlas-graph-scroll"), svg = scroll.querySelector("svg");
        const pick = this._atlasPick;
        const node = view === "virtual" && pick && pick.node && this._atlasGraphModel.nodes.find((item) => item.key === pick.node);
        const lane = node && node.lane && [...svg.querySelectorAll("[data-lane]")].find((frame) => frame.dataset.lane === node.lane);
        const elements = lane ? [lane.querySelector(".atlas-frame")] : [...svg.querySelectorAll(".atlas-box.in-focus, .atlas-wire.path-selected")];
        const boxes = elements.map((item) => item.getBBox());
        if (!boxes.length) return;
        const left = Math.min(...boxes.map((box) => box.x)), top = Math.min(...boxes.map((box) => box.y));
        const w = Math.max(...boxes.map((box) => box.x + box.width)) - left;
        const h = Math.max(...boxes.map((box) => box.y + box.height)) - top;
        const scale = this._atlasScales[view] = Math.max(lane ? 0.5 : 0.72, Math.min(1.5, scroll.clientWidth / (w + 32), scroll.clientHeight / (h + 32)));
        this._setAtlasFit(graph, false);
        const [x, y] = svg.getAttribute("viewBox").split(" ").map(Number);
        scroll.scrollTo((left + w / 2 - x) * scale - scroll.clientWidth / 2, (top + h / 2 - y) * scale - scroll.clientHeight / 2);
      } else if (event.target.closest(".atlas-fit")) {
        this._atlasScales[view] = this._atlasFitted ? 1 : "fit";
        this._setAtlasFit(graph, true);
      } else if (zoom) {
        this._atlasScales[view] = Math.max(0.5, Math.min(2.5, this._atlasScale * (zoom.dataset.atlasZoom === "in" ? 1.25 : 0.8)));
        this._setAtlasFit(graph, false);
      } else select(event);
    });
    if (typeof ResizeObserver !== "undefined") {
      if (this._atlasResize) this._atlasResize.disconnect();
      this._atlasResize = new ResizeObserver(() => { if (!graph.hidden) this._setAtlasFit(graph, false); });
      this._atlasResize.observe(graph);
    }
    graph.addEventListener("keydown", (event) => {
      if ((event.key === " " || event.key === "Enter") && event.target.matches("[data-edge], [data-device], [data-group]")) {
        event.preventDefault();
        select(event);
      }
    });
    const openDetection = (button) => {
      const card = [...panels.querySelectorAll("[data-detection-card]")].find((node) => node.dataset.detectionCard === button.dataset.openDetection);
      if (!card) return;
      this._atlasOpenDetections.add(card.dataset.detectionCard);
      card.open = true;
      card.scrollIntoView({ block: "nearest" });
      card.querySelector("summary").focus({ preventScroll: true });
    };
    inspect.addEventListener("change", (event) => {
      if (event.target.matches("[data-hours]")) { this._atlasHours = Number(event.target.value); this._atlasHistory = {}; this._renderAtlas(true); }
    });
    inspect.addEventListener("click", (event) => {
      const history = event.target.closest("[data-history]"), jump = event.target.closest("[data-jump]"), from = event.target.closest("[data-trace-from]");
      const dismiss = event.target.closest("[data-dismiss-history]");
      const detection = event.target.closest("[data-open-detection]");
      if (detection) openDetection(detection);
      else if (history) this._loadHistory(history.dataset.history);
      else if (dismiss) {
        for (const item of dismiss.dataset.dismissHistory.split(",")) delete this._atlasHistory[item];
        this._renderAtlas(true);
      }
      else if (jump) open(jump.dataset.jump, jump.dataset.query);
      else if (from) {
        q(".atlas-tracer").open = true;
        q(".atlas-from").value = from.dataset.traceFrom;
        q(".atlas-to").focus();
      } else if (event.target.closest("[data-close]")) { clear(); this._renderAtlas(true); }
      else this._openAtlasDevice(event.target.closest("[data-atlas-node]"));
    });
    panels.addEventListener("change", (event) => {
      if (event.target.matches("[data-map-host]")) this._atlasForm[event.target.dataset.mapHost] = event.target.value;
    });
    const routePick = (event) => {
      const button = event.target.closest("[data-atlas-route]");
      if (!button) return;
      const id = button.dataset.atlasRoute;
      this._atlasActivePath = id;
      this._atlasPathSelection[id] = Number(button.dataset.routeIndex);
      this._renderAtlas(true);
      const next = [...panel.querySelectorAll("[data-atlas-route]")].find((item) =>
        item.dataset.atlasRoute === id && item.dataset.routeIndex === button.dataset.routeIndex);
      if (next) next.focus({ preventScroll: true });
    };
    panels.addEventListener("click", routePick);
    q(".atlas-trace-out").addEventListener("click", routePick);
    panel.addEventListener("submit", (event) => {
      const form = event.target.closest("[data-ambiguous-trace]");
      if (!form) return;
      event.preventDefault();
      const from = form.querySelector('[data-trace-choice="source"]');
      const to = form.querySelector('[data-trace-choice="destination"]');
      this._traceAtlas(form.dataset.ambiguousTrace, from ? from.value : form.dataset.from, to ? to.value : form.dataset.to);
    });
    panels.addEventListener("click", (event) => {
      const summary = event.target.closest("details[data-detection-card] > summary");
      if (summary) {
        event.preventDefault();
        const card = summary.parentElement, id = card.dataset.detectionCard;
        card.open = !card.open;
        if (card.open) {
          this._atlasOpenDetections.add(id);
          const trace = card.querySelector("[data-trace]");
          if (trace && !this._atlasTraces[id]) this._traceAtlas(id, trace.dataset.from, trace.dataset.to);
        }
        else {
          this._atlasOpenDetections.delete(id);
          if (this._atlasTraces[id]) {
            this._clearAtlasTrace(id);
            this._renderAtlas(true);
          }
        }
        return;
      }
      const save = event.target.closest("[data-map-save]"), trace = event.target.closest("[data-trace]");
      if (save) this._saveMapping(save.dataset.mapSave);
      if (trace) {
        const id = trace.dataset.trace;
        if (this._atlasTraces[id]) {
          this._clearAtlasTrace(id);
          this._renderAtlas(true);
        } else this._traceAtlas(id, trace.dataset.from, trace.dataset.to);
      }
    });
    panels.addEventListener("toggle", (event) => {
      const card = event.target, id = card.dataset.detectionCard;
      if (!id || !card.isConnected) return;
      if (card.open) this._atlasOpenDetections.add(id);
      else {
        this._atlasOpenDetections.delete(id);
        if (this._atlasTraces[id]) {
          this._clearAtlasTrace(id);
          this._renderAtlas(true);
        }
      }
    }, true);
    q(".atlas-tracer form").addEventListener("submit", (event) => {
      event.preventDefault();
      const from = q(".atlas-from").value.trim(), to = q(".atlas-to").value.trim();
      if (from && to) this._traceAtlas("manual", from, to);
    });
    q(".atlas-results").addEventListener("click", (event) => {
      const page = event.target.closest("[data-atlas-page]");
      if (page) {
        this._atlasPage = Number(page.dataset.atlasPage);
        this._atlasSelected = null;
        this._renderAtlas(true);
        q(".atlas-results").scrollTop = 0;
        const next = q("[data-atlas-page]:not(:disabled)") || q(".atlas-results summary");
        if (next) next.focus({ preventScroll: true });
        return;
      }
      const rowSummary = event.target.closest("summary");
      const selected = rowSummary && rowSummary.parentElement.dataset.atlasRow;
      if (selected && NO_ATLAS_GRAPHS.includes(this._atlasView)) {
        event.preventDefault();
        this._atlasSelected = this._atlasSelected === selected ? null : selected;
        this._atlasPick = null;
        this._renderAtlas(true);
        const again = [...q(".atlas-results").querySelectorAll("[data-atlas-row]")].find((element) => element.dataset.atlasRow === selected);
        if (again) again.querySelector("summary").focus({ preventScroll: true });
        return;
      }
      this._openAtlasDevice(event.target.closest("[data-atlas-node]"));
    });
    this._renderAtlas(true);
  }

  /** The device or port popup of the map, or Home Assistant's own dialog when the map does not draw the device. */
  _openAtlasDevice(detail) {
    if (!detail) return;
    const key = detail.dataset.atlasNode, context = this._detailsCtx;
    const members = this._model_ ? this._model_.devices.reduce((all, device) => all.concat(device.members || []), []) : [];
    const node = (context && context.all && context.all[key]) || members.find((device) => device.key === key);
    if (node && context) {
      if (this._atlasView && this._atlasView !== "overview") {
        this._atlasView = this.shadowRoot.querySelector(".atlas-view").value = "overview";
        this._renderAtlas(true);
      }
      const { wrap, place, hubs, all, col } = context;
      const rect = wrap.getBoundingClientRect();
      const anchor = { clientX: rect.left + rect.width / 2, clientY: rect.top + 36 };
      if (!detail.dataset.atlasInterface) { this._detailsPopup(node, anchor, wrap, place, hubs, all, col); return; }
      this._portsPopup(node, anchor, wrap, place, hubs, all, col);
      const port = detail.dataset.atlasPort, button = port && [...wrap.querySelectorAll("button.pt")].find((b) => b.dataset.p === port), input = wrap.querySelector(".iface-search");
      if (button) button.click();
      else if (input) {
        input.value = detail.dataset.atlasInterface;
        input.dispatchEvent(new Event("input"));
      }
    } else if (detail.dataset.atlasEntity) {
      this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: detail.dataset.atlasEntity }, bubbles: true, composed: true }));
    }
  }

  /** Call a NetOrbit action that answers with data. These actions need an administrator. */
  _askAtlas(service, data) {
    const entryId = this._summaryEntry();
    if (entryId) data.config_entry_id = entryId;
    return Promise.resolve(this._hass.callService("netorbit", service, data, undefined, false, true)).then((reply) => (reply && reply.response) || {});
  }

  _atlasError(error) {
    const text = String((error && error.message) || error);
    return /unauthorized/i.test(text) ? "Only Home Assistant administrators can do this." : text;
  }

  _clearAtlasTrace(id) {
    delete this._atlasTraces[id];
    delete this._atlasPathSelection[id];
    if (this._atlasActivePath === id) this._atlasActivePath = null;
  }

  _traceAtlas(id, source, destination) {
    const pending = { loading: true };
    this._atlasTraces[id] = pending;
    this._atlasPathSelection[id] = 0;
    this._atlasActivePath = id;
    this._renderAtlas(true);
    const finish = (result) => {
      if (this._atlasTraces[id] !== pending) return;
      this._atlasTraces[id] = result;
      this._renderAtlas(true);
    };
    return this._askAtlas("trace_path", { source, destination }).then(
      (result) => finish({ ...result, request_source: source, request_destination: destination }),
      (error) => finish({ error: this._atlasError(error) })
    );
  }

  _loadHistory(group) {
    const hours = this._atlasHours || 6;
    const store = this._atlasHistory;
    const pending = { loading: true, hours, group };
    const items = group.split(",");
    for (const item of items) store[item] = pending;
    this._renderAtlas(true);
    const finish = (item, result) => {
      if (store !== this._atlasHistory || store[item] !== pending) return;
      store[item] = { ...result, hours, group };
      this._renderAtlas(true);
    };
    for (const item of items) this._askAtlas("metric_history", { item_id: item, hours }).then(
      (result) => finish(item, result), (error) => finish(item, { reason: this._atlasError(error) }));
  }

  _saveMapping(host) {
    const key = this._atlasForm[host], state = key && this._entities().find((s) => s.attributes.node_key === key);
    if (!state) { this._notify("Choose a device first"); return; }
    const a = state.attributes, previous = ((a.fields || {})["Zabbix host ID"] || "").split(",").map((value) => value.trim()).filter(Boolean);
    const fields = { "Zabbix host ID": [...new Set([...previous, host])].join(",") };
    this._call(...(a.kind === "hub" ? ["update_hub", { hub: key.replace(/^hub:/, ""), fields }] : ["update_device", { device: a.mac || a.ip || a.label, fields }])).then((ok) => {
      if (ok) { delete this._atlasForm[host]; this._notify("Mapping saved. Performance updates after the next refresh"); }
    });
  }

  _setAtlasFit(graph, center) {
    const button = graph.querySelector(".atlas-fit"), scroll = graph.querySelector(".atlas-graph-scroll");
    if (!button || !scroll || !scroll.clientWidth) return;
    const svg = scroll.querySelector("svg");
    const width = Number(svg.getAttribute("width")), height = Number(svg.getAttribute("height"));
    const fit = Math.min(1, (scroll.clientWidth - 2) / width, (Math.min(760, window.innerHeight * 0.70) - 2) / height);
    const choice = (this._atlasScales || {})[this._atlasView];
    this._atlasFitted = choice === "fit" || choice == null && fit >= 0.90;
    const scale = this._atlasFitted ? fit : typeof choice === "number" ? choice : 1;
    const previous = Number(svg.dataset.atlasScale) || 1;
    const point = [(scroll.scrollLeft + scroll.clientWidth / 2) / previous, (scroll.scrollTop + scroll.clientHeight / 2) / previous];
    this._atlasScale = scale;
    svg.dataset.atlasScale = scale;
    svg.style.width = `${Math.floor(width * scale)}px`;
    svg.style.height = `${Math.floor(height * scale)}px`;
    button.setAttribute("aria-pressed", String(this._atlasFitted));
    button.textContent = this._atlasFitted ? "Actual size" : "Fit diagram";
    if (center && !this._atlasFitted) {
      scroll.scrollTo(Number(svg.dataset.centerX) * scale - scroll.clientWidth / 2,
        Number(svg.dataset.centerY) * scale - scroll.clientHeight / 2);
    } else if (!center && previous !== scale) {
      scroll.scrollTo(point[0] * scale - scroll.clientWidth / 2, point[1] * scale - scroll.clientHeight / 2);
    } else if (this._atlasFitted) scroll.scrollTo(0, 0);
  }

  /** Dim everything that is not on the way through the selected box or line. */
  _focusAtlas(graph, picked) {
    const svg = graph.querySelector("svg"), model = this._atlasGraphModel;
    if (!svg) return;
    svg.classList.toggle("focused", !!picked);
    graph.querySelectorAll(".in-focus").forEach((element) => element.classList.remove("in-focus"));
    graph.querySelectorAll("[aria-pressed]:not(.atlas-fit)").forEach((element) => element.removeAttribute("aria-pressed"));
    if (!picked) return;
    const edge = picked.from ? picked : null;
    const keep = edge ? new Set([edge.from, edge.to]) : noGraphReach(model, [picked]);
    model.nodes.forEach((node, i) => {
      if (!keep.has(node)) return;
      const label = graph.querySelector(`[data-device="${i}"]`);
      graph.querySelector(`[data-box="${i}"]`).classList.add("in-focus");
      label.closest(".atlas-node").classList.add("in-focus");
      if (node === picked) label.setAttribute("aria-pressed", "true");
    });
    model.edges.forEach((item, i) => {
      if (edge ? item !== edge : !keep.has(item.from) || !keep.has(item.to)) return;
      const wire = graph.querySelector(`[data-edge="${i}"]`);
      wire.classList.add("in-focus");
      if (item === edge) wire.setAttribute("aria-pressed", "true");
    });
  }

  /** Replace markup only when it changed, and keep open sections open. */
  _fillAtlas(element, html, scope = "") {
    element.hidden = !html;
    if (element._atlasHtml === html && element._atlasScope === scope) return;
    const active = this.shadowRoot.activeElement;
    const saved = this._atlasDetails || (this._atlasDetails = new Map());
    this._saveAtlasDetails(element);
    const attribute = active && element.contains(active) ? ["data-map-host", "data-map-save", "data-history", "data-hours", "data-trace", "data-performance-device", "data-performance-topology"].find((name) => active.hasAttribute(name)) : null;
    const value = attribute && active.getAttribute(attribute);
    element.innerHTML = element._atlasHtml = html;
    element._atlasScope = scope;
    element.querySelectorAll("details[data-keep]").forEach((detail) => {
      const key = JSON.stringify([scope, detail.dataset.keep]);
      if (saved.has(key)) detail.open = saved.get(key);
    });
    const again = attribute && [...element.querySelectorAll(`[${attribute}]`)].find((e) => e.getAttribute(attribute) === value);
    if (again) again.focus({ preventScroll: true });
  }

  _saveAtlasDetails(element) {
    const saved = this._atlasDetails || (this._atlasDetails = new Map());
    for (const detail of element.querySelectorAll("details[data-keep]")) {
      const container = detail.closest(".atlas-findings, .atlas-inspect, .atlas-panels");
      if (!container) continue;
      const key = JSON.stringify([container._atlasScope, detail.dataset.keep]);
      saved.delete(key);
      saved.set(key, detail.open);
    }
    while (saved.size > 512) saved.delete(saved.keys().next().value);
  }

  _renderAtlas(force = false) {
    const root = this.shadowRoot, panel = root && root.querySelector && root.querySelector(".atlas");
    if (!panel) return;
    const view = this._atlasView || "overview";
    if (this._atlasRenderedView === "security" && view !== "security") {
      for (const id of Object.keys(this._atlasTraces)) this._clearAtlasTrace(id);
      this._atlasActivePath = null;
      this._fillAtlas(panel.querySelector(".atlas-panels"), "", view);
    }
    this._atlasRenderedView = view;
    const search = root.querySelector(".atlas-search-toggle");
    search.hidden = view !== "overview";
    search.setAttribute("aria-expanded", String(!!this._atlasSearch));
    panel.hidden = view === "overview" && !this._atlasSearch;
    const graphic = NO_ATLAS_GRAPHS.includes(view) || view === "performance" && this._atlasPerformanceTopology;
    const covered = graphic || ["logical", "performance", "security"].includes(view);
    panel.querySelector(".atlas-category").hidden = panel.querySelector(".atlas-scope").hidden = view !== "performance";
    panel.querySelector(".atlas-vlan").hidden = panel.querySelector(".atlas-subnet").hidden = view === "security";
    const graph = panel.querySelector(".atlas-graph"), inspect = panel.querySelector(".atlas-inspect"), panels = panel.querySelector(".atlas-panels");
    const list = panel.querySelector(".atlas-drill");
    list.classList.toggle("supplementary", covered || view === "wireless");
    if (list.dataset.view !== view) {
      const states = this._atlasDrillOpen || (this._atlasDrillOpen = new Map());
      if (list.dataset.view) states.set(list.dataset.view, list.open);
      list.open = states.has(view) ? states.get(view) : !covered && view !== "wireless";
      list.dataset.view = view;
    }
    graph.hidden = !graphic;
    root.querySelectorAll(".wrap, .crumbs, .legend, .sharebtn").forEach((element) => element.classList.toggle("atlas-map-hidden", covered));
    // These diagrams have one fixed arrangement. The saved map layout stays as it is.
    root.querySelectorAll(".lay").forEach((element) => element.classList.toggle("atlas-map-hidden", covered));
    const links = root.querySelector(".atlas-links");
    const states = this._entities();
    const status = root.querySelector(".atlas-build");
    if (status) {
      const summary = (states.find((state) => state.attributes.kind === "summary") || {}).attributes || {};
      const version = summary.backend_version, mismatch = version && version !== NETORBIT_VERSION;
      const label = `Backend ${version || "unavailable"} · Card ${NETORBIT_VERSION}${mismatch ? " · Version mismatch" : ""}`;
      if (status.firstElementChild.textContent !== label) status.firstElementChild.textContent = label;
      const collections = noCollectorCoverage(states);
      const maintenance = this._config.collector_maintenance || {};
      this._fillAtlas(status.lastElementChild, `<p>Backend ${noEsc(version || "version unavailable")} · Card ${noEsc(NETORBIT_VERSION)}</p>
        ${mismatch ? '<p role="status">The integration and card builds differ. Some Atlas features may be incompatible.</p>' : ""}
        <p>Last successful refresh ${noEsc(summary.last_refresh ? new Date(summary.last_refresh).toLocaleString() : "unavailable")}</p>
        ${collections.size ? noTable(["Collector and operation", "Last success", "Administrative disposition"], [...collections].map(([source, result]) => {
          const reason = Object.prototype.hasOwnProperty.call(maintenance, source) && maintenance[source];
          return [`${noEsc(noAtlasCollectionMessage(source, result))}<br><code>${noEsc(source)}</code>`,
            noEsc(result.last_success_at ? new Date(result.last_success_at).toLocaleString() : "No successful read"),
            result.status === "failed" && typeof reason === "string" && reason.trim() ? noState("off", "Maintenance") + " " + noEsc(reason.trim()) : "—"];
        }), "Collector health and coverage") : ""}`);
    }
    if (panel.hidden) { links.innerHTML = ""; return; }
    const before = this._atlasStates;
    if (!force && before && states.length === before.length && states.every((state, i) => state === before[i])) return;
    this._atlasStates = states;
    const names = (entity) => ((this._hass.entities || {})[entity] || {}).name;
    const filters = view === "performance" ? this._atlasFilters : { ...this._atlasFilters, category: "", scope: "" };
    const index = netorbitAtlasIndex(states, names);
    const { rows, failures } = netorbitAtlasRows(states, view, filters, names);
    this._atlasRows = rows;
    const findings = panel.querySelector(".atlas-findings");
    this._fillAtlas(findings, view === "performance" ? noPerformanceFindings(index, filters, this._atlasPerformanceTopology, this._config.wireless_limits) : view === "logical" ? noNetworkPanels(index, filters) : "", view);
    const performancePick = view === "performance" && this._atlasPick && this._atlasPick.node;
    let picked = performancePick ? { ...noGraphNode(index, performancePick), health: noPerformance(index).devices.get(performancePick) } : null;
    if (graphic) {
      const old = graph.querySelector(".atlas-graph-scroll");
      const previous = [old ? old.scrollLeft : 0, old ? old.scrollTop : 0];
      const manual = this._atlasTraces.manual, selectedPath = manual && manual.paths && manual.paths[this._atlasPathSelection.manual || 0];
      const model = view === "virtual" ? netorbitVirtualGraph(states, filters, names, this._atlasCollapsed)
        : view === "performance" ? noPerformanceGraph(states, filters, names, this._atlasCollapsed, selectedPath) : netorbitEvidenceGraph(states, view, filters, names, this._atlasCollapsed);
      model.viewportWidth = panel.clientWidth;
      model.viewportHeight = Math.min(760, window.innerHeight * 0.7);
      this._atlasGraphModel = model;
      const html = netorbitEvidenceSvg(model, view);
      if (html !== this._atlasGraphHtml || !old) {
        graph.innerHTML = html;
        this._setAtlasFit(graph, !old || this._atlasGraphView !== view);
        const scroll = graph.querySelector(".atlas-graph-scroll");
        if (old && this._atlasGraphView === view && scroll) scroll.scrollTo(...previous);
        this._atlasGraphHtml = html;
        this._atlasGraphView = view;
      }
      const pick = this._atlasPick, row = this._atlasSelected, has = (id) => (edge) => edge.observations.some((r) => noAtlasEvidenceKey(r) === id);
      picked = pick ? pick.node ? model.nodes.find((node) => node.key === pick.node) || picked
        : pick.edge ? model.edges.find(has(pick.edge)) : model.edges[pick.edgeIndex] : null;
      if (!picked && row) {
        const item = rows.find((candidate) => candidate.id === row);
        picked = model.edges.find(has(row)) || model.nodes.find((node) => (node.records || []).includes(row))
          || (item && model.nodes.find((node) => node.key === index.canon(item.row ? item.row.local_device : item.node))) || null;
      }
      const affected = view === "performance" && pick && pick.port && model.edges.find((edge) =>
        edge.from.key === pick.node && edge.p.key === pick.port || edge.to.key === pick.node && edge.q.key === pick.port);
      this._focusAtlas(graph, affected || picked);
      const trace = this._atlasTraces[this._atlasActivePath], path = trace && trace.paths && trace.paths[this._atlasPathSelection[this._atlasActivePath] || 0];
      const same = (a, b) => a != null && b != null && String(a).toLowerCase() === String(b).toLowerCase();
      model.edges.forEach((edge, i) => {
        const selected = edge.candidate || path && path.hops.some((hop) => edge.observations.some((row) => {
          if (row.relationship_type !== hop.relationship && !(hop.observations || []).some((seen) => seen.relationship === row.relationship_type)
            || (row.context || {}).layer === "monitoring") return false;
          const matches = (a, aPort, b, bPort) => index.canon(row.local_device) === index.canon(a)
            && index.canon(row.remote_device) === index.canon(b)
            && (row.local_interface == null || same(index.port(a, row.local_interface), index.port(a, aPort)))
            && (row.remote_interface == null || same(index.port(b, row.remote_interface), index.port(b, bPort)));
          return matches(hop.source_device, hop.source_interface, hop.destination_device, hop.destination_interface)
            || row.relationship_type !== "tap_forwarding" && matches(hop.destination_device, hop.destination_interface, hop.source_device, hop.source_interface);
        }));
        const wire = graph.querySelector(`[data-edge="${i}"]`);
        if (wire) wire.classList.toggle("path-selected", !!selected);
      });
      const fitSelection = graph.querySelector(".atlas-fit-selection");
      if (fitSelection) fitSelection.disabled = !picked && !graph.querySelector(".atlas-wire.path-selected");
    }
    this._fillAtlas(inspect, picked ? this._atlasInspector(index, picked, view) : "",
      JSON.stringify([view, picked && (picked.key || [picked.from.key, picked.to.key, picked.kind])]));
    this._fillAtlas(panels, netorbitAtlasPanels(states, view, filters, names,
      { form: this._atlasForm, traces: this._atlasTraces, pathSelection: this._atlasPathSelection, openDetections: this._atlasOpenDetections, wirelessLimits: this._config.wireless_limits }), view);
    this._fillAtlas(panel.querySelector(".atlas-trace-out"), noTraceResult(index, this._atlasTraces.manual, "manual", this._atlasPathSelection.manual));
    const datalist = panel.querySelector("datalist"), options = [...new Set([...index.states.keys()].map(index.label))].sort(noNatural).slice(0, 400).map((name) => `<option value="${noEsc(name)}"></option>`).join("");
    if (datalist._atlasHtml !== options) datalist.innerHTML = datalist._atlasHtml = options;
    const results = panel.querySelector(".atlas-results");
    const opened = new Set([...results.querySelectorAll("details[open]")].map((row) => row.dataset.atlasRow));
    const scroll = results.scrollTop;
    const pageSize = 40;
    const lastPage = Math.max(0, Math.ceil(rows.length / pageSize) - 1);
    const page = this._atlasPage = Math.min(this._atlasPage || 0, lastPage);
    const start = page * pageSize;
    const failing = [...failures.entries()].filter(([source]) => view === "overview" ||
      (view === "wireless" ? source.startsWith("unifi_wireless:") :
        view === "virtual" ? source.startsWith("proxmox:") :
          view === "monitoring" ? source.startsWith("tap:") || source === "capture_paths" :
            view === "security" ? ["utmstack_alerts", "security_detections"].includes(source) || /^fortigate_(?:policies|virtual_ips|virtual_ip_groups)/.test(source) :
              view === "performance" ? source.startsWith("zabbix_") || source.startsWith("unifi_ports:") :
                view === "logical" ? /^fortigate_(interface_config|hardware_switches|ipsec_config|zones|policies|.*routes)/.test(source) || source.startsWith("fortiswitch_port_config") :
                  !!NO_TOPOLOGY_SOURCE[source] && source !== "utmstack_alerts" || source.startsWith("unifi_ports:")));
    this._fillAtlas(panel.querySelector(".atlas-status"), failing.slice(0, 8).map(([source, result]) => `<div>${noEsc(noAtlasCollectionMessage(source, result))}</div>`).join(""));
    results.innerHTML = (rows.length ? rows.slice(start, start + pageSize).map((item) => {
      const summary = item.kind === "device" ? `<span>${noEsc(item.title)}</span>${item.detail ? ` · ${noEsc(item.detail)}` : ""}`
        : noEsc([item.title, item.detail].filter(Boolean).join(" · "));
      const iface = item.iface;
      const port = iface ? (iface.port != null ? iface.port : (iface.legacy_ports || [])[0]) : null;
      const target = iface ? ` data-atlas-interface="${noEsc(iface.name || iface.if_index || iface.port)}" data-atlas-port="${noEsc(port)}"` : "";
      const button = item.node ? `<button type="button" data-atlas-node="${noEsc(item.node)}"${target} data-atlas-entity="${noEsc(item.state.attributes.node_key === item.node ? item.state.entity_id : "")}">${iface ? "Port details" : "Device details"}</button>` : "";
      const selected = item.id === this._atlasSelected;
      return `<details data-atlas-row="${noEsc(item.id)}"${selected ? " data-atlas-selected" : ""}${selected || opened.has(item.id) && !graphic ? " open" : ""}>
        <summary>${summary}</summary><div class="atlas-meta">${noAtlasDetail(item)}</div>${button}</details>`;
    }).join("") : '<div class="atlas-meta">No matching records.</div>') +
      (lastPage ? `<div class="atlas-pages">
        <button type="button" data-atlas-page="${page - 1}"${page === 0 ? " disabled" : ""}>Previous</button>
        <span>${start + 1}–${Math.min(start + pageSize, rows.length)} of ${rows.length}</span>
        <button type="button" data-atlas-page="${page + 1}"${page === lastPage ? " disabled" : ""}>Next</button></div>` : "");
    results.scrollTop = scroll;
    const parents = {};
    for (const device of (this._model_ && this._model_.devices) || []) for (const item of [device].concat(device.members || [])) parents[item.key] = device.link;
    links.innerHTML = noAtlasLinks(rows, this._pos || {}, view, parents);
  }

  _atlasInspector(index, picked, view) {
    const edge = !!picked.from, buttons = ['<button type="button" data-close>Clear selection</button>'];
    let body = noGraphInspector(index, picked, edge ? "edge" : "node");
    if (view === "security") {
      const rows = edge ? picked.observations : this._atlasGraphModel.edges.filter((link) => link.from === picked || link.to === picked)
        .flatMap((link) => link.observations);
      body += noPanel("Detections", noTable(["Rule", "Severity", "Reported by", "Time"], rows.slice(0, 30).map(({ context: c }) => [
        `<button type="button" data-open-detection="${noEsc(noDetectionId(c))}">${noEsc(c.name)}</button>`,
        noEsc(noSentence(c.severity_label)), noEsc(c.reported_by), noEsc(c.started_at ? new Date(c.started_at).toLocaleString() : ""),
      ]), "Detections"));
      return `${body}<div class="atlas-actions">${buttons.join(" ")}</div>`;
    }
    if (!edge) {
      const health = view === "performance" && !picked.chassis;
      if (health) body += noHealthInspector(index, picked, picked.health, this._atlasHistory, this._atlasHours || 6);
      if (picked.state) buttons.unshift(`<button type="button" data-atlas-node="${noEsc(picked.state.attributes.node_key)}" data-atlas-entity="${noEsc(picked.state.entity_id)}">Device details</button>`);
      if (!picked.chassis && !picked.output && !picked.external && !picked.parent && !picked.group) buttons.unshift(`<button type="button" data-trace-from="${noEsc(picked.key)}">Trace a path from here</button>`);
    }
    for (const item of edge ? [picked.from, picked.to] : [picked]) {
      if (item.jump && item.jump.view !== view) buttons.unshift(`<button type="button" data-jump="${item.jump.view}" data-query="${noEsc(item.jump.query)}">Open ${noEsc(NO_ATLAS_VIEWS[item.jump.view])}${edge ? ` for ${noEsc(item.label)}` : ""}</button>`);
    }
    return `${body}<div class="atlas-actions">${buttons.join(" ")}</div>`;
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
    const topology = ((((this._hass || {}).states || {})[n.entity]) || {}).attributes || {};
    const management = (topology.relationship_evidence || []).filter((r) => r.relationship_type === "management_address" && r.local_device === n.key)
      .map((r) => row("Reported management IP", noEsc(noManagementText(r)))).join("");
    const index = netorbitAtlasIndex(this._entities(), (entity) => ((this._hass.entities || {})[entity] || {}).name);
    const canonical = index.canon(n.key), site = index.site(n.key);
    const what = index.role(n.key) || (n.kind === "hub" ? NO_HUB_TYPE[n.hub_type] || "Hub" : "Device");
    const hasPorts = netorbitHasPorts(n);
    const reported = topology.interfaces || [];
    const portButton = hasPorts || reported.length || topology.relationship_evidence || topology.topology_collections;
    const html =
      `<b>${noEsc(n.label)}</b><div class="muted">${noEsc(what)} · <span style="color:${col(n.status)}">${(NO_STATUS[n.status] || NO_STATUS.unknown).label}</span>${n.sleepy ? " · allowed to sleep" : ""}</div>` +
      `<div class="kv">${row("DNS name", dns && dns !== n.label ? noEsc(dns) : "")}${row("IP", noEsc(n.ip))}${management}${row("MAC", noEsc(n.mac))}${row("Maker", noEsc(n.vendor))}
      ${row("Verified site", noEsc(site))}${canonical !== n.key ? row("Canonical device", noEsc(index.label(canonical))) : ""}</div>` +
      `<div class="sec">Connection</div><div class="kv">${index.attachmentUnresolved(n.key) ? row("Attachment", noEsc(NO_ATTACHMENT_UNRESOLVED)) : row("Via", noEsc(via))}${n.port ? row("Reported port", noEsc(noPortText(n))) : ""}${n.kind === "device" ? row("Placed", noEsc(NO_PLACEMENT[n.placement] || n.placement || "")) : ""}</div>` +
      (managed || fields ? `<div class="sec">Fields</div><div class="kv">${row("Managed by", managed)}${fields}</div>` : "") +
      `<div class="sec">History</div><div class="kv">${row("First seen", n.first_seen ? noEsc(noRel(n.first_seen)) : "")}${row("Last seen", n.status === "online" ? "now" : noEsc(noRel(n.last_seen)))}${n.ip_changes ? row("IP changes", String(n.ip_changes)) : ""}</div>` +
      `<div class="row">${admin ? `<button class="go ed">Edit</button>` : ""}${portButton ? `<button class="pv">${hasPorts ? "Ports" : reported.length ? "Interfaces" : "Port evidence"}</button>` : ""}${n.entity ? `<button class="info">More info</button>` : ""}<button class="x">Close</button></div>`;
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
    const topology = () => ((((this._hass || {}).states || {})[n.entity]) || {}).attributes || {};
    const observations = () => (topology().relationship_evidence || []).filter((r) => !(r.context || {}).layer && r.relationship_type !== "management_address");
    const interfaces = () => topology().interfaces || [];
    const performance = () => {
      const index = netorbitAtlasIndex(this._entities());
      const device = noPerformance(index).devices.get(index.canon(n.key));
      return (name) => noPortPerformance(device && device.ports.get(index.port(n.key, name)));
    };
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
    const physicalCount = interfaces().filter(noPhysicalPort).length || ports.length;
    const search = ports.length || count ? `<input class="iface-search" type="search" placeholder="Search ports and interfaces" aria-label="Search ports and interfaces">` : "";
    const inventory = count ? `<details class="pinfo iface-list"><summary>Interfaces (${count})</summary><div class="iface-results"></div></details>` : "";
    const html = `<b>${noEsc(n.label)}</b><div class="muted">${noEsc(NO_HUB_TYPE[n.hub_type] || "Hub")} · ${physicalCount} physical port${physicalCount === 1 ? "" : "s"}` +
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
      const stats = performance();
      results.innerHTML = matches.slice(0, 24).map((iface) => {
        const rows = observations().filter((r) => (r.context || {}).interface_id === iface.id && r.local_port == null);
        const readings = stats(iface.name || `if-index:${iface.if_index}`);
        return `<details><summary>${noEsc(iface.name || `Interface ${iface.if_index}`)}</summary>` +
          `<div class="muted">${noInterfaceDetails(iface, !readings)}</div>${readings}${noPortEvidence(rows, all)}</details>`;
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
      const attached = interfaces().filter((iface) => (iface.legacy_ports || []).includes(port.port));
      const readings = performance()(attached.length === 1 ? attached[0].name || `if-index:${attached[0].if_index}` : port.name);
      const details = attached.map((iface) => `<div class="muted">${noInterfaceDetails(iface, !readings)}</div>`).join("");
      let what;
      const rows = observations().filter((r) => r.local_port === port.port);
      if (port.targets.length) what = `<div class="muted">${port.uplink ? "Uplink in map layout" : "Associated map nodes"}</div>${port.targets.map(row).join("")}`;
      else if (port.macs && !rows.length) what = `<div class="muted">${port.macs} learned MAC address${port.macs === 1 ? "" : "es"}</div>`;
      else what = "";
      info.innerHTML = head + details + readings + what + (noPortEvidence(rows, all) || `<div class="muted">Connectivity unknown</div>`);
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
if (typeof module !== "undefined") module.exports = { NetOrbitCard, noLayoutKey, noPortTitle, netorbitLayout, netorbitBalloonLayout, netorbitTreeLayout, netorbitSeparate, netorbitLiveStatus, netorbitPortView, netorbitHasPorts, noSpeed, noSpeedText, noMinutes, netorbitFocus, noGroupFor, noHeight, netorbitZoomView, netorbitScanMode, netorbitScanText, shareModel, netorbitShareSvg, netorbitDraw, netorbitRevealNode, netorbitRevealGlobal, noPartialPath, noShareType, noFramePump, noPrivateMac, noLink, noParseFields, netorbitAtlasIndex, netorbitAtlasRows, netorbitAtlasPanels, noAtlasCollectionMessage, noAtlasDetail, noAtlasLinks, noGraphInspector, noGraphReach, noHealthInspector, noMeasure, noPerformanceGraph, noTraceResult, noNetworks, noNetworkPanels, noPerformanceFindings, netorbitEvidenceGraph, netorbitEvidenceLayout, netorbitEvidenceSvg, netorbitVirtualGraph };
console.info("%c NETORBIT %c " + NETORBIT_VERSION, "color:#0b1220;background:#34d399;font-weight:700", "color:#34d399");
