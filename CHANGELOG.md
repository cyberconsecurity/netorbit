# Changelog

## Unreleased

## 2026.12.0rc34

- When there are more alerts than Atlas keeps, open ones stay before closed ones, then the more severe, then the newer. The newest low-severity alerts were dropped first before.
- An open alert that is too old for the latest UTMStack read shows as "Was open" and is counted apart. Banners say when alert counts are a minimum.
- FortiGuard add-ons that are pending or not licensed are counted in a note instead of listed as missing protection. The services a firewall needs, such as IPS, still are.
- Security says how many capture outputs receive traffic now, as TAP/Monitoring does.

## 2026.12.0rc33

- Security starts with what to fix first: one line per device with its missing protections, why they matter and how urgent they are. A warning silenced in Zabbix stays listed as known.
- Repeated alerts about the same device share a line with their addresses, ports and count. The single alerts and their path traces are folded below.
- Security lists what the internet can reach, from the firewall's rules and port forwards, with the alerts seen against it. It also shows when the firewall's own management answers on an internet interface.
- FortiGate port forwards (`firewall/vip` and `firewall/vipgrp`) and interface management access are read. Nothing is written.
- FortiGate license and firmware warnings from Zabbix count as security, not operations, and are kept when silenced.

## 2026.12.0rc32

- Performance shows one line per device and trouble: what is wrong, since when, and whether it is getting worse against the same hour a week ago. A device that doesn't answer explains its other warnings. Licenses, services and similar warnings fold into their own list.
- Performance forecasts when a disk fills up from a week of history. Coverage and sensor tables fold to the bottom.
- Zabbix CPU, memory and disk use is averaged for the last hour, yesterday and a week ago with `history.get`. FortiGate `fgate.cpu.util` and `fgate.memory.util` items are read too.
- Open problems and use readings are stored before learned addresses, so a full store no longer drops them first.
- Virtual shows each running guest's CPU and memory use, and a container's disk use.
- Free memory reported as `vm.memory.size[pavailable]` is no longer read as memory in use.
- TAP/Monitoring starts with one line per TAP output: what it watches, where it goes, whether the receiving end gets traffic now, and the date each direction was last proven by a packet check. A dated check no longer drops out after 15 minutes.
- A sensor without an interface inventory reports the traffic of its cabled port, matched by the port name in the Zabbix item.
- A second list shows the firewall's links the TAP does not watch and how many devices are behind each.
- The FortiGate SPAN panel shows only when a SPAN is recorded.

## 2026.12.0rc31

- Wireless starts with one line per access point: how it connects back, how many devices it has, its weakest signal and how many are weak. A second list names the devices with a weak signal. Weak is below -75 dBm, or `wireless_limits.minimum_signal_dbm`.
- A mesh link has its own dotted line. It shared a color with wired uplinks the controller reports, so a cabled access point could look like a mesh one.
- Virtual shortens "Its guests are heard there" to "Likely" in the picture and joins adapters that read the same.

## 2026.12.0rc30

- Virtual lists every guest under its picture: state, networks, addresses, and the switch port each depends on. The picture shows hosts, ports and bridges, and a bridge opens to show its guests.
- A Proxmox port with no recorded cable shows the nearest switch port that hears it, or that hears the guests behind it, marked as likely.
- Logical lists the devices in the firewall's ARP table for a network Home Assistant doesn't scan, such as a DMZ.

## 2026.12.0rc29

- Logical no longer draws a diagram under its tables. The networks and access grid replace it, and the evidence list still holds every record.
- Logical folds the FortiSwitches' own networks into one line while nothing is on them, and lists switched-off VLANs that have no address.
- A device that didn't answer SNMP is asked again once a day instead of every hour. A scan you start by hand still asks every device.

## 2026.12.0rc28

- A dial-up FortiGate tunnel shows up while a peer is connected and "not connected" while none is, instead of down.
- Logical lists the firewall's networks that are switched off, and FortiSwitch port VLAN lists are read.

## 2026.12.0rc27

- Logical lists the firewall's networks with their addresses, VLAN and the devices on each, and shows which networks its rules let start a connection to which, read from the rules in order.
- Logical shows a FortiGate tunnel's live state, read from the FortiGate's tunnel status.
- A device whose old address another device now has, by the FortiGate's latest ARP table, no longer stays online on that device's ping replies.

## 2026.12.0rc26

- Overview keeps devices placed on the router by a person, a recorded cable or a controller there, instead of under "Location unknown".
- Physical counts an access point's Wi-Fi clients on its own box, which opens to list them, instead of a separate box with a line to each client.

## 2026.12.0rc25

- Add clients the UniFi controller lists on a hub of the map that the network scan can't reach, such as devices at another site, named as the controller names them. Clients with no IP address and interfaces Proxmox already lists are left out.
- Physical groups each access point's wireless clients under it as "Wi-Fi clients".

## 2026.12.0rc24

- A device a switch only hears on its port to its parent switch or firewall is placed behind that parent, not under the switch.
- A discovered device that turns out to be one of a hub's own interfaces leaves the map; the hub stands for it. Saved settings keep a device.
- Physical draws a device from the port a controller names, before a forwarding table entry, and drops a line heard on a port that leads to another switch or firewall when the device has a direct one. A switch that calls the same port 25 and 0/25 is matched.

