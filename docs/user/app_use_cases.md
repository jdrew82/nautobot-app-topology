# Using the App

This document describes common use-cases and scenarios for this App.

## Use-cases and common workflows

### Working with the Diagram

The toolbar finds nodes by name, switches between an organic and a hierarchical layout, zooms, and reloads the topology without moving its nodes. Double-click a node or link to open it in Nautobot.

The legend explains the types of lines that are on the diagram. Click its title to close or open it. **Download PNG** includes the legend while it is open.

**Add Device** adds a device that the filters leave out. It can also create a new device, and a cable between it and another device, if the user has permission to add them. Added devices become part of the address of the page and of saved views. To remove one, use the **Also show** filter.

### Saved Views

A saved view stores the filters and layers of a topology together with the positions of its nodes. Choose **Save as View** on the topology page to create one, and **Topology > Saved Views** to open, edit or delete them.

Nodes that are moved stay in place if the app's `allow_coordinates_saving` setting is enabled, the **Save Coordinates** option is on, and the user has permission to change topology views. The positions are saved in the view that is open. Without one, they are saved in the shared view named `default`.

### Power

The **Show Power** layer follows the power of the selected devices back to its source: from their power ports over PDUs and UPSs to the power feeds, and from panel to panel up to the utility or generator. Arrows point in the direction of the power flow.

Power feeds connect panels through their **destination panel**. A UPS can be a power panel of the type UPS or a device with power ports and outlets.

`nautobot-server populate_topology_demo` creates an example of both. Use `--no-power` to leave out the power data.

### BGP

The **Show BGP Sessions** layer draws the peerings of the [BGP Models app](https://docs.nautobot.com/projects/bgp-models/en/latest/). The option only appears if that app is installed and enabled.

![Cables and BGP sessions](../images/topology-bgp.png)

| Line | Meaning |
| ---- | ------- |
| Purple dashes | eBGP session, or one whose type is unknown because the user may not view the AS numbers |
| Green dashes | iBGP session |
| Gray dashes | Session that is disabled at one end or both |

The tooltip of a session shows the address or interface and the AS number of both ends, the status of the peering and its address families. This includes what an endpoint inherits from its peer group, peer group template or routing instance. Clicking the session opens the peering.

A peer without a routing instance, such as an internet provider, appears as its autonomous system. All sessions to the same autonomous system lead to the same icon.

Sessions to devices outside of the filter appear if **Show Neighbors** is on. These can be devices that are not directly connected, such as route reflectors.

Users need permission to view peerings, peer endpoints, BGP routing instances and autonomous systems. Without permission to view IP addresses, interfaces or address families, only the tooltip is shorter.

`nautobot-server populate_topology_demo` creates BGP sessions if the BGP Models app is installed. Use `--no-bgp` to leave them out.

### Comparing Cables with LLDP

**Compare with LLDP** shows where the documentation and the network disagree. It compares the connections in Nautobot with the LLDP neighbors that the devices report.

![Comparison of cables with LLDP neighbors](../images/topology-lldp.png)

| Line | Meaning |
| ---- | ------- |
| Green | Confirmed: documented, and seen by at least one end |
| Red dashes | Documented, but not seen. At least one end was read |
| Orange dashes and dots | Seen, but not documented |
| Gray | Documented, but neither end was read, or the user may not view all neighbors of the ends |

The comparison follows a connection from interface to interface, through patch panels. For the links that it draws, it replaces the cable and logical connection layers. Double-click a documented link to trace its path, or an undocumented one to see what the device reported.

With **Show Neighbors**, neighbors of the selected devices that are not in Nautobot appear with a question mark. **Topology > Discovered Neighbors** lists everything that devices reported.

Some differences are expected:

- Links to devices that do not send LLDP, such as many servers, count as not seen.
- A cable in another port than documented appears twice: as not seen, and as not documented.
- If the name of a port is not in Nautobot, such as when a device reports a MAC address, the link counts as confirmed if the documented connection leads to the right device.
- The comparison uses only the last report of each device, however old it is. The tooltip shows when that was.
- Names are matched when a report is saved. A device or interface that is added to Nautobot later matches after the next report.

Host names match device names with or without their domain, and interface names may be abbreviated. A name that fits several devices matches none of them.

#### Reading Neighbors from Devices

!!! warning
    This job is experimental. It has not been tried on real devices yet.

An administrator has to enable the job **Discover LLDP Neighbors** first. It reads devices over [NAPALM](https://napalm.readthedocs.io/) and changes nothing on them. Run it by hand or on a schedule. It needs:

- NAPALM, which can be installed with `pip install nautobot[napalm]`.
- A NAPALM driver on the platform of the devices.
- Credentials: a username and password of the access type *Generic* in the secrets group of a device, or the `NAPALM_USERNAME` and `NAPALM_PASSWORD` settings.
- The permission `dcim.napalm_read_device` for the user who runs it. Permissions on neighbor reports are not needed.

The job stops after 30 minutes. For a large network, run it for a part of the devices at a time or raise its time limits in Nautobot.

A device that cannot be read keeps its last report. Other tools can send reports through the [REST API](external_interactions.md#lldp-neighbors).

Users need permission to view neighbor reports and discovered neighbors to see the comparison. Neighbors of devices that they may not view do not appear.
