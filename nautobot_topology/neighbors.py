"""Stores LLDP neighbors and matches them with devices and interfaces in Nautobot."""

import ipaddress
import re
from dataclasses import dataclass

from django.db import connection, transaction
from django.db.models import Prefetch, Q
from django.db.models.functions import Lower
from django.utils import timezone
from nautobot.apps.constants import CHARFIELD_MAX_LENGTH
from nautobot.dcim.models import Device, Interface
from netutils.interface import canonical_interface_name

from nautobot_topology.models import DiscoveredNeighbor, NeighborReport


@dataclass(frozen=True)
class Neighbor:
    """A neighbor as a device describes it."""

    local_port: str
    remote_host: str = ""
    remote_port: str = ""
    remote_chassis_id: str = ""

    @classmethod
    def clean(cls, **values):
        """Return a neighbor with values that fit the database."""
        # PostgreSQL does not store NUL characters.
        return cls(
            **{
                name: str(value or "").replace("\x00", "").strip()[:CHARFIELD_MAX_LENGTH]
                for name, value in values.items()
            }
        )


def with_viewable_matches(neighbors, user):
    """Prefetch the interface, remote device and remote interface that each neighbor matches, if the user may view them.

    Each neighbor gets the attributes `viewable_interface`, `viewable_remote_device` and `viewable_remote_interface`.
    """
    devices, interfaces = Device.objects.restrict(user, "view"), Interface.objects.restrict(user, "view")
    # Nautobot's views can apply this twice, but a queryset cannot have the same attributes twice.
    return neighbors.prefetch_related(None).prefetch_related(
        Prefetch("interface", queryset=interfaces, to_attr="viewable_interface"),
        Prefetch("remote_device", queryset=devices, to_attr="viewable_remote_device"),
        Prefetch("remote_interface", queryset=interfaces, to_attr="viewable_remote_interface"),
    )


def lock_devices(pks, neighbors):
    """Wait for other reports of the devices to be saved. Holds the locks until the end of the transaction.

    Saving a neighbor makes the database lock the device that it matches, so two devices that report each other at the
    same time could cause a deadlock.
    """
    # PostgreSQL has a lock that does not conflict with the one for a matching device.
    weaker = connection.features.has_select_for_no_key_update
    if not weaker:
        # MySQL does not have it, so lock the matching devices from the start.
        matches = find_devices({neighbor.remote_host for neighbor in neighbors})
        matches = {device.pk for device in matches.values()}
        # A port of a virtual chassis can belong to another member than the one with the host name.
        members = Device.objects.filter(virtual_chassis__master__in=matches).values_list("pk", flat=True)
        pks = {*pks, *matches, *members}
    # The same order everywhere prevents deadlocks.
    list(Device.objects.select_for_update(no_key=weaker).filter(pk__in=pks).order_by("pk").values_list("pk", flat=True))


@transaction.atomic
def save_report(device, neighbors, source="", collected=None):
    """Replace what is known about the neighbors of a device."""
    lock_devices([device.pk], neighbors)
    report = NeighborReport.objects.filter(device=device).first() or NeighborReport(device=device)
    report.collected = collected or timezone.now()
    report.source = source[:100]
    report.validated_save()

    neighbors = list(dict.fromkeys(neighbors))
    devices = find_devices({neighbor.remote_host for neighbor in neighbors})
    ports = {match.pk: _Ports(match) for match in set(devices.values())}
    local_ports = _Ports(device)

    # Keep the rows of neighbors that are still there, because saved views refer to them.
    existing = {
        Neighbor(row.local_port, row.remote_host, row.remote_port, row.remote_chassis_id): row
        for row in report.neighbors.all()
    }
    for neighbor in neighbors:
        row = existing.pop(neighbor, None) or DiscoveredNeighbor(report=report, **vars(neighbor))
        row.interface = local_ports.find(neighbor.local_port)
        row.remote_device = devices.get(neighbor.remote_host)
        row.remote_interface = None
        if row.remote_device:
            row.remote_interface = ports[row.remote_device.pk].find(neighbor.remote_port)
        if row.remote_interface:
            # In a virtual chassis, the port can belong to another member than the one with the host name.
            row.remote_device = row.remote_interface.parent
        row.validated_save()
    report.neighbors.filter(pk__in=[row.pk for row in existing.values()]).delete()
    return report


def host_names(host):
    """Return the full and the short form of a host name, in lower case."""
    # Cisco Nexus switches append their serial number in parentheses.
    full = re.sub(r"\(.*\)$", "", host).strip().rstrip(".").lower()
    try:
        ipaddress.ip_address(full)
    except ValueError:
        return full, full.split(".")[0]
    return full, full


def find_devices(hosts):
    """Map each host name to the device that it matches. Leave out names that are unknown or ambiguous."""
    names = {host: host_names(host) for host in hosts}
    names = {host: forms for host, forms in names.items() if all(forms)}
    if not names:
        return {}
    query = Q(lower_name__in={form for forms in names.values() for form in forms})
    for _, short in names.values():
        query |= Q(lower_name__startswith=f"{short}.")
    candidates = list(Device.objects.annotate(lower_name=Lower("name")).filter(query))

    found = {}
    for host, (full, short) in names.items():
        # Prefer the same name, then a device without the domain, then one with a domain that the host left out.
        levels = [
            [device for device in candidates if device.lower_name == full],
            [device for device in candidates if device.lower_name == short],
            [device for device in candidates if full == short and device.lower_name.startswith(f"{short}.")],
        ]
        best = next((level for level in levels if level), [])
        if len(best) == 1:
            found[host] = best[0]
    return found


class _Ports:  # pylint: disable=too-few-public-methods
    """Finds the interfaces of a device by the names that LLDP reports."""

    def __init__(self, device):
        """Load the interfaces, including those of modules. Those of a virtual chassis belong to its master."""
        self.exact, self.canonical = {}, {}
        for interface in device.vc_interfaces:
            # A name is ambiguous if two members of a virtual chassis have it, or if two names only differ in
            # how they are abbreviated.
            for names, name in (
                (self.exact, interface.name.lower()),
                (self.canonical, canonical_interface_name(interface.name).lower()),
            ):
                names[name] = None if name in names else interface

    def find(self, name):
        """Return the interface with a name, however it is abbreviated, or None."""
        # Junos can report the logical unit, such as ge-0/0/0.0.
        for candidate in (name, re.sub(r"\.0$", "", name)):
            found = self.exact.get(candidate.lower()) or self.canonical.get(canonical_interface_name(candidate).lower())
            if found:
                return found
        return None