## 2026.12.0rc23

- A device the controller names on a switch port that leads to another hub is placed behind that hub, so a camera behind an access point no longer moves between the access point and its switch.
- A device alone on a controller port can move to another branch of the map, but only on a report for its own interface: a virtual machine with interfaces on two networks keeps each where its own interface is.
- A discovered device nobody saved settings for leaves the map after 14 days unseen, and comes back when it is seen again. Hubs, saved devices and devices your monitoring server watches stay. Time Home Assistant spends off does not count.

## 2026.12.0rc22

- Overview places hubs where recorded cables, neighbor reports and controller uplinks put them, walking out from the gateway and each remote site, so a mesh access point sits under the access point it meshes to. A cable you record corrects a parent you locked.
- A device with a recorded cable to one hub is drawn on that hub (**Recorded cable**). A device the controller places on a switch further down the same branch moves there.
- In the tree layout, a provider router with nothing else attached is drawn between the Internet and the gateway.
- A managed FortiSwitch with no address shows online while the FortiGate reports it connected.

## 2026.12.0rc21

- A device in the FortiGate's current ARP table counts as online, so a laptop that blocks pings no longer shows offline. The same setting as for UniFi and Zabbix turns this off.
- A device that is off keeps the place on the map where it was last seen, instead of losing it after seven days.
- Where most devices are placed, the rest share one **Location unknown** group on the Overview instead of being split by type.
- Match a Proxmox host to the device a switch learned by the host's own bridge address, so Physical draws each host once, on its switch port.
- Physical draws Proxmox hosts on the switch ports that learned them, with their running guests behind them, and puts a device with no reported port behind the hub where the map already places it.
- A device allowed to sleep is gray and counted as **Asleep or off** while it does not answer, instead of red and offline.

## 2026.12.0rc20

- Overview counts a device as online when Zabbix reaches it, even if Home Assistant's own ping gets no reply. **Settings > Count devices your Wi-Fi or monitoring system sees as online** turns this off.
- A provider or remote site without an address shows an unknown state instead of offline.
- A switch or access point named in a verified cable keeps the role its controller reports, so the Wireless view follows a remote site's access points through that switch to its gateway.
- A remote site is drawn from its provider through its own gateway to its switches and access points, instead of starting at a switch.
- Treat a hardware address and a port name reported for the same end of one link as one port. This removes the false conflicts that RC19 showed on switch ports with an access point behind them.

## 2026.12.0rc19

- Show an access point or switch port named by its MAC address once when sources spell the address differently.
- Wireless follows the wired links between switches back to the gateway, instead of reporting no link for a switch that has one. A disputed uplink is drawn as conflicting.
- Physical draws mesh uplinks, names the Proxmox host a guest runs on, and marks devices at another verified site.
- Match a switch port advertised as `local Port 9` to its fixed port `0/9`, which removes false conflicts between the two names.

## 2026.12.0rc18

- Resolve the interfaces of a device bound to one Zabbix host by `Zabbix host ID` from the interface table it reports through Zabbix's SNMP interface items, when no other collector inventories it. Manual SPAN ports on such a device now resolve, so path tracing excludes the monitor port, and its interface metrics attach to named ports. An index or name reported inconsistently is left out.
- Retry a failed receiver read once, so a transient receiver error does not mark receipt stale for a full probe interval.
- Add a UTMStack 11 adapter to the Corelight receiver probe. It reads current receipt through the Elasticsearch log search, because UTMStack 11 has no Log Analyzer SQL API.

## 2026.12.0rc17

- Keep the RC16 Atlas journal retention budget within the 4 MiB snapshot limit. Save compact JSON and preserve essential topology, capture measurements and learned reachability ahead of bulk telemetry.
- Retain evidence fairly across devices. Show current snapshot omissions separately from evidence that was unavailable to carry forward after a restart.

## 2026.12.0rc16

- Group capture configuration and observations into expandable TAP and Corelight panels. Distinguish link state, interface ingress, application processing, directional verification and receiver receipt.
- Keep Corelight receiver receipt at sensor scope. Require supported, confirmed evidence for current measurement and publication indicators.
- Exclude verified SPAN destinations from both physical and routed forwarding candidates.

## 2026.12.0rc15.post3

- Compare Atlas topology changes against the last confirmed facts. Restart, storage limits, and incomplete collector pages no longer turn missing observations into topology changes. A successful complete poll can confirm removals. Learned reachability and expired observations age out without recording disconnects.
- Keep presence transitions and case-only device label changes out of topology history. Confirmed identity and topology changes still appear. The first complete discovery after upgrading establishes a new baseline.

## 2026.12.0rc15.post2

- Keep Zabbix event and problem pagination out of the Atlas topology change log. Monitoring and Security retain their event evidence, and Atlas continues to record topology and monitoring relationship changes within its existing limits.

## 2026.12.0rc15.post1

- Reconcile endpoint addresses by interface MAC. Use timestamped administrator observations and MAC-correlated LAN or controller evidence, retain competing current claims, and follow later DHCP changes.
- Keep unresolved addresses out of topology ownership, path endpoint matching, and IP-based Security attribution. Preserve device IDs, monitoring bindings, and the configured address fallback.


## 2026.12.0rc15

