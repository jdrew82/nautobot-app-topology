"""Compares the links in Nautobot with the neighbors that devices see."""

from collections import defaultdict

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.utils.timezone import localtime
from nautobot.dcim.models import CablePath, Device, Interface

from nautobot_topology.graph.base import Edge, Endpoint, NodeRef
from nautobot_topology.graph.cabling import modules_in
from nautobot_topology.graph.providers import LogicalConnectionProvider
from nautobot_topology.models import DiscoveredNeighbor, NeighborReport


class LldpProvider(LogicalConnectionProvider):
    """Links between interfaces, by whether Nautobot and the devices agree on them.

    LLDP passes through patch panels, so the comparison uses the end-to-end connection of an interface and
    not its cable. This layer takes the place of the cable and logical connection of the links that it draws.
    """

    flag = "show_lldp"

    def reported(self):
        """Return the reported neighbors that involve the selected devices, on either end.

        Each gets the attribute `local_device`, the device that it is connected to.
        """
        devices = self.context.devices
        rows = list(
            self.context.viewable(DiscoveredNeighbor)
            .filter(
                Q(report__device__in=devices)
                | Q(interface__device__in=devices)
                | Q(interface__module__in=modules_in(devices))
                | Q(remote_device__in=devices),
                report__in=self.context.viewable(NeighborReport),
            )
            .select_related("interface", "report")
            .order_by("pk")
        )
        # The master of a virtual chassis reports the neighbors of all members, also those on their modules.
        reporting = {row.report.device_id for row in rows}
        members = Device.objects.filter(virtual_chassis__master__in=reporting).values_list("pk", flat=True)
        modules = modules_in({*reporting, *members})
        for row in rows:
            port = row.interface
            owner = port and (port.device_id or modules.get(port.module_id))
            row.local_device = owner or row.report.device_id
        return rows

    def neighbors(self):
        """Return the devices at the other end of the links that LLDP found or that Nautobot documents."""
        return super().neighbors() | {
            pk for row in self.reported() for pk in (row.local_device, row.remote_device_id) if pk
        }

    def collect(self, graph):
        """Add an edge for each link that Nautobot documents or that a device sees."""
        links = _DocumentedLinks(self.interfaces())
        seen, other = defaultdict(list), []
        for row in self.reported():
            if not links.comparable(row):
                continue
            pairs = links.matching(row)
            for pair in pairs:
                seen[pair].append(row)
            if not pairs:
                other.append(row)

        edges = [*self.documented(links, seen), *self.undocumented(links, other)]
        drawn = {frozenset((edge.a, edge.b)) for edge in edges}
        graph.edges = [
            edge
            for edge in graph.edges
            if edge.kind not in ("cable", "logical") or frozenset((edge.a, edge.b)) not in drawn
        ]
        for edge in edges:
            graph.add_edge(edge)
        if self.context.show_neighbors:
            self.unknown_hosts(graph, links, other)

    def documented(self, links, seen):
        """Yield the links in Nautobot."""
        checked, hidden = self.last_checked()
        for pair, is_active in links.active.items():
            if not pair <= links.interfaces.keys():
                continue
            ends = [links.interfaces[pk] for pk in sorted(pair)]
            if len(ends) != 2:
                continue
            rows = seen.get(pair, ())
            dates = [checked[end.node.pk] for end in ends if end.node.pk in checked]
            details = [("Last Checked", timestamp(max(dates, default=None)))]
            if rows:
                kind = "lldp confirmed"
                both = len({row.local_device for row in rows}) > 1
                details.insert(0, ("Reported By", "Both ends" if both else "One end"))
                if not is_active:
                    details.append(("Note", "The status of a cable is not Connected"))
            elif not is_active:
                # Nobody expects to see a link that is only planned. The cable layer shows it as usual.
                continue
            else:
                # Do not claim that nobody saw a link if that may only be hidden from the user.
                is_hidden = any(end.node.pk in hidden for end in ends)
                kind = "lldp missing" if dates and not is_hidden else "lldp unchecked"
            yield Edge(kind, *ends, url=trace_url(min(pair)), details=tuple(details))

    def undocumented(self, links, rows):
        """Yield the links between devices in Nautobot that it does not document."""
        drawn, covered = set(), set()
        # Start with the links whose ports are both known, to recognize them when the other end reports less.
        for row in sorted(rows, key=lambda row: not (row.interface_id and row.remote_interface_id)):
            if not {row.local_device, row.remote_device_id} <= self.context.devices:
                continue
            local, remote = links.local_end(row), links.remote_end(row)
            pair = frozenset((local, remote))
            partial = not (row.interface_id and row.remote_interface_id)
            if pair in drawn or (partial and {(local, remote.node), (remote, local.node)} & covered):
                continue
            drawn.add(pair)
            covered.update({(local, remote.node), (remote, local.node)})
            details = (("Last Checked", timestamp(row.report.collected)),)
            yield Edge("lldp undocumented", local, remote, url=row.get_absolute_url(), details=details)

    def unknown_hosts(self, graph, links, rows):
        """Add the neighbors of the selected devices that are not in Nautobot, once for each host."""
        hosts = {}
        for row in rows:
            if row.remote_device_id or row.local_device not in self.context.selected:
                continue
            key = (row.remote_host or row.remote_chassis_id or str(row.pk)).lower()
            node = hosts.setdefault(key, NodeRef(DiscoveredNeighbor, row.pk))
            details = (("Last Checked", timestamp(row.report.collected)),)
            remote = Endpoint(node, row.remote_port)
            graph.add_edge(
                Edge("lldp unknown", links.local_end(row), remote, url=row.get_absolute_url(), details=details)
            )

    def last_checked(self):
        """Return when the selected devices were last read, and the devices with neighbors that the user may not view."""
        chassis = Device.objects.filter(pk__in=self.context.devices, virtual_chassis__master__isnull=False)
        # The master reports the neighbors of all members of a virtual chassis.
        masters = dict(chassis.values_list("pk", "virtual_chassis__master"))
        devices = {*self.context.devices, *masters.values()}
        reports = self.context.viewable(NeighborReport).filter(device__in=devices)
        collected = dict(reports.values_list("device", "collected"))

        hidden_reports = NeighborReport.objects.filter(device__in=devices).exclude(device__in=collected)
        hidden_neighbors = DiscoveredNeighbor.objects.filter(report__device__in=devices).exclude(
            pk__in=self.context.viewable(DiscoveredNeighbor).values("pk")
        )
        hidden = {
            *hidden_reports.values_list("device", flat=True),
            *hidden_neighbors.values_list("report__device", flat=True),
        }
        for member, master in masters.items():
            if master in collected:
                collected.setdefault(member, collected[master])
            if master in hidden:
                hidden.add(member)
        return collected, hidden


