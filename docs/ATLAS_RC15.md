# NetOrbit RC15 installation and production acceptance

RC15 uses the Home Assistant application package. The Corelight collector and Zabbix template use the RC14 versions. Production changes require an approved window.

## Install and roll back

1. Verify the release with `sha256sum --strict -c SHA256SUMS.txt`. Keep the verified RC14 bundle and a consistent backup of Home Assistant configuration, dashboards, entity registry, recorder, Atlas storage and `/config/netorbit/certs/`.
2. Stop Core. Move the current `/config/custom_components/netorbit/` to a protected location outside `custom_components`. Extract `netorbit.zip` into a fresh integration directory or run `tar -xf netorbit-2026.12.0rc15.tar -C /config/custom_components/`. On HAOS, use `ha core stop` and `ha core start` from a supported shell. Verify that the manifest sits directly inside `netorbit/`.
3. Start Core and reload the dashboard. Confirm both build versions, existing entity IDs, options, manual relationships, certificate-backed access, recorder and Atlas history. Review the NetOrbit logs.
4. To roll back, stop Core and replace only the application directory with the verified RC14 package. Restart and verify both build versions and access to retained history.

## Minimal configuration corrections

Choose existing entries before creating a new record. Use the LAN management IP, AP MAC, FortiSwitch serial, or existing node key only after confirming ownership against the site's private records. Use ISO 8601 timestamps with timezone offsets.

| Discrepancy | Supported correction or check |
| --- | --- |
| Console and electrical switch classified as infrastructure | If product evidence is absent from Home Assistant, set the existing node's `Topology role` to `endpoint`. Preserve the entity and its existing placement. For genuine switches, keep the network role and corroborating bridge or controller evidence. |
| Addressless ISP handoff | Add or reuse an addressless hub with `Topology role = isp`. In the existing Garland configuration, bind the verified ISP-facing TAP port to that hub's exact key. The ISP socket may be omitted if unknown. Bind the opposite TAP port to the existing firewall key and its reported WAN interface. Record the verified forwarding direction and cable timestamps. |
| FortiSwitch hierarchy and duplicate port count | Compare the existing device and monitored host identities using the FortiSwitch serial, management IP and reported ISL or FortiLink ports. Confirm one inventory row per socket. Preserve disagreement when two sources report incompatible hardware identities. |
| Interface aliases and indices | Use the current canonical socket name or a qualified reference such as `snmp_interfaces:if-index:303`. Set the `Zabbix interfaces` field to a value such as `0/3=port3` only if the operator verifies that pair. Reused index numbers in other sources remain distinct. |
| Local and remote sites | On the existing remote firewall, set `Topology role = remote gateway`, `Site = <remote site>`, and `Site verified at = <timestamp>`. Set the corresponding verified site on the local gateway. Attach explicit verified site records to any downstream device whose current topology cannot resolve a unique site. |
| Intersite VPN | On the existing local gateway, set `VPN peer` to the remote node key, `VPN interface` to the verified tunnel name when known, and `VPN verified at` to the configuration check time. For an operator-observed session, also set `VPN observed state` to `up` or `down` and `VPN observed at` to the observation time. The recorded observation has its own timestamp. |
| Administrator-confirmed SPAN | On the existing firewall, set `SPAN source`, `SPAN destination`, `SPAN direction` (`rx`, `tx`, or `both`) and `SPAN verified at` from the private operator record. Keep the API coverage entry separate. A SPAN declaration establishes no observed packet delivery. |
| Wired and mesh uplinks and learned reachability | Compare the loaded controller's existing fields and timestamps. Wired ports, mesh parentage, wireless client associations and learned addresses have different evidence roles. Supply verified cable records only for directly inspected socket pairs. |
| Duplicate names in Garland and false inline conflicts | Use the existing canonical node key in each Garland cable record. If an independently verified hostname is needed, add it to the owner's `Hostname aliases`. Match the complete TAP input, forwarding direction and output chain against the cable record. Keep incompatible observations visible for operator review. |
| Monitored infrastructure with unknown attachment | If safe automatic matching remains unresolved, set the existing device's `Zabbix host ID` field to the numeric ID of the verified monitoring object. Add `Topology role` for a tracked controller if its infrastructure role is known. A matched monitoring object or positive reachability sample can exist without an attachment. |

Recheck the RC14 production acceptance list for device, interface and cable identities, WAN and VPN evidence, FortiSwitch and Zabbix samples, Corelight processing, independent receiver receipt and incident attribution. Record any unavailable source fields, conflicting bindings and operator observations privately.