- Draw recognized consoles and smart-home switches as endpoints while preserving existing Home Assistant entities.
- Reconcile FortiSwitch status, fixed-slot port aliases and monitoring inventory without counting a physical socket twice. Preserve source-qualified indices and genuine identity conflicts.
- Keep verified TAP forwarding paths, LLDP observations and controller evidence distinct. Display confirmed intersite VPN relationships and show timestamped administrator VPN and SPAN observations with their own provenance.
- Correlate monitored infrastructure through available identity evidence. Keep reachable devices with missing attachment evidence visible without drawing a link.

## 2026.12.0rc14

- Preserve existing Home Assistant entity identities while improving device classification, canonical interface aliases, verified site and ISP handoff records, and wired and mesh attachment evidence.
- Retain manual Garland relationships in configuration backups. Trace paths through verified inline TAPs and keep learned reachability, replication, packet delivery, processing and receiver ingestion distinct.
- Show scoped Fortinet hardware-switch membership, addresses, FortiLink, routes and configured VPN peers. Leave operational VPN state unknown when the configured reads supply no session evidence.
- Report both FortiSwitch inventories with directional rates, exact cumulative counters, active discard rates and explicit gaps in Zabbix coverage. Keep unresolved NAT attribution visible in Security.
- Distinguish Corelight archive publication from collection coverage. Account for files that change during a read, unfinished active gzip, delayed archives and reboot intervals. The collector update uses the existing Zabbix template and item identities.

## 2026.12.0rc13

- Lay out Physical by infrastructure tier at readable scale. Collapse learned endpoints by attachment, retain port evidence and use verified inline TAP paths in forwarding candidates.
- Show reported FortiLink dependencies, VDOMs, zones, subnets, interfaces and routes in Logical. Identify gaps in VPN and other logical evidence.
- Open Performance on findings, with separate current readings and monitor history, device and port details, and optional troubleshooting topology.
- Open Security on detections. Show the observed communication, reporting sensor, event details and candidate forwarding paths while retaining unresolved NAT attribution.
- Preserve wired and mesh topology, bound expanded Virtual diagrams, separate current and last verified TAP observations, and show both build versions and collector maintenance in Atlas status.
- Keep gaming consoles out of network equipment classification. Preserve Zabbix service dependencies and leave conflicting hardware matches unresolved.

## 2026.12.0rc12

- Reconcile controller uplinks through verified inline TAPs. Show declared cable endpoints and group learned reachability with its port evidence.
- Distinguish observed addresses, address owners, NAT boundaries, original endpoints and sensors. Show sanitized event fields, unresolved attribution and administrative changes.
- Reconcile Zabbix monitoring objects by canonical identity and site. Keep service dependencies, multiple manual mappings and existing item IDs.
- Prioritize infrastructure in Physical and Performance and logical dependencies in Logical. Show wired and mesh uplinks in Wireless and retain graph and detail state across refreshes.
- Show exact cumulative interface totals, internal readings, combined RX/TX and available error and discard history. Display raw peaks beside plotted averages and let operators dismiss charts.
- Show the integration and card versions, mismatch status, last successful refresh and collector coverage in Basecamp.

## 2026.12.0rc11

- Publish reported FortiSwitch management addresses and canonical interfaces. Show correlated Zabbix traffic, utilization, speed, errors and discards by direction and sample freshness on ports and physical links. Keep aggregate readings with their logical interface.
- Distinguish negotiated link state and speed from configuration. Publish exact FortiSwitch totals and directional interval rates with source, freshness and continuity. Keep internal-interface activity in Performance.
- Keep tagged subscription and signature health separate from detections, and show planned replacement without suppressing an open problem.

## 2026.12.0rc10

- Share resolved device and interface endpoints between Atlas graphs and candidate paths. Keep original observations, device aliases, switch collection scope and interface conflicts available.
- Include verified inline TAPs in forwarding candidates, including across a WAN path. Report the reachable portion of an incomplete trace and keep capture delivery separate.
- Add an expandable Wireless mesh graph and explicit Performance scopes. Keep fit and actual-size navigation available. Keep selections and collapsed groups during collector updates.
- Display host-local execution separately from observed network communication. Show authentication outcomes, service, raw severity and operator-provided asset context without assigning authorization to a detection.
- Use the same receiving-interface evidence in the TAP diagram and status table. Display TAP output link state, RX, verified copies, processing and ingestion separately.

## 2026.12.0rc9

- Reconcile controller ports, access point MAC aliases, and FortiGate and managed-switch addresses. Preserve alternate claims and show the interfaces and evidence behind candidate paths.
- Trace forwarding candidates through virtual bridges, wireless links, inline TAPs and explicit WAN next hops. Display matching FortiGate policy configuration with its scope and freshness.
- Show reported communications as a directional Security graph with alert drill-down. Keep original event severity, rule and signature, action, result, workflow status and traffic disposition separate.
- Support the UTMStack 11.4.11 legacy contract alongside 11.4.8 and v12. Report unique alert counts, page coverage and truncation reasons.
- Show mapped capture interface status, recent RX evidence, guest ingress, processing telemetry and receiver ingestion independently. Use Zabbix metric cadence and Corelight source and publication status in Atlas.

## 2026.12.0rc8