class _DocumentedLinks:
    """The end-to-end connections of the selected devices' interfaces, including those that lead elsewhere."""

    def __init__(self, interfaces):
        self.interfaces = interfaces
        interface_type = ContentType.objects.get_for_model(Interface)
        paths = CablePath.objects.filter(
            origin_type=interface_type, origin_id__in=interfaces, destination_type=interface_type
        )
        self.active = {}
        self.peers = defaultdict(set)
        for origin, destination, is_active in paths.values_list("origin_id", "destination_id", "is_active"):
            pair = frozenset((origin, destination))
            self.active[pair] = is_active or self.active.get(pair, False)
            self.peers[origin].add(destination)
            self.peers[destination].add(origin)
        self.devices = {pk: end.node.pk for pk, end in interfaces.items()}
        # Only used to compare. An interface that the user may not view does not appear anywhere.
        others = Interface.objects.filter(pk__in=self.peers.keys() - interfaces.keys()).select_related(
            "device", "module"
        )
        self.devices.update((interface.pk, getattr(interface.parent, "pk", None)) for interface in others)

    def comparable(self, row):
        """Return whether the user may view enough to tell if a link is documented."""
        ports = {row.interface_id, row.remote_interface_id} - {None}
        return not ports or not ports.isdisjoint(self.interfaces)

    def matching(self, row):
        """Return the documented links that a neighbor confirms."""
        local, remote = row.interface_id, row.remote_interface_id
        if local and remote:
            pair = frozenset((local, remote))
            return [pair] if pair in self.active else []
        # One of the ports has a name that Nautobot does not know. Compare with the device instead.
        known, device = (local, row.remote_device_id) if local else (remote, row.local_device)
        if known is None or device is None:
            return []
        return [frozenset((known, peer)) for peer in self.peers.get(known, ()) if self.devices.get(peer) == device]

    def local_end(self, row):
        """Return the end of a link at the device that reported it."""
        return self._end(row.interface_id, row.local_device, row.local_port)

    def remote_end(self, row):
        """Return the end of a link at the neighbor."""
        return self._end(row.remote_interface_id, row.remote_device_id, row.remote_port)

    def _end(self, interface, device, name):
        if interface in self.interfaces:
            return self.interfaces[interface]
        # Leave out the name of an interface that the user may not view.
        return Endpoint(NodeRef(Device, device), "" if interface else name)


def timestamp(value):
    """Return a time for a tooltip."""
    return f"{localtime(value):%Y-%m-%d %H:%M}" if value else None


def trace_url(interface):
    """Return the address of the page with the cable path of an interface."""
    return f"{Interface(pk=interface).get_absolute_url()}trace/"
