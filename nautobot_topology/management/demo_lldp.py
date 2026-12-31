"""Demo data for the comparison with LLDP, on top of the demo sites and their cables.

Most devices report exactly what is cabled. These do not:

- nyc-dc1-spine-2 and nyc-dc1-leaf-4 do not see each other.
- nyc-dc1-leaf-1 and nyc-dc1-leaf-2 have a link that is not documented.
- nyc-dc1-leaf-3 has a neighbor that is not in Nautobot.
- lax-dc1-border-2 and lax-dc1-leaf-4 were never read. The spines still confirm their links.
"""

from collections import defaultdict

from django.contrib.contenttypes.models import ContentType
from nautobot.dcim.models import CablePath, Device, Interface

from nautobot_topology.neighbors import Neighbor, save_report

MISSING = {"nyc-dc1-spine-2", "nyc-dc1-leaf-4"}
UNDOCUMENTED = (("nyc-dc1-leaf-1", "Ethernet48"), ("nyc-dc1-leaf-2", "Ethernet48"))
UNKNOWN = ("nyc-dc1-leaf-3", "Ethernet47", "nyc-dc1-oob-switch", "Gi0/24", "00:00:5e:00:53:2a")
NEVER_READ = {"lax-dc1-border-2", "lax-dc1-leaf-4"}
ROLES = ("Spine", "Leaf", "Border Router")


def create_demo_reports():
    """Create the LLDP reports of the demo devices and return their number."""
    devices = {
        device.name: device for device in Device.objects.filter(tags__name="topology-demo", role__name__in=ROLES)
    }
    interfaces = Interface.objects.filter(device__in=devices.values()).select_related("device").in_bulk()
    interface_type = ContentType.objects.get_for_model(Interface)
    paths = CablePath.objects.filter(
        origin_type=interface_type,
        origin_id__in=interfaces,
        destination_type=interface_type,
        # The demo devices can also have cables to others.
        destination_id__in=interfaces,
        is_active=True,
    )

    seen = defaultdict(list)
    for origin, destination in paths.values_list("origin_id", "destination_id"):
        local, remote = interfaces[origin], interfaces[destination]
        if {local.device.name, remote.device.name} != MISSING:
            seen[local.device.name].append(Neighbor(local.name, f"{remote.device.name}.example.com", remote.name))
    for (device, port), (remote_device, remote_port) in (UNDOCUMENTED, UNDOCUMENTED[::-1]):
        seen[device].append(Neighbor(port, remote_device, remote_port))
    seen[UNKNOWN[0]].append(Neighbor(*UNKNOWN[1:]))

    count = 0
    for name, device in devices.items():
        if name not in NEVER_READ:
            save_report(device, seen[name], source="Demo data")
            count += 1
    return count