- Reconcile infrastructure aliases and interface MACs across inventory, monitoring, and path traces. Resolve supported port aliases and let operators choose between ambiguous trace endpoints.
- Open Logical topology in expandable device and network groups. Fit the selected topology, show learned endpoint reachability and mesh uplinks, and keep virtual capture paths visible in their host lanes.
- Match graph summaries to current CPU readings. Show item cadence, metric provenance, and independent capture, processing, and receiver evidence.
- Add explicit UTMStack 11.4.8 and 12 selection with version-specific alert searches and more conservative correlation.
- Bound Corelight archive inspection around the usable measurement window. Separate delayed measurements, archive publication, inspection coverage, and exporter transport diagnostics in Zabbix.

## 2026.12.0rc7

- Reconcile shared identities from corroborated addresses and port observations. Preserve conflicting evidence and rank candidate paths across selected interfaces, VLANs, inline TAPs and wireless uplinks.
- Add the Logical graph, improve graph fit and navigation, and highlight candidate hops and detection endpoints.
- Show Zabbix active, suppressed and historical events separately. Add bounded UTMStack history and responsive charts with latency units and missing intervals.
- Track Corelight archive publication independently of measurement freshness. Preserve storage history and add restart-aware publication, Reporter and process telemetry.

## 2026.12.0rc6

- Redesign the Physical, Virtual, TAP/Monitoring, Wireless and Performance views around shared device identities, with named ports, readable routing and one line per link. Uncertain identities are labeled instead of guessed.
- Keep each UniFi config entry separate, so an offline controller no longer affects a healthy one.
- Virtual draws one lane per Proxmox host, from physical NIC to bridge to guest. TAP separates configured copies, capture cables, packet delivery and ingestion.
- Security shows only real detections, with endpoints, ports, times, severity and source. General Zabbix problems stay in Performance. Add optional read-only UTMStack 12 alerts.
- Performance adds a device and port inspector, on-demand history and a panel for mapping monitored hosts that were not matched.
- Name the exact Zabbix method a role does not allow, and document a least-privilege role.

## 2026.12.0rc5

- Add bounded Zabbix inventory, trigger association, event, numeric history and map reads. Show collection causes and performance and security overlays.
- Expand configured Proxmox membership, TAP capture evidence, UniFi port metadata and synchronized relationship navigation.
- Update the Corelight Zabbix 8.0 package with independent storage sampling, reboot-aware sensor telemetry, optional NTPsec and receiver freshness probes.

## 2026.12.0rc3 · Proxmox private CA

- Save an optional private CA certificate path for each Proxmox cluster. The collector uses a dedicated trust context for the configured CA and verifies the server certificate and hostname or IP.
- Surface invalid, missing and unreadable CA files in cluster options. If a saved CA file becomes unusable, the collector reports a failed read for that cluster.

## 2026.12.0rc2 · Network Atlas

- Draw Physical and TAP/Monitoring from normalized evidence, with interface labels, directional forwarding and copying, and separate capture cables.
- Support multiple isolated inline pairs and shared monitoring outputs within a single TAP chassis. Correlate management and cable endpoints against known devices and report unresolved references.
- Use the configured gateway as the Overview anchor. Attach FortiGate evidence to its verified identity and distinguish LLDP adjacency from operator-verified cabling.
- Preserve existing Overview layouts, counters, editing, search and saved placements. See the [RC2 acceptance guide](docs/ATLAS_RC.md).

## 2026.12.0rc1 · Network Atlas

### Added

- Physical topology evidence with read-only SNMP interface inventory, LLDP adjacency, FDB and VLAN reachability, manually verified cabling, aggregate membership and link utilization.
- FortiGate and FortiSwitch logical evidence, scoped routing, UniFi associations, Proxmox guest and host topology, Garland TAP and capture paths, and Zabbix monitoring.
- Atlas views for the existing Home Assistant card, device and interface search, VLAN and subnet filters, and expandable evidence.
- Private topology history and restart recovery, candidate path tracing, diagnostics, and redacted Home Assistant and MCP queries.

### Validation status

The candidate uses synthetic validation. Confirm source permissions, physical cabling, firmware compatibility, monitoring visibility and path behavior in an authorized live environment before deployment. See [the candidate checklist](docs/ATLAS_RC.md).

## 2026.11.7 (cyberconsecurity fork)

### Fixed
- **The FortiGate's ARP table is found on FortiOS 7.** 2026.11.6 asked for it at `monitor/system/arp`, which FortiOS 7 answers with 404, so subnets behind a FortiGate port stayed empty. NetOrbit now asks `monitor/network/arp` first and falls back to `monitor/system/arp`, and logs a warning (once) when neither answers.

## 2026.11.6 (cyberconsecurity fork)

### Added
- **Subnets behind a FortiGate port.** With *Network: Read* on the FortiGate token, NetOrbit also reads the FortiGate's ARP table. Devices on a subnet Home Assistant only reaches through the FortiGate (a Wi-Fi router plugged into its own FortiGate port, say) now get their MAC addresses even without UniFi, and when exactly one hub sits on that FortiGate port, its devices are drawn under it. Tapping the router shows that hub on its FortiGate port. Home Assistant's own ARP still wins on the subnets it is on.

