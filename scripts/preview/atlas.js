// A dense synthetic network for the Atlas views: index.html?s=atlas (or s=atlasquiet).
// Every address is from documentation ranges. No device here is real.
(function () {
  const now = () => new Date().toISOString(), old = (min) => new Date(Date.now() - min * 60e3).toISOString();
  const mac = (n) => "00:00:5e:00:53:" + n.toString(16).padStart(2, "0");
  const NET = "unifi_ports:main", WIFI = "unifi_wireless:main", PVE = "proxmox:lab", TAP = "tap:lab-tap";

  function scenario(options) {
    const states = {}, root = [], slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_");
    const row = (kind, source, a, ap, b, bp, context, extra) => Object.assign({ local_device: a, local_interface: ap, local_port: null, relationship_type: kind, source,
      observed_at: now(), freshness: "current", classification: "confirmed", remote_device: b, remote_interface: bp, context: context || {} }, extra || {});
    const put = (...args) => root.push(row(...args));
    const node = (key, label, attributes) => { const id = "sensor.netorbit_" + slug(label); states[id] = { entity_id: id, state: "online", attributes: Object.assign({ netorbit: true, label, node_key: key, last_seen: now(), placement: "snmp" }, attributes) }; return key; };
    const hub = (key, label, type, parent, ip, extra) => node("hub:" + key, label, Object.assign({ kind: "hub", hub_type: type, topology_role: type === "switch" ? "switch" : type === "access_point" ? "access_point" : "firewall",
      link: parent ? "hub:" + parent : null, ip, icon: { router: "mdi:router-network", switch: "mdi:switch", access_point: "mdi:access-point" }[type], interfaces: [] }, extra || {}));
    const dev = (n, label, parent, icon, extra) => node(mac(n), label, Object.assign({ kind: "device", topology_role: "endpoint", link: "hub:" + parent, ip: "192.0.2." + n, mac: mac(n), icon: icon || "mdi:laptop" }, extra || {}));
    const port = (name, index, up, speed, rx, tx, extra) => Object.assign({ id: "if-name:" + name, name, if_index: index, if_type: 6, oper_status: up ? 1 : 2, admin_status: 1, speed_mbps: speed, bridge_ports: [index], observed_at: now(), freshness: "current", source: "snmp_interfaces",
      traffic: rx == null ? null : { rx_bps: rx, tx_bps: tx, rx_utilization_pct: +(rx / speed / 1e4).toFixed(1), tx_utilization_pct: +(tx / speed / 1e4).toFixed(1) } }, extra || {});

    const fw = hub("gateway", "Edge firewall", "router", null, "192.0.2.1", { interfaces: [port("wan1", 1, true, 1000, 412e6, 88e6), port("lan1", 2, true, 10000, 1.2e9, 900e6), port("lan2", 3, true, 1000, 12e6, 3e6), port("dmz", 4, true, 1000, 640e6, 70e6), port("vlan20", 20, true, 1000, 1e6, 1e6, { if_type: 135 })] });
    const ports = (count, busy) => Array.from({ length: count }, (_, i) => port("Port " + (i + 1), i + 1, i % 5 !== 4, i < 2 ? 10000 : 1000, i % 5 === 4 ? null : (i === 3 && busy ? 910e6 : (i + 1) * 4e6), i % 5 === 4 ? null : (i + 1) * 1e6, i === 2 ? { alias: "Uplink to the attic" } : {}));
    const core = hub("core", "Core switch", "switch", "gateway", "192.0.2.2", { interfaces: ports(24, true) });
    const access = ["Office switch", "Workshop switch", "Attic switch", "Rack switch"].map((label, i) => hub(slug(label), label, "switch", "core", "192.0.2." + (3 + i), { interfaces: ports(16, false) }));
    const aps = ["Hallway AP", "Den AP", "Patio AP", "Attic AP", "Garage AP"].map((label, i) => hub(slug(label), label, "access_point", "core", "192.0.2." + (10 + i), { mac: mac(10 + i) }));
    const link = (a, ap, b, bp) => { put("protocol_adjacency", "snmp_lldp", a, ap, b, bp, { protocol: "lldp" }); put("protocol_adjacency", "snmp_lldp", b, bp, a, ap, { protocol: "lldp" }); };
    link(fw, "lan1", core, "Port 1");
    access.forEach((key, i) => link(core, "Port " + (i + 2), key, "Port 1"));
    // The controller repeats two of those links and is the only witness for the access points.
    put("controller_uplink", NET, access[0], "Port 1", core, "Port 2", { layer: "physical", speed_mbps: 10000 }, { classification: "inferred" });
    put("controller_uplink", NET, access[1], "Port 1", core, null, { layer: "physical", speed_mbps: 1000 }, { classification: "inferred" });
    aps.slice(0, 4).forEach((key, i) => put("controller_uplink", NET, key, null, access[i % 3], "Port " + (5 + i), { layer: "physical", speed_mbps: 1000 }, { classification: "inferred" }));
    put("controller_uplink", NET, aps[4], null, aps[2], null, { layer: "wireless" }, { classification: "inferred" });
    put("protocol_adjacency", NET, access[3], "Port 9", "printer-chassis", "eth0", { protocol: "lldp", system_name: "label-printer" }, { classification: "unknown" });
    put("identity_match", "atlas_identity", "printer-chassis", null, null, null, { layer: "identity", label: "label-printer", reason: "neighbor_not_on_the_map", candidates: [] }, { classification: "unknown" });
    put("unifi_device", NET, "unifi:" + mac(90), null, null, null, { layer: "physical", controller_name: "Shed switch", mac: mac(90), ip: "192.0.2.90", model: "Synthetic 24 PoE", device_role: "switch", connected: true, radios: [], networks: [], cpu_pct: 12, memory_pct: 48, uptime: 864000 });
    put("identity_match", "atlas_identity", "unifi:" + mac(90), null, null, null, { layer: "identity", label: "Shed switch", ip: "192.0.2.90", mac: mac(90), reason: "same_name_only", candidates: [access[3]] }, { classification: "unknown" });

    // Two inline pairs with shared outputs, one output without a cable and one unused output.
    const tapPort = (name, role, usage) => put("tap_port", "manual_tap", TAP, name, null, null, { layer: role === "network" ? "physical" : "monitoring", tap_id: TAP, model: "Synthetic TAP", reference: "Synthetic checklist", port_role: role, output_usage: usage, aggregation_configured: role !== "network" });
    ["1A", "1B", "2A", "2B"].forEach((name) => tapPort(name, "network"));
    [["M1", "replication_configured"], ["M2", "replication_configured"], ["M3", "replication_configured"], ["M4", "replication_configured"], ["M5", "unused"]].forEach(([name, usage]) => tapPort(name, "monitor_output", usage));
    const isp = "Provider router", shed = "unifi:" + mac(90), lab = (o) => Object.assign({ tap_id: TAP, reference: "Synthetic checklist" }, o);
    node("isp:provider", isp, { kind: "device", topology_role: "isp", link: "hub:gateway", ip: "198.51.100.1", icon: "mdi:web" });
    put("physical_cabling", "manual_tap", TAP, "1A", "isp:provider", null, lab({ layer: "physical", remote_device_resolution: "resolved" }));
    put("physical_cabling", "manual_tap", TAP, "1B", fw, "wan1", lab({ layer: "physical", remote_device_resolution: "resolved" }));
    put("physical_cabling", "manual_tap", TAP, "2A", fw, "lan2", lab({ layer: "physical", remote_device_resolution: "resolved" }));
    put("physical_cabling", "manual_tap", TAP, "2B", shed, "Port 1", lab({ layer: "physical", remote_device_resolution: "resolved" }));
    put("protocol_adjacency", "fortigate_lldp", fw, "lan2", shed, "Port 1", { protocol: "lldp" });
    for (const [a, b] of [["1A", "1B"], ["1B", "1A"], ["2A", "2B"], ["2B", "2A"]]) put("tap_forwarding", "manual_tap", TAP, a, TAP, b, lab({ layer: "physical" }));
    if (options.dense) {
      const outside = "backup-provider.example.test";
      put("physical_cabling", "manual_cabling", fw, "wan2", outside, "handoff", { layer: "physical", remote_declared: true, remote_reference: "Backup provider handoff" });
      put("controller_uplink", NET, shed, "Port 9", fw, "Controller uplink",
        { layer: "physical", inline_pair: [TAP, "2B", "2A"] }, { classification: "inferred" });
      link(access[3], "0/9", "printer-chassis", "eth0");
      const ap = states["sensor.netorbit_hallway_ap"].attributes;
      ap.interfaces = [port("uplink", 1, true, 1000, null, null, { mac: mac(210) })];
      put("protocol_adjacency", "snmp_lldp", access[0], "Port 5", aps[0], mac(210), { protocol: "lldp", site: "Main" });
      put("controller_uplink", NET, aps[0], "uplink", access[0], "Port 5", { layer: "physical", site: "Main" }, { classification: "inferred" });
      put("unifi_device", "unifi_ports:remote", "unifi:remote-ap", null, null, null,
        { layer: "physical", controller_name: "Remote site AP", device_role: "access_point", site: "Remote" });
      put("unifi_device", "unifi_ports:remote", "unifi:remote-switch", null, null, null,
        { layer: "physical", controller_name: "Remote site switch", device_role: "switch", site: "Remote" });
      put("controller_uplink", "unifi_ports:remote", "unifi:remote-ap", null, "unifi:remote-switch", "Port 6",
        { layer: "physical", site: "Remote" }, { classification: "inferred" });
      for (const [key, site] of [[fw, "main"], [aps[0], "main"], ["unifi:remote-ap", "remote"], ["unifi:remote-switch", "remote"]]) {
        put("site_membership", "manual_site", key, null, `site:${site}`, null, { layer: "logical" });
      }
      put("controller_uplink", NET, "unifi:remote-ap", "uplink", aps[0], null,
        { layer: "wireless", uplink_type: "mesh" }, { classification: "inferred" });
      dev(204, "Example console", "gateway", "mdi:gamepad-variant", {
        endpoint_type: "gaming", connectivity: "reachable_attachment_unresolved",
      });
    }
    const copies = [["1A", "1B", "M1"], ["1B", "1A", "M1"], ["1A", "1B", "M3"], ["1B", "1A", "M3"], ["1A", "1B", "M4"], ["1B", "1A", "M4"], ["2A", "2B", "M2"], ["2B", "2A", "M2"], ["2A", "2B", "M4"]];
    for (const [from, to, out] of copies) put("monitor_copy", "manual_tap", TAP, from, TAP, out, lab({ layer: "monitoring", observed_direction: { from, to } }));
    const host = (n) => `${PVE}:node:node-${n}`, guest = (id, kind) => `${PVE}:guest:${kind || "qemu"}:${id}`;
    const capture = (out, device, iface, tool, up) => put("monitor_cabling", "manual_tap", TAP, out, device, iface, lab({ layer: "monitoring", tool, remote_device_resolution: "resolved", remote_interface_resolution: "resolved", capture_link: up ? "up" : "unknown", capture_delivery: "unverified", capture_interface: { speed_mbps: 1000 } }));
    const sensor = dev(60, "Packet sensor", "core", "mdi:shield-search", { label: "Packet sensor" });
    capture("M1", host("a"), "enp1s0", "netmon", false); capture("M2", host("a"), "enp2s0", "netmon", true); capture("M4", sensor, "eth0", "corelight", true);
    put("capture_telemetry", "zabbix_items", host("a"), "enp1s0", null, null,
      { layer: "monitoring", tap_id: TAP, output: "M1", key: "net.if.get.operstate[enp1s0]", value: 6, stage: "operational_link", observation: "up" });
    put("capture_telemetry", "zabbix_items", host("a"), "enp1s0", null, null,
      { layer: "monitoring", tap_id: TAP, output: "M1", key: "net.if.in[enp1s0]", value: 24000, units: "bps", stage: "interface_ingress", observation: "observed" });
    const along = (out, a, ai, b, bi, vlan) => put("capture_path", `${PVE}:hosts`, a, ai, b, bi, { layer: "monitoring", tap_id: TAP, output: out, verification_status: "configured_path", vlan_id: vlan == null ? null : vlan });
    along("M1", host("a"), "enp1s0", host("a"), "vmbr8"); along("M1", host("a"), "vmbr8", guest(100), "net2");
    along("M2", host("a"), "enp2s0", host("a"), "vmbr9"); along("M2", host("a"), "vmbr9", guest(100), "net3");
    for (const [from, to, out] of [["1A", "1B", "M1"], ["1B", "1A", "M1"], ["2A", "2B", "M4"]]) put("capture_delivery", "manual_tap", TAP, out, TAP, from, { layer: "monitoring", tap_id: TAP, output: out, observed_direction: { from, to }, verification_status: "observed_at_capture" });
    put("application_ingestion", "zabbix_items", sensor, "eth0", null, null, { layer: "monitoring", tap_id: TAP, output: "M4", name: "Last event indexed", key: "corelight.export.last_received[utmstack]", value: Math.floor(Date.now() / 1000) - 40, verification_status: "receiver_confirmation" });
    put("visibility_gap", "manual_tap", TAP, "2B", null, null, { layer: "monitoring", observed_direction: { from: "2B", to: "2A" }, detail: "Verify this copied direction at the capture interface with an authorized packet observation." }, { classification: "unknown" });

    // Three hosts: a busy one, one with a bond and VLANs, and one that is stopped.
    const iface = (n, name, type, c) => put("virtual_host_interface", `${host(n)}:network`, host(n), name, null, null, Object.assign({ layer: "virtual", cluster: "lab", host: "node-" + n, interface_type: type, bridge_ports: [], bond_members: [] }, c));
    const member = (n, from, to, type) => put("virtual_bridge_membership", `${host(n)}:network`, host(n), from, host(n), to, { layer: "virtual", cluster: "lab", host: "node-" + n, member_type: type || "bridge", member_resolution: "resolved" });
    ["a", "b", "c"].forEach((n) => put("virtual_host", `${PVE}:hosts`, host(n), null, null, null, { layer: "virtual", cluster: "lab", name: "node-" + n, status_value: n === "c" ? "offline" : "online", ip: "192.0.2." + (70 + n.charCodeAt(0) - 97) }));
    [["eno1", true, 10000], ["enp1s0", true, 1000], ["enp2s0", true, 1000], ["enp3s0", false, null], ["wlp4s0", false, null]].forEach(([name, up, speed_mbps], i) => iface("a", name, "eth", { up, speed_mbps, mac: mac(120 + i) }));
    iface("a", "vmbr0", "bridge", { active: true, bridge_ports: ["eno1"], vlan_aware: true, addresses: ["192.0.2.70/24"] }); member("a", "eno1", "vmbr0");
    iface("a", "vmbr8", "bridge", { active: true, bridge_ports: ["enp1s0"] }); member("a", "enp1s0", "vmbr8");
    iface("a", "vmbr9", "bridge", { active: true, bridge_ports: ["enp2s0"] }); member("a", "enp2s0", "vmbr9");
    ["eno1", "eno2"].forEach((name, i) => iface("b", name, "eth", { up: true, speed_mbps: 10000, mac: mac(130 + i) }));
    iface("b", "bond0", "bond", { active: true, bond_members: ["eno1", "eno2"] }); member("b", "eno1", "bond0", "bond"); member("b", "eno2", "bond0", "bond");
    iface("b", "vmbr0", "bridge", { active: true, bridge_ports: ["bond0"], vlan_aware: true }); member("b", "bond0", "vmbr0");
    iface("b", "vmbr1", "bridge", { active: true, bridge_ports: ["usb0"] }); put("virtual_bridge_membership", `${host("b")}:network`, host("b"), "usb0", host("b"), "vmbr1", { layer: "virtual", cluster: "lab", host: "node-b", member_type: "bridge", member_resolution: "unresolved" }, { classification: "unknown" });
    put("physical_cabling", "manual_cabling", access[3], "Port 3", host("a"), "eno1", { layer: "physical" });
    put("physical_cabling", "manual_cabling", access[3], "Port 4", host("b"), "eno1", { layer: "physical" });
    const vm = (n, id, name, kind, nics, status) => {
      put("guest_placement", `${PVE}:guests`, guest(id, kind), null, host(n), null, { layer: "virtual", cluster: "lab", host: "node-" + n, vmid: id, name, kind: kind || "qemu", status: status || "running" });
      nics.forEach(([net, bridge, vlan, address], i) => put("virtual_interface", `${guest(id, kind)}:network`, guest(id, kind), net, host(n), bridge, { layer: "virtual", cluster: "lab", host: "node-" + n, bridge, vlan_id: vlan == null ? null : vlan, guest_name: kind === "lxc" ? "eth" + i : null, addresses: address ? [address] : [], mac: mac(140 + (id % 100)), bridge_resolution: "resolved" }));
    };
    vm("a", 100, "Flow monitor", "qemu", [["net0", "vmbr0", 10, "192.0.2.80/24"], ["net2", "vmbr8"], ["net3", "vmbr9"]]);
    ["Log store", "Home automation", "Metrics", "Reverse proxy", "Directory", "Backup"].forEach((name, i) => vm("a", 101 + i, name, "qemu", [["net0", "vmbr0", 20 + 10 * (i % 3), "198.51.100." + (20 + i) + "/24"]], i === 5 ? "stopped" : "running"));
    ["DNS one", "DNS two", "Wiki", "Git", "Photos"].forEach((name, i) => vm("b", 110 + i, name, "lxc", [["net0", "vmbr0", 30, "203.0.113." + (20 + i) + "/24"]].concat(i === 3 ? [["net1", "vmbr1"]] : []), i === 4 ? "stopped" : "running"));

    // Wireless clients. One of them is also listed by an old report.
    const bands = [["2.4 GHz", 6], ["5 GHz", 44], ["6 GHz", 37]], ssids = [["Lab", 10], ["Lab IoT", 30], ["Guests", null]];
    const clients = [];
    for (let i = 0; i < 34; i++) {
      const ap = aps[i % 5], key = dev(160 + i, ["Phone", "Tablet", "Laptop", "Camera", "Sensor"][i % 5] + " " + (i + 1), slug(["Hallway AP", "Den AP", "Patio AP", "Attic AP", "Garage AP"][i % 5]), ["mdi:cellphone", "mdi:tablet", "mdi:laptop", "mdi:cctv", "mdi:thermometer"][i % 5], { placement: "controller" });
      const [band, channel] = bands[i % 3], [ssid, vlan_id] = ssids[i % 3];
      clients.push(key);
      states["sensor.netorbit_" + slug(["Phone", "Tablet", "Laptop", "Camera", "Sensor"][i % 5] + " " + (i + 1))].attributes.relationship_evidence = [row("wireless_association", WIFI, key, null, ap, mac(200 + (i % 5)), {
        layer: "wireless", client_mac: key, ap_mac: mac(10 + (i % 5)), ssid, vlan_id, band, channel, signal_dbm: i % 7 === 6 ? null : -48 - i, retry_pct: i % 4 === 3 ? null : +(i / 3).toFixed(1), tx_rate_kbps: 400000 + i * 1000, rx_rate_kbps: 200000 })];
    }
    root.push(row("wireless_association", "unifi_wireless:spare", clients[0], null, aps[3], null, { layer: "wireless", client_mac: clients[0], ssid: "Lab" }, { freshness: "stale", observed_at: old(900) }));
    aps.forEach((key, i) => put("unifi_device", NET, key, null, null, null, { layer: "physical", controller_name: ["Hallway AP", "Den AP", "Patio AP", "Attic AP", "Garage AP"][i], mac: mac(10 + i), ip: "192.0.2." + (10 + i), model: "Synthetic AP", device_role: "access_point", connected: i !== 4, clients: 7,
      radios: i === 4 ? [] : bands.map(([band, channel], j) => ({ radio: "r" + j, band, channel, width_mhz: [20, 80, 160][j], clients: 2 + j, channel_utilization_pct: j === 2 ? null : 18 + 9 * j, retry_pct: 2.5 * (j + 1), tx_power_dbm: 18 + j })),
      networks: i === 4 ? [] : ssids.map(([ssid], j) => ({ ssid, band: bands[j][0], channel: bands[j][1], clients: 2 + j, up: true })) }));
    Array.from({ length: 12 }, (_, i) => dev(30 + i, ["Desktop", "Printer", "Console", "Player"][i % 4] + " " + (i + 1), ["office_switch", "workshop_switch", "rack_switch"][i % 3], "mdi:monitor"));
    dev(58, "Hall clock", "gateway", "mdi:clock", { placement: "none" });

    if (options.dense) for (let i = 0; i < 103; i++) {
      const parent = access[i % access.length], n = 100 + i;
      const endpoint = dev(n, `Lab endpoint ${i + 1}`, parent.slice(4), "mdi:laptop");
      put("mac_reachability", "snmp_fdb", parent, `Port ${4 + i % 8}`, endpoint, null,
        { mac: mac(n).toUpperCase(), vlan_id: 10 + i % 3 * 10 }, { classification: "inferred" });
    }

    // Monitoring: a healthy host, one with problems, an old one, and hosts Atlas cannot place.
    const monitored = (key, id, name, context, extra) => put("monitoring_host", "zabbix_hosts", key || "zabbix:host:" + id, null, "zabbix:host:" + id, null, Object.assign({ layer: "monitoring", host_id: id, name, technical_name: slug(name), monitoring_enabled: true, candidate_nodes: [], interfaces: [{ id: "1", ip: "192.0.2.250", use_ip: true, availability: "available" }], mapping_basis: key ? "identity" : null, url: "https://zabbix.example.test/" }, context), extra);
    const metric = (key, id, item, name, k, value, units, iface, context, extra) => put("monitoring_metric", "zabbix_items", key, iface || null, "zabbix:host:" + id, null, Object.assign({ layer: "monitoring", category: k.startsWith("corelight.") ? "application" : "operational", host_id: id, item_id: String(item), name, key: k, metric: k.split("[")[0], value, units, supported: true, sample_state: "fresh", status_value: null, interface_resolution: iface ? "resolved" : null, reported_interface: iface || null }, context), extra);
    const problem = (key, id, event, name, severity, category, context, extra) => put("monitoring_problem", "zabbix_problems", key, null, "zabbix:host:" + id, null, Object.assign({ layer: "monitoring", event_id: String(event), trigger_id: "9", name, severity, category, started_at: old(95), acknowledged: false, suppressed: false, url: "https://zabbix.example.test/event" }, context), extra);
    monitored(fw, "1", "Edge firewall"); monitored(core, "2", "Core switch"); monitored(access[0], "3", "Office switch"); monitored(sensor, "4", "Packet sensor"); monitored(guest(101), "5", "Log store");
    monitored(access[1], "6", "Workshop switch", { mapping_basis: "manual" });
    [[fw, "1", 31], [core, "2", 12]].forEach(([key, id, cpu], i) => { metric(key, id, 100 + i, "CPU utilization", "system.cpu.util", cpu, "%", null, { history: Array.from({ length: 12 }, (_, j) => [Date.now() / 1000 - 3600 + j * 300, cpu + 6 * Math.sin(j)]) }); metric(key, id, 110 + i, "Uptime", "system.uptime", 861000, "uptime"); });
    metric(core, "2", 120, "Port 4 incoming traffic", "net.if.in[ifHCInOctets.4]", 910e6, "bps", "Port 4", { utilization_pct: 91 });
    metric(core, "2", 125, "Port 4 outgoing traffic", "net.if.out[ifHCOutOctets.4]", 0, "bps", "Port 4");
    metric(core, "2", 121, "Port 4 incoming errors", "net.if.in.errors[ifInErrors.4]", 12.4, "pps", "Port 4");
    metric(core, "2", 122, "Port 4 outgoing discards", "net.if.out.discards[ifOutDiscards.4]", 3.1, "pps", "Port 4");
    metric(core, "2", 123, "vlan77 incoming traffic", "net.if.in[ifHCInOctets.77]", 1e6, "bps", null, { interface_resolution: "unresolved", reported_interface: "ifHCInOctets.77", interface_label: "vlan77" });
    metric(core, "2", 124, "Fan speed", "system.uptime[fan]", null, "", null, { supported: false, sample_state: "unavailable" });
    metric(access[1], "6", 130, "CPU utilization", "system.cpu.util", 44, "%", null, { sample_state: "stale" }, { freshness: "stale", observed_at: old(600) });
    metric(guest(101), "5", 140, "Used memory", "vm.memory.utilization", 71, "%", null, { usage: "memory", average_1h: 71, average_7d_ago: 70 });
    metric(guest(101), "5", 141, "FS [/data]: Space: Used, in %", "vfs.fs.dependent.size[/data,pused]", 93, "%", null, { usage: "disk", average_1h: 93, average_7d_ago: 88.8 });
    metric(core, "2", 142, "Memory utilization", "vm.memory.util[snmp]", 94, "%", null, { usage: "memory", average_1h: 94, average_1d_ago: 93 });
    problem(access[1], "6", 4, "ICMP Ping: Unavailable by ICMP ping", 4, "operational"); problem(access[1], "6", 5, "SNMP: No SNMP data collection", 2, "operational");
    problem(fw, "1", 6, "Service [Antispam]: License status is Expired", 3, "operational");
    problem(core, "2", 1, "Port 4 runs above 90% of its speed", 3, "operational"); problem(core, "2", 2, "Port 4 has a high error rate", 2, "operational", { acknowledged: true }); problem(guest(101), "5", 3, "Free disk space is low", 4, "operational");
    monitored(null, "20", "Old backup server", { mapping_reason: "no_device_with_this_address" }, { classification: "unknown" });
    monitored(null, "21", "Core switch spare", { mapping_reason: "several_devices_match", candidate_nodes: [core, access[3]] }, { classification: "conflicting" });
    monitored(null, "22", "Cloud probe", { mapping_reason: "host_reports_no_address", interfaces: [] }, { classification: "unknown" });
    if (options.dense) {
      monitored(null, "23", "Remote HTTPS probe", { reconciliation: "service_object", monitored_object_kind: "service", site: "Remote" }, { classification: "unknown" });
      monitored("unifi:remote-switch", "24", "Remote site switch", { reconciliation: "matched", monitored_object_kind: "device", site: "Remote" });
      const internal = { interface_id: "fortiswitch:fixture:internal", interface_kind: "logical", physical: false };
      put("interface_counters", "fortiswitch_status", core, "internal", null, null, { ...internal,
        counters: { rx_bytes: "18446744073709551615", tx_bytes: "9007199254740993" }, counter_rates: {} });
      for (const [key, available] of [[core, true], [access[0], false]]) {
        put("performance_inventory", "fortiswitch_status", key, null, null, null,
          { layer: "performance", measurement_state: available ? "available" : "unavailable", switch_connected: available ? true : null });
      }
      metric(core, "2", "195", "Interface Port 4: RX discards total", "net.if.in.discards.total[ifInDiscards.4]",
        9007199254740992, "packets", "Port 4", { measurement_kind: "cumulative_counter", direction: "rx", exact_value: "9007199254740993" });
    }
    const sen = (item, k, value, units, context, extra) => metric(sensor, "4", item, k, k, value, units || "", null, context, extra);
    sen(200, "corelight.boot.uptime_s", options.warm ? 400 : 93000, "s");
    [["zeek", 1], ["loss", options.warm ? 0 : 1], ["peer_loss", 2], ["suricata", 1], ["bridge", 4]].forEach(([name, value], i) => { sen(210 + i, `corelight.source.${name}.state`, value); sen(220 + i, `corelight.source.${name}.event_at`, name === "loss" && options.warm ? 0 : Date.now() / 1000 - 90, "unixtime"); });
    sen(230, "corelight.zeek_drop_percent", 0.02, "%"); sen(231, "corelight.loss_percent", 0.4, "%", options.warm ? { sample_state: "pre_reboot" } : {}, options.warm ? { freshness: "stale" } : {}); sen(232, "corelight.suricata_drop_percent", 0, "%");
    sen(240, "corelight.processes.state", null, "", { status_value: "incomplete", sample_state: "incomplete" }); sen(241, "corelight.process.worker.processes", 3); sen(242, "corelight.process.worker.rss_b", 1.6e9, "B"); sen(243, "corelight.process.worker.cpu_pct", 63, "%");
    sen(250, "corelight.storage.history_ready", options.warm ? 0 : 1); sen(251, "corelight.storage.growth", 2.1e8, "B"); sen(252, "corelight.storage.used", 4.1e10, "B");
    sen(260, "corelight.export.probe_state[utmstack]", null, "", { status_value: "fresh" }); sen(261, "corelight.export.last_received[utmstack]", Date.now() / 1000 - 40, "unixtime"); sen(262, "corelight.export.latency_s[utmstack]", 6, "s");
    if (options.dense) {
      monitored(sensor, "4", "Packet sensor", { corelight_reported_capabilities: ["archive_publication", "source_inspection"] });
      monitored(null, "44", "Second sensor", { corelight_reported_capabilities: ["receiver_probe"], monitored_object_kind: "sensor" });
      sen(263, "corelight.publication.zeek.state", null, "", { status_value: "on_schedule" });
      sen(264, "corelight.source.zeek.inspection", null, "", { status_value: "incomplete" });
      for (const [key, stage, observation] of [["corelight.publication.zeek.state", "archive_publication", "on_schedule"],
        ["corelight.source.zeek.inspection", "inspection_completeness", "incomplete"]]) {
        put("capture_telemetry", "zabbix_items", sensor, null, null, null,
          { layer: "monitoring", tap_id: TAP, output: "M4", key, stage, observation });
      }
    }

    // Security detections from two sources, and a control problem that is not a detection.
    const detection = (id, c, extra) => put("security_detection", c.source || "utmstack_alerts", c.source_node || c.destination_node || "detection:utmstack:" + id, null, c.source_node ? c.destination_node || null : null, null, Object.assign({ layer: "security", provider: "utmstack", record_id: id, reason: null, protocol: "TCP", direction_basis: "address_scope", workflow_status: "Open", disposition: null, active: true, first_seen: old(80), last_seen: old(12), source_match: c.source_node ? "current IP address" : null, destination_match: c.destination_node ? "current IP address" : null, providers: ["utmstack"], report_count: 1, reports: [], reported_by: "sensor · packet-sensor" }, c), extra);
    if (!options.quiet) {
      detection("a1", { name: "Remote code execution attempt", reason: "Initial access · T1190", severity_label: "high", severity_rank: 3, source_ip: "203.0.113.50", source_port: 51514, destination_ip: "198.51.100.20", destination_port: 443, destination_node: guest(101), direction: "inbound", providers: ["utmstack", "zabbix"], report_count: 2,
        reports: [{ provider: "utmstack", record_id: "a1", name: "Remote code execution attempt", severity_label: "high", started_at: old(80) }, { provider: "zabbix", record_id: "7", name: "IDS: exploit signature", severity_label: "high", started_at: old(78), url: "https://zabbix.example.test/event" }] });
      detection("a2", { name: "Repeated failed sign-in", reason: "Credential access", severity_label: "medium", severity_rank: 2, source_ip: "192.0.2.31", source_node: mac(31), destination_ip: "198.51.100.20", destination_port: 22, destination_node: guest(101), direction: "internal" });
      detection("a3", { name: "Beacon to a rare host", severity_label: "low", severity_rank: 1, source_ip: "192.0.2.33", source_node: mac(33), destination_ip: "203.0.113.77", destination_port: 8443, direction: "outbound", active: false, workflow_status: "Completed", disposition: "false positive" });
    }
    if (options.dense) {
      detection("nat1", { name: "Unattributed connection", severity_label: "medium", severity_rank: 2, source_ip: "198.51.100.1",
        source_address_owner: fw, source_nat_boundary: fw, source_match: "Unresolved attribution at the NAT boundary", destination_ip: "203.0.113.240" });
      detection("nat2", { name: "Unrelated gateway peer", severity_label: "low", severity_rank: 1, source_ip: "198.51.100.1",
        source_address_owner: fw, source_nat_boundary: fw, source_match: "Unresolved attribution at the NAT boundary", destination_ip: "203.0.113.241" });
    }
    problem(fw, "1", 50, "Intrusion signatures are 9 days old", 2, "security_control");

    // Logical evidence, enough for the list.
    [10, 20, 30].forEach((vlan) => put("interface_configuration", "fortigate_interface_config", fw, "vlan" + vlan, null, null, { layer: "logical", vlan_id: vlan, parent_interface: "lan1", address: `198.51.100.${vlan}/28`, zone: "inside", configured: true }));
    put("route", "fortigate_routes", fw, "wan1", "isp:provider", null, { layer: "logical", subnet: "0.0.0.0/0", gateway: "198.51.100.1" });
    if (!options.quiet) {
      put("interface_configuration", "fortigate_interface_config", fw, "wan1", null, null, { layer: "logical", role: "wan", admin_status: "up", address: "198.51.100.20/24", admin_access: ["https"] });
      put("policy_relationship", "fortigate_policies", fw, null, null, null, { layer: "logical", policy_id: 40, policy_order: 90, name: "Web in", source_interfaces: ["wan1"], destination_interfaces: ["vlan20"], policy_action: "accept", policy_status: "enable",
        policy_limits: ["destination"], policy_services: [], forwards: [{ interface: "wan1", addresses: ["198.51.100.21"], protocol: "tcp", external_port: "443", port: "8443" }] });
    }
    if (options.dense) for (let i = 0; i < 310; i++) put("route", "fortigate_routes", fw, "wan1", null, null, {
      layer: "logical", subnet: `198.18.${Math.floor(i / 64)}.${i % 64 * 4}/30`, gateway: "198.51.100.1",
    });
    if (options.dense) {
      put("interface_configuration", "fortigate_interface_config:branch", fw, "branch-lan", null, null,
        { layer: "logical", vdom: "branch", interface_type: "aggregate", fortilink: true, addresses: ["203.0.113.1/27"] });
      put("hardware_switch_membership", "fortigate_hardware_switches:branch", fw, "branch-member", fw, "branch-switch",
        { layer: "logical", vdom: "branch", vrf: 3, configured: true });
      put("vpn_tunnel", "fortigate_ipsec_config:branch", fw, "site-tunnel", null, null,
        { layer: "logical", vdom: "branch", bound_interface: "branch-lan", peer_gateway: "203.0.113.254", configured: true, operational_state: "unknown" });
      put("interface_configuration", "fortigate_interface_config:branch", fw, "Branch VPN", null, null,
        { layer: "logical", vdom: "branch", interface_type: "tunnel", addresses: ["203.0.113.33/30"] });
      put("zone_membership", "fortigate_zones:branch", fw, "Branch VPN", null, null, { layer: "logical", vdom: "branch", zone: "VPN zone" });
      put("route", "fortigate_ipv4_routes:branch", fw, "Branch VPN", null, null,
        { layer: "logical", vdom: "branch", subnet: "198.51.100.128/25", gateway: "203.0.113.34" });
      put("interface_inventory", "fortiswitch_status", core, "Port 1", null, null,
        { fortilink_parent: fw, fortilink_interface: "branch-lan", vdom: "branch", physical: true });
    }

    const status = (value, reasons, label) => ({ status: value, last_attempt_at: now(), last_success_at: value === "failed" ? old(4000) : now(), reasons: reasons || [], label });
    const top = states["sensor.netorbit_edge_firewall"].attributes;
    top.relationship_evidence = root;
    top.topology_collections = { [NET]: status("success", [], "Main site"), "unifi_ports:spare": status("failed", ["controller_disconnected"], "Spare controller"), [WIFI]: status("success", [], "Main site"), "unifi_wireless:spare": status("failed", ["controller_disconnected"], "Spare controller"),
      zabbix_hosts: status("success"), zabbix_problems: status("success"), zabbix_history: status("failed", ["method_not_allowed_by_role"]), zabbix_events: status("failed", ["method_not_allowed_by_role"]), zabbix_maps: status("success", ["no_maps_shared"]) };
    if (options.dense) {
      states["sensor.netorbit_core_switch"].attributes.topology_collections = {
        zabbix_hosts: top.topology_collections.zabbix_hosts,
      };
      top.topology_collections.zabbix_items = status("partial", ["inventory_sweep_in_progress"]);
    }
    if (!options.quiet) top.topology_collections.utmstack_alerts = status("success");
    states["sensor.netorbit_devices_online"] = { entity_id: "sensor.netorbit_devices_online", state: "60", attributes: { netorbit: true, kind: "summary",
      backend_version: "2026.12.0rc32", last_refresh: "2026-01-01T00:00:00+00:00",
      stale_hours: 24, mode: "manual", config_entry_id: "preview", suggested_hubs: [], new_devices: [] } };
    return states;
  }
  Object.assign(window.NETORBIT_SCENARIOS, { atlas: scenario({}), atlasdense: scenario({ dense: true }), atlasquiet: scenario({ quiet: true, warm: true }) });
})();