### Fixed
- **A switch heard over LLDP is matched to the right hub.** A hub whose MAC was only close to the neighbour's could take the match ahead of the FortiSwitch that really was the neighbour; exact matches (serial, MAC, IP, name) now come first.

## 2026.11.5 (cyberconsecurity fork)

### Added
- **The FortiGate's own ports.** With *Network: Read* added to the FortiGate token's profile, tapping the router shows the FortiGate's physical ports (wan1, internal1, a, b...) with link state and speed, and each switch it hears over LLDP shows which FortiGate port it is on, such as the FortiSwitch on port *b*. Without that permission everything else still works. UniFi and other switches show up once LLDP reception is on for the FortiGate ports they plug into.

### Changed
- **The Tree layout goes by levels.** Every hub at one depth now sits at the same height across the whole map, so switches under the router line up even beside a very wide branch. Only end-of-line hubs (such as access points) wrap onto extra rows; a hub with its own branch stays on its level.
- **Offline colors escalate the usual way round.** A device that stops answering is now orange, and turns red once it has been gone `offline_minutes`, instead of red first and orange later. Legend, chips, lines and shared images follow.

## 2026.11.4 (cyberconsecurity fork)

### Added
- **Online by UniFi as well as by ping.** A device the UniFi Network integration heard from in the last 5 minutes, or an AP or switch it reports as connected, shows as online even when it ignores pings (Echo speakers in power save, some cameras). Pings still count as before. *Configure > Settings > Count devices your Wi-Fi system sees as online*, on by default; turn it off to go by pings alone.
- **FortiSwitches behind a FortiGate.** FortiLink-managed FortiSwitches don't answer SNMP, so NetOrbit can now read them from the FortiGate's REST API with a read-only token (*Configure > Settings > FortiGate address* and *token*). Each FortiSwitch becomes a hub under the FortiGate, or under the switch it hangs off (from the FortiLink and ISL links), devices are placed on the port the FortiGate saw them on, and tapping a FortiSwitch shows its ports with link speeds. Only GET requests; the token is never logged. A FortiSwitch you remove stays removed.

### Fixed
- **Diagnostics no longer include addresses or secrets from Settings.** The settings section copied every option it didn't know to leave out, so the other subnets added in 2026.11.3 appeared in the download. It now leaves out anything holding an address, password or token, and only says whether it is set.

## 2026.11.3 (cyberconsecurity fork)

### Added
- **Several subnets on one map.** *Configure > Settings > Other subnets to include* takes up to four more subnets (an IoT VLAN, say), swept with the main one and drawn on the same map, under the same switches and access points. For a subnet Home Assistant only reaches through the router, NetOrbit takes each device's MAC address from the UniFi Network integration's client list (where ARP has none), so those devices get names and land where they connect. Diagnostics list only the extra subnets' sizes.

## 2026.11.2 (cyberconsecurity fork)

### Fixed
- **Wireless devices land under the right UniFi access point.** NetOrbit now also reads the UniFi Network integration's own client list, so it knows which AP every wireless client is on even though Home Assistant creates most UniFi client trackers disabled. This matters most when several APs share a switch port (behind a Flex Mini, or a wireless bridge), where the MAC table can't tell their clients apart. An AP whose MAC NetOrbit learned differently from the controller's (Home Assistant on another VLAN) is matched by its IP instead. Read only: nothing is sent to the controller.

## 2026.11.1 (cyberconsecurity fork)

### Fixed
- **Busy hubs in the Balloon layout.** A hub with more devices than fit round it (60 on a core switch with hubs below it) now puts them on up to four close rings instead of one huge one that sent them across the card.
- **Busy hubs in the Tree layout.** A hub with many hubs below it wraps them onto rows about a card wide, with a clear lane for the line down, and its own devices spread into a wide grid instead of a tall column.

## 2026.11.0 (cyberconsecurity fork)

### Changed
- **Installs from source.** The fork no longer asks HACS or the Marketplace for a release zip, so a release installs whether or not GitHub Actions built `netorbit.zip`.

### Added
- **Offline colors.** A device or hub that stops answering turns red straight away, then orange once it hasn't been seen for an hour. The header chips and legend follow. Card options `offline_minutes` (default 60) and `offline_colors: false` (back to the classic yellow/red by the stale window).
- **Tree layout.** A third choice in the header switch (Radial | Balloon | Tree), or `layout: tree`. The router sits at the top, each hub below the one it connects through, and each hub's devices in a small grid under it, joined by square elbow lines. Every branch gets its own band of the map, so nothing overlaps.
- **No overlapping icons.** Every layout now finishes with a pass that pushes apart any icons that touch (the router stays put, hubs give way less than devices). On very busy radial maps the device ring splits into up to four tiers instead of two, and hubs keep clear of the innermost one.
- **Switch port view.** Tap a switch to see its ports like its front panel (odd above even): in use (colored by link speed), link up with nothing tracked, unknown devices behind it, down, and the uplink. Tap a port to light up the device or hub plugged into it and the line to it, with the rest of the map dimmed. NetOrbit reads each switch's port names, descriptions, speeds and link state over the same read-only SNMP it uses for MAC tables (`dot1dBasePortIfIndex`, `ifName`, `ifAlias`, `ifHighSpeed`/`ifSpeed`, `ifOperStatus`). Sensors gain `ports` (switches; not recorded in history), `port`, `port_name` and `port_speed`.
- **Lines colored by link speed** where the switch reports it: 10 Mb/s, 100 Mb/s, 1 Gb/s, 2.5–5 Gb/s and 10 Gb/s+, with a key in the legend. Lines to devices that aren't answering keep their status color. Card option `speed_colors: false` turns it off. The details popup and tooltip show the port and speed.
- **Tap a hub or device for its details.** Outside Edit layout, a tap opens a NetOrbit popup with the DNS name, IP, MAC, maker, the hub it connects through and how it was placed, when it was first and last seen, and any text you attached to it. *More info* still opens Home Assistant's own dialog. Admins get *Edit* there to change the name, *Managed by* and the extra fields.
- **Managed by and extra fields.** Every hub and device can carry a *Managed by* line (a link, or the name of another hub or device on the map, which the popup then jumps to) and up to 20 extra fields (`Label: value`). Set them from the details popup, the integration's *Edit* forms, the new `netorbit.update_device` service, `netorbit.update_hub`, or an AI assistant. Exports include them, and an import checks them the same way (anything that fails is left out and counted).
- **Prefer DNS and Bonjour names** (Settings, off by default). The name your network gives a device comes first, before names from other integrations, and replaces names NetOrbit made up for hubs, such as *Router*. Names you typed are kept. Every sensor now also carries the full DNS name as `fqdn`.
- **Balloon layout.** A Radial | Balloon switch in the card header. In the balloon layout every hub sits in the middle of its own ring of devices, and hubs below it branch away from it, each with room for everything under it. A chain of switches (one feeding the next) becomes a line of hubs instead of piling up beside the router, busy access points get a circle each, and the map is turned to fill the card's width. The card option `layout: balloon` makes it the card's layout, and `layout_toggle: false` hides the switch, so the card always shows its `layout`. A pick in the switch is remembered in that browser for that card only, and editing the card's options starts it again from its `layout`. The radial map is unchanged and stays the default. Share (image and video) uses whichever layout is on show; a balloon share gets a frame of the map's own shape (thanks @ninchistudios, #66).
- **Show one branch on its own.** Long-press a hub with something below it to see just that hub, the hubs under it and their devices, in either layout. The hub above the branch hangs off it in grey ("Up a level"): long-press it, or the middle hub, to go up a level. A row under the header also leads back up (Whole map, or any hub on the way). The counts in the header are for the branch on show (thanks @ninchistudios, #66).

### Fixed
- **The balloon layout could freeze the page** on a chain of hubs where a hub in the middle had more devices than fit round it (40 or so with a hub below it): it pushed the next hub millions of units out and ran out of memory. It now gives the devices a wider ring instead.
- The first change made in Settings after a restart was ignored when NetOrbit had saved something itself during its first sweep (a hub's MAC address, a DHCP move).
- Opening a second popup over the first (for example *Edit* from a device's details) no longer freezes the map until the page is reloaded.
- **A popup left open no longer freezes the map.** The map didn't redraw while a popup was open, so one left open (on a wall panel, say) stopped all updates until someone closed it. The details popup now updates along with the map, and every popup closes on a tap outside it, on Escape, and after two minutes without a touch; a tap on another device still opens that device's popup, and a form with unsaved changes stays open until you close it.
- A tooltip shown on a map redrawn under the mouse now appears next to the pointer, not in the corner of the card (thanks @ninchistudios, #66).

## 0.3.1

### Changed
- **Releases now carry `netorbit.zip`.** Each release attaches the integration as a zip, and HACS and the Marketplace install from it. This gives NetOrbit a download count in both stores. The count starts with the first release that has the zip and includes updates, so it runs higher than the number of users.

## 0.3.0

### Added
- **Grandstream GWN access points over SNMP.** NetOrbit reads the Wi-Fi client table (`GRANDSTREAM-GWN-MIB`) from Grandstream access points you have as hubs and places their clients under the access point they're connected to. Not yet tested on real Grandstream hardware, so reports are welcome (thanks @fluffymadness for the request and the MIB details, #18).
- **Rename a device from the card** (#24). In Edit layout, tap a device and use the Name field; empty it to go back to the automatic name. The name is saved by MAC address, so it follows the device across IP changes, and the device's sensor takes it too. The device menu now shows IP, MAC, maker and last seen even with `show_ip` off, notes when a private (randomized) MAC may not keep a name, and stays inside the map on small phones.

### Fixed
- **A device that leaves no longer stays online when DHCP hands its address to another device** (thanks @ninchistudios, #47). A ping reply now only counts for the device whose MAC answered, read from ARP, so the device that left goes offline and its alert fires. Hubs given a base MAC, devices behind a MAC-rewriting repeater, devices added by IP only and the Home Assistant host count as before.
- **A hub given by MAC now matches exactly** before a near MAC is considered, so access points bought together aren't confused (thanks @xlntech1, #41).
- **A mesh node that bridges through an access point** no longer sends that switch port's devices back to the switch once you lock its parent to the access point (thanks @xlntech1, #51).
- **Touching the map no longer swipes the dashboard to another view** while the map is zoomed in, in Edit layout or mid-pinch, on dashboards that swipe between views. At the whole map a sideways swipe still changes views (thanks @xlntech1, #31).
- **Assistant tools on Home Assistant 2026.10.** NetOrbit's AI assistant tools now answer in the format Home Assistant 2026.10 expects (thanks @xlntech1, #30). No more deprecation warning on every call, and they keep working after 2027.11, when the old format stops being accepted. Older Home Assistant versions work as before.
- **The assistant tool that undoes hand placement** (`netorbit_reset_placement`) is now marked destructive, since those placements can only be set again by hand (thanks @xlntech1, #52).
- **Saved videos start right away** and end without the long pause at the start and end (#29).

### Known issues
- **Devices that left before you upgraded may show online.** If a device left before 0.3.0 and its address has since gone to another device, it can stay online, because the #47 check needs an address saved by 0.3.0. To clear it, open the device under the integration's Configure menu and choose "Stop tracking and ignore this device", or call `netorbit.ignore_device`. This happens only once: devices that leave from now on go offline as #47 describes (thanks @ninchistudios, #65).

## 0.2.10

### Fixed
- The radar beam no longer swings around the whole card during the map reveal and "Replay scan animation". It now turns around the router, as on the live scan. The reveal moves the beam with a transform attribute, and a leftover CSS transform origin shifted the turn to the wrong point.
- The shared scan video (Share, Animation, Save video) no longer freezes after a second and then jumps ahead. The animation is now stepped one frame at a time at 30 frames per second, so a stall can pause the video but never skip ahead. Frames are handed to the recorder one by one, the first frame is held for half a second while the encoder starts, and the status line updates a few times a second instead of every frame. The video is about half a second longer.

## 0.2.9

### Added
- **Zoom and pan the map.** Pinch, double-tap or Ctrl/Cmd+scroll to zoom, drag to look around, or use the + and - buttons (thanks @xlntech1, #12). Turn it off with the card option `zoom: false`.
- **Card `height` takes any CSS length**, like `80vh` or `calc(100vh - 180px)`, so the map can fill a Panel view (thanks @ninchistudios, #11). Plain numbers still mean pixels.
- **First-scan animation on the card.** While the first scan on a new install runs, the card shows a radar sweeping around the router, a "Scanning N%" chip, and a pill at the bottom with how many devices it has found and what it's doing, updated live. When the map arrives it plays in once: the beam turns, hubs and devices pop in as it passes, links draw in, then the labels and the normal header come back. Later scans only add a small "Scanning..." chip before Edit layout. With reduced motion turned on, there's no beam or pulsing, the range rings stay still and the map fades in.
- **Share your map.** A Share button in the card header makes a PNG of the map (download, or copy where the browser allows) or a short video of the scan animation (mp4 where the browser can record it, otherwise webm). On phones and other browsers with a share sheet, the file opens in it instead of downloading. "Hide device names" is on by default: devices become "TV 1", "Camera 2" and so on, hubs show only their type, and the title becomes "My home network". IP and MAC addresses are never included, and devices waiting to be added and suggested hubs are left out. Turn the button off with the card option `show_share: false`.
- "Replay scan animation" in the Share popup plays the reveal again.
- Move a hub under another hub from the card: in Edit layout, tap the hub and pick Connected to. (#20)
- Scan progress on `sensor.netorbit_devices_online`: `scanning`, `scan_phase`, `scan_progress`, `found` and `first_scan_done`. They change a few times per scan, for the first scan and for the regular ones, and stay out of the history database (`first_scan_done` aside).

### Changed
- **Faster startup.** Home Assistant no longer waits for NetOrbit's network scan when it starts, so the "Waiting for integrations to complete setup: netorbit" message is gone. NetOrbit draws the map from what it saved and pings those devices, then runs the full scan (ping sweep, ARP, names, SNMP) in the background and updates the map when it's done. The hub tree from the last scan is saved too, so the map looks the same right after a restart.
- A brand new install finishes setup right away and fills the map once the first scan is done.

### Fixed
- The Home Assistant host itself now shows on the map (#10, reported by @ninchistudios). A machine never has an ARP entry for its own address, so it was never found. NetOrbit now adds the host from Home Assistant's network adapters when an adapter address is inside the watched subnet (a container on a Docker bridge network is skipped). It is named "Home Assistant" unless a hostname is known and gets the Home Assistant icon. The first scan after upgrading reports the host as a new device once. If you added the host by hand, that entry is kept and not doubled.
- A mouse button released just outside the map no longer leaves the map panning whenever the mouse moves over it.
- A Home Assistant update that arrives while you tap or press the map is drawn when you let go. Before, it waited for the next update.
- Ctrl+scroll zooms at the same speed in Firefox, which reports scroll in lines.
- Hubs with no IP (an unmanaged switch, or an access point in bridge mode) no longer turn red once the "not seen" window passes. NetOrbit can't ping them, so they now take their status from the devices behind them: green while anything behind them answers, red only once nothing behind them has been seen for the window, grey when nothing is behind them. Before, they went red (and fired `netorbit_device_stale`) a day after being added, whatever was behind them (thanks @ninchistudios, #22).

## 0.2.8

### Added
- **Internet node.** An Internet globe sits just above the router. Each ping round also pings two public DNS servers (1.1.1.1 and 8.8.8.8). It turns red ("Internet down") when neither answers for two rounds in a row while the router still answers, and grey when the router isn't answering either. Comes with `sensor.netorbit_internet` and `netorbit_internet_down` / `netorbit_internet_up` events. On by default; turn it off under Settings ("Show the internet on the map"), or hide just the node with the card option `show_internet: false`.

### Changed
- Devices you placed by hand are easier to spot in Edit layout: their circle fills blue and gets a pin badge, while the outline keeps its green, yellow or red status. Before, it was a small blue dot.

### Fixed
- You can change a hub's type from the card: in Edit layout, tap the hub and pick a Type (Switch, Access point, Mesh node or Hub). Before, the hub menu only offered rename and remove.
- 0.2.7 could move a wireless device to the router after a restart, when the switch next to the router had forgotten it but a switch further down still listed it on its uplink. Only switches plugged straight into the router count as proof that a device is wired to the router now; otherwise the device keeps its last placement.

## 0.2.7

### Fixed
- Making a device a hub (or removing a hub) places the devices behind it straight away. Before, the map waited for the next network scan, up to 5 minutes. NetOrbit now works the layout out again from the switch tables it already has.
- With SNMP, a device the switches only ever see on the port facing the router (plugged into the router itself, into an unmanaged switch on it, or on the router's own Wi-Fi) is placed under the router. Before, it stayed unplaced.

## 0.2.6

### Changed
- Moving a device is instant. After a drag (or Move to), the device is drawn under its new hub right away with a spinning blue "saving" ring until Home Assistant confirms. Before, nothing happened on screen for a second or two.
- Any change from the card, a service or an AI assistant redraws the map straight away from what NetOrbit already knows, and checks the network afterwards in the background. Before, every change waited for a full ping round, which takes a couple of seconds when some devices don't answer.

## 0.2.5

### Changed
- Dragging a device onto a suggested hub (the spinning pink ring) now asks "Make it a hub?" and, if you say yes, makes it a hub and moves the device under it in one step. Before, suggested hubs ignored the drop.
- The `confirm_hub` service takes an optional `assign` list of devices to place under the new hub.

## 0.2.4

### Fixed
- Map icons on Safari and in the iOS/iPadOS companion app sat away from their circles, like a second ring of loose icons. Icons are now drawn as part of the map itself, so every browser puts them in the same place.

Thanks to @mgeorgieff for tracking this down and fixing it in #2.

## 0.2.3

### Fixed
- On Home Assistant 2026.10 and older, the card could fail to load: the card picker showed a tile that spun forever, and a NetOrbit card said "Custom element doesn't exist". The card script sometimes loaded a moment before Home Assistant was ready and got lost. It now registers itself again once Home Assistant is ready.

### Changed
- When setup finishes, NetOrbit tells you the one remaining step: add the NetOrbit card to a dashboard. The README has a new "Add the map to a dashboard" section, including a full-screen Panel view.

## 0.2.2

### Security
- AI assistant tools that change the map now require a Home Assistant admin. Reading the map is still open to the assistant. Voice satellites and other callers with no user can't make changes.
- The assistant prompt tells the model to treat device names as data and never act on instructions inside them, since any device can pick its own name.
- Your custom SNMP community is only sent to hubs, suggested hubs and network-gear makers, not to every device on the network. SNMP v2c sends it unencrypted. Gear suggested during a scan is asked in the same scan.

Thanks to @ninchistudios for the review in #1.

## 0.2.1

### Fixed
- Drag and drop now judges the drop where you let go, so a quick flick onto a hub works.
- Google and Nest devices get an icon that exists (one was blank).
- Hub labels no longer overlap each other on busy maps.
- After an update, browsers load the new card right away instead of a cached copy.
- Uses the current Home Assistant field for a device's integration (the old one is deprecated and logged a warning on 2026.10).

## 0.2.0

First public release.

### Added
- Ready for the Home Assistant Marketplace (2026.11 and newer) as well as HACS: brand icon shipped with the integration, Marketplace categories, install docs for both.
- Hub detection: obvious network gear is added for you, likely gear is suggested with a one-tap confirm or dismiss.
- SNMP: reads managed switch MAC address tables to place wired and wireless devices automatically. Community is configurable and redacted from diagnostics.
- Controller placement from UniFi and Netgear/Orbi "connected AP" data.
- Three ways to place devices by hand: drag and drop on the card, paste a client list, or an AI assistant through Home Assistant's MCP Server and Assist.
- DHCP handling: everything is keyed by MAC, hubs follow their MAC to new IPs, devices added by IP switch to their MAC, IP change counts with DHCP reservation tips on the card.
- `netorbit.export_config` and `netorbit.import_config` to back up and restore your setup.
- Large networks fold quiet devices into "+N more" bubbles (`max_devices`, default 80). Problem devices and possible hubs always stay on the map.
- Devices are grouped by type until NetOrbit knows where they connect, using the name or, failing that, the maker.
- Names come from Home Assistant's device list (skipping entries that are just a MAC), device trackers, Ping sensors you already set up, the router's local DNS, and Bonjour.
- Possible hubs have their own color (pink), so they never look like "seen recently".
- Network simulator and browser tests covering hundreds of generated home networks.

### Changed
- Needs Home Assistant 2026.2 or newer.

## 0.1.0

- Initial version: ping sweep, ARP, radial card, events and blueprints.
