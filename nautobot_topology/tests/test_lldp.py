"""Tests for the comparison with LLDP: matching, layer, job, API and pages."""

# pylint: disable=too-many-ancestors

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
from unittest import mock

from celery.exceptions import SoftTimeLimitExceeded
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import OperationalError, connection, transaction
from django.test import RequestFactory, override_settings, skipIfDBFeature
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from nautobot.apps.testing import TransactionTestCase, create_job_result_and_run_job
from nautobot.dcim.models import (
    Cable,
    Device,
    DeviceType,
    FrontPort,
    Interface,
    Location,
    LocationType,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleType,
    Platform,
    RearPort,
    VirtualChassis,
)
from nautobot.extras.choices import (
    JobResultStatusChoices,
    SecretsGroupAccessTypeChoices,
    SecretsGroupSecretTypeChoices,
)
from nautobot.extras.models import JobLogEntry, Role, Secret, SecretsGroup, SecretsGroupAssociation, Status, Tag
from nautobot.users.models import ObjectPermission

import nautobot_topology
from nautobot_topology import jobs
from nautobot_topology.api.serializers import DiscoveredNeighborSerializer
from nautobot_topology.graph.render import EDGE_STYLES
from nautobot_topology.management.demo_lldp import create_demo_reports
from nautobot_topology.models import DiscoveredNeighbor, NeighborReport
from nautobot_topology.neighbors import Neighbor, find_devices, lock_devices, save_report
from nautobot_topology.tests.base import TopologyTestCase, connect

KINDS = {
    "Confirmed": "lldp confirmed",
    "Documented Link, Not Seen": "lldp missing",
    "Documented Link, Not Checked": "lldp unchecked",
    "Undocumented": "lldp undocumented",
    "Link to a Device": "lldp unknown",
}


class LldpTestCase(TopologyTestCase):
    """Demo sites with what their devices report."""

    demo_options = ("--no-power", "--no-bgp")

    def setUp(self):
        """Also permit viewing the reports."""
        super().setUp()
        self.add_permissions("nautobot_topology.view_discoveredneighbor", "nautobot_topology.view_neighborreport")

    def lldp(self, **params):
        """Return the graph of the LLDP layer."""
        return self.get_topology(show_lldp="on", **params)

    @staticmethod
    def by_kind(graph):
        """Group the pairs of node names by the result of the comparison."""
        names = {node["id"]: node["name"] for node in graph["nodes"]}
        result = {}
        for edge in graph["edges"]:
            (kind,) = (kind for title, kind in KINDS.items() if edge["title"].startswith(title))
            assert edge["color"] == EDGE_STYLES[kind]["color"]
            result.setdefault(kind, []).append(tuple(sorted((names[edge["from"]], names[edge["to"]]))))
        return {kind: sorted(pairs) for kind, pairs in result.items()}

    def report(self, name, *neighbors):
        """Replace the report of a device."""
        return save_report(self.demo_device(name), [Neighbor(*neighbor) for neighbor in neighbors])

    def limit(self, model, **constraints):
        """Only let the user view some of the objects of a type."""
        ObjectPermission.objects.filter(object_types__model=model, users=self.user).update(constraints=constraints)


class LldpTopologyTest(LldpTestCase):
    """The comparison in the topology."""

    def test_demo_comparison(self):
        """Each link appears once, with the right result."""
        found = self.by_kind(self.lldp())
        self.assertEqual(len(found["lldp confirmed"]), 25)
        self.assertEqual(found["lldp missing"], [("nyc-dc1-leaf-4", "nyc-dc1-spine-2")])
        self.assertEqual(found["lldp undocumented"], [("nyc-dc1-leaf-1", "nyc-dc1-leaf-2")])
        self.assertEqual(set(found), {"lldp confirmed", "lldp missing", "lldp undocumented"})

    def test_never_read(self):
        """Without a report from either end, a link counts as not checked."""
        NeighborReport.objects.all().delete()
        self.assertEqual(
            {kind: len(pairs) for kind, pairs in self.by_kind(self.lldp()).items()}, {"lldp unchecked": 26}
        )

    def test_empty_report(self):
        """A device that was read and saw nothing makes its links count as not seen."""
        NeighborReport.objects.all().delete()
        self.report("nyc-dc1-leaf-1")
        found = self.by_kind(self.lldp(location="NYC-DC1"))
        self.assertEqual(
            found["lldp missing"], [("nyc-dc1-leaf-1", "nyc-dc1-spine-1"), ("nyc-dc1-leaf-1", "nyc-dc1-spine-2")]
        )

    def test_tooltips(self):
        """The tooltip names the ports, who saw the link and when."""
        graph = self.lldp(location="LAX-DC1")
        titles = {tuple(sorted(pair)): edge["title"] for pair, edge in zip(self.edge_ends(graph), graph["edges"])}
        both = titles["lax-dc1-leaf-1", "lax-dc1-spine-1"]
        self.assertIn("lax-dc1-leaf-1 [Ethernet49]", both)
        self.assertIn("<br>Reported By: Both ends<br>Last Checked: 20", both)
        self.assertIn("Reported By: One end", titles["lax-dc1-leaf-4", "lax-dc1-spine-1"])

    @staticmethod
    def edge_ends(graph):
        """Return the names of the nodes of each edge."""
        names = {node["id"]: node["name"] for node in graph["nodes"]}
        return [(names[edge["from"]], names[edge["to"]]) for edge in graph["edges"]]

    def test_replaces_other_layers(self):
        """A link is not drawn again as a cable or logical connection, but other cables are."""
        layers = {"show_cables": "on", "show_logical_connections": "on", "show_single_cable_logical_conns": "on"}
        self.assertEqual(len(self.lldp(**layers)["edges"]), len(self.lldp()["edges"]))
        Cable.objects.filter(pk=self.demo_interface("nyc-dc1-leaf-1", "Ethernet49").cable.pk).delete()
        cable = connect(
            self.demo_interface("nyc-dc1-leaf-1", "Ethernet40"), self.demo_interface("nyc-dc1-leaf-2", "Ethernet40")
        )
        cable.status = Status.objects.get_for_model(Cable).get(name="Planned")
        cable.validated_save()
        graph = self.lldp(show_cables="on")
        self.assertEqual(len([edge for edge in graph["edges"] if edge["title"].startswith("Cable")]), 1)
        self.assertNotIn("Ethernet40", str(self.lldp()))

    def test_planned_cable_that_is_seen(self):
        """A link over a planned cable is confirmed, with a hint at the status."""
        cable = self.demo_interface("nyc-dc1-leaf-1", "Ethernet49").cable
        cable.status = Status.objects.get_for_model(Cable).get(name="Planned")
        cable.validated_save()
        graph = self.lldp(location="NYC-DC1")
        (edge,) = (edge for edge in graph["edges"] if "leaf-1 [Ethernet49]" in edge["title"])
        self.assertTrue(edge["title"].startswith("Confirmed Link"))
        self.assertIn("Note: The status of a cable is not Connected", edge["title"])

    def test_wrong_port(self):
        """A cable in another port than documented shows up as both a missing and an undocumented link."""
        NeighborReport.objects.all().delete()
        self.report("nyc-dc1-leaf-1", ("Ethernet49", "nyc-dc1-spine-1", "Ethernet1/8"))
        found = self.by_kind(self.lldp(location="NYC-DC1"))
        self.assertEqual(found["lldp undocumented"], [("nyc-dc1-leaf-1", "nyc-dc1-spine-1")])
        self.assertIn(("nyc-dc1-leaf-1", "nyc-dc1-spine-1"), found["lldp missing"])

    def test_unknown_port_names(self):
        """If the name of a port is not in Nautobot, the device at the other end decides."""
        NeighborReport.objects.all().delete()
        self.report("nyc-dc1-leaf-1", ("Ethernet49", "nyc-dc1-spine-1", "00:00:5e:00:53:01"))
        self.report("nyc-dc1-spine-1", ("port 2", "nyc-dc1-leaf-2", "Ethernet49"))
        self.report("nyc-dc1-leaf-3", ("Ethernet49", "nyc-dc1-leaf-4", "??"))
        found = self.by_kind(self.lldp(location="NYC-DC1"))
        self.assertEqual(
            found["lldp confirmed"], [("nyc-dc1-leaf-1", "nyc-dc1-spine-1"), ("nyc-dc1-leaf-2", "nyc-dc1-spine-1")]
        )
        self.assertEqual(found["lldp undocumented"], [("nyc-dc1-leaf-3", "nyc-dc1-leaf-4")])

    def test_undocumented_link_with_partial_report(self):
        """A link is drawn once, even if one of its ends does not name the other port."""
        self.report("nyc-dc1-leaf-2", ("Ethernet48", "nyc-dc1-leaf-1", "unknown"))
        self.assertEqual(
            self.by_kind(self.lldp(location="NYC-DC1"))["lldp undocumented"], [("nyc-dc1-leaf-1", "nyc-dc1-leaf-2")]
        )

    def test_neighbors(self):
        """Neighbors include devices that only LLDP knows, and hosts that are not in Nautobot."""
        graph = self.lldp(name="nyc-dc1-leaf-1")
        self.assertEqual(graph["edges"], [])
        graph = self.lldp(name="nyc-dc1-leaf-1", show_neighbors="on")
        self.assertEqual(
            self.node_names(graph), ["nyc-dc1-leaf-1", "nyc-dc1-leaf-2", "nyc-dc1-spine-1", "nyc-dc1-spine-2"]
        )
        graph = self.lldp(name="nyc-dc1-leaf-3", show_neighbors="on")
        self.assertEqual(self.by_kind(graph)["lldp unknown"], [("nyc-dc1-leaf-3", "nyc-dc1-oob-switch")])
        (node,) = (node for node in graph["nodes"] if node["name"] == "nyc-dc1-oob-switch")
        self.assertIn("discovered-neighbor", node["image"])
        self.assertHttpStatus(self.client.get(node["href"]), 200)

    def test_documented_neighbors(self):
        """Neighbors include devices that LLDP does not see, even behind a patch panel."""
        leaf, spine = self.demo_interface("nyc-dc1-leaf-1", "Ethernet40"), self.demo_device("lax-dc1-spine-1")
        panel = self.demo_device("nyc-dc1-leaf-2")
        rear = RearPort.objects.create(device=panel, name="Rear", type="8p8c", positions=1)
        front = FrontPort.objects.create(device=panel, name="Front", type="8p8c", rear_port=rear, rear_port_position=1)
        connect(leaf, front)
        connect(rear, self.demo_interface(spine.name, "Ethernet1/8"))
        graph = self.lldp(name="nyc-dc1-leaf-1", show_neighbors="on")
        self.assertIn(("lax-dc1-spine-1", "nyc-dc1-leaf-1"), self.by_kind(graph)["lldp missing"])

    def test_unknown_host_of_a_neighbor(self):
        """Unknown hosts only appear next to selected devices, not next to their neighbors."""
        graph = self.lldp(name="nyc-dc1-spine-1", show_neighbors="on")
        self.assertIn("nyc-dc1-leaf-3", self.node_names(graph))
        self.assertNotIn("nyc-dc1-oob-switch", self.node_names(graph))

    def test_unknown_host_appears_once(self):
        """Several links to the same unknown host lead to one node."""
        self.report("nyc-dc1-leaf-1", ("Ethernet1", "server", "eth0"), ("Ethernet2", "SERVER", "eth1"))
        graph = self.lldp(name="nyc-dc1-leaf-1", show_neighbors="on")
        self.assertEqual(len(self.by_kind(graph)["lldp unknown"]), 2)
        self.assertEqual(len([name for name in self.node_names(graph) if name.lower() == "server"]), 1)

    def test_virtual_chassis(self):
        """The master reports the neighbors of all members, whose links then count as checked."""
        NeighborReport.objects.all().delete()
        master, member = self.demo_device("nyc-dc1-leaf-1"), self.demo_device("nyc-dc1-leaf-2")
        chassis = VirtualChassis.objects.create(name="stack", master=None)
        for position, device in enumerate((master, member), start=1):
            device.virtual_chassis, device.vc_position = chassis, position
            device.save()
        chassis.master = master
        chassis.save()
        Interface.objects.filter(device=member, name="Ethernet49").update(name="Ethernet2/49")
        master.refresh_from_db()
        save_report(master, [Neighbor("Ethernet2/49", "nyc-dc1-spine-1", "Ethernet1/2")])
        found = self.by_kind(self.lldp(location="NYC-DC1"))
        self.assertEqual(found["lldp confirmed"], [("nyc-dc1-leaf-2", "nyc-dc1-spine-1")])
        self.assertIn(("nyc-dc1-leaf-2", "nyc-dc1-spine-2"), found["lldp missing"])

    def test_module_in_a_virtual_chassis(self):
        """A neighbor on a module belongs to the member that has the module, not to the master that reports it."""
        master, member = self.demo_device("nyc-dc1-leaf-1"), self.demo_device("nyc-dc1-leaf-2")
        chassis = VirtualChassis.objects.create(name="stack")
        for position, device in enumerate((master, member), start=1):
            Device.objects.filter(pk=device.pk).update(virtual_chassis=chassis, vc_position=position)
        VirtualChassis.objects.filter(pk=chassis.pk).update(master=master)
        module_type = ModuleType.objects.create(manufacturer=Manufacturer.objects.first(), model="Line card")
        module = Module.objects.create(
            module_type=module_type,
            parent_module_bay=ModuleBay.objects.create(name="Bay", position="1", parent_device=member),
            status=Status.objects.get_for_model(Module).first(),
        )
        status = Status.objects.get_for_model(Interface).first()
        Interface.objects.create(name="Ethernet2/7/1", module=module, status=status, type="other")
        self.report("nyc-dc1-leaf-1", ("Ethernet2/7/1", "nyc-dc1-leaf-3", "Ethernet44"))
        expected = [("nyc-dc1-leaf-2", "nyc-dc1-leaf-3")]
        graph = self.lldp(name=["nyc-dc1-leaf-2", "nyc-dc1-leaf-3"])
        self.assertEqual(self.by_kind(graph)["lldp undocumented"], expected)
        graph = self.lldp(name="nyc-dc1-leaf-2", show_neighbors="on")
        self.assertIn(expected[0], self.by_kind(graph)["lldp undocumented"])

    def test_hidden_devices(self):
        """Links to devices that the user may not view do not appear."""
        self.limit("device", location__name="NYC-DC1")
        self.assertNotIn("lax-dc1", str(self.lldp(show_neighbors="on")))

    def test_hidden_interfaces(self):
        """A documented link to a hidden interface must not look undocumented or reveal its name."""
        self.limit("interface", device__name__startswith="nyc-dc1-leaf")
        graph = self.lldp(location="NYC-DC1")
        self.assertEqual(self.by_kind(graph), {"lldp undocumented": [("nyc-dc1-leaf-1", "nyc-dc1-leaf-2")]})
        self.report("nyc-dc1-leaf-1", ("Ethernet30", "nyc-dc1-spine-1", "Ethernet1/8"))
        graph = self.lldp(location="NYC-DC1")
        self.assertIn(("nyc-dc1-leaf-1", "nyc-dc1-spine-1"), self.by_kind(graph)["lldp undocumented"])
        self.assertNotIn("Ethernet1/8", str(graph["edges"]))

    def test_hidden_reports(self):
        """Without permission to view them, reports have no effect."""
        for model in ("neighborreport", "discoveredneighbor"):
            with self.subTest(model=model):
                self.limit(model, pk__isnull=True)
                graph = self.lldp(show_neighbors="on")
                # In particular, links must not look as if nobody saw them.
                self.assertEqual(self.by_kind(graph).keys(), {"lldp unchecked"})
                self.assertNotIn("oob-switch", str(graph))
                self.limit(model)

    def test_partly_hidden_neighbors(self):
        """A link only counts as not seen if the user may view everything that both ends reported."""
        self.limit("discoveredneighbor", report__device__name="nyc-dc1-spine-1")
        found = self.by_kind(self.lldp(location="NYC-DC1"))
        self.assertIn(("nyc-dc1-leaf-1", "nyc-dc1-spine-1"), found["lldp confirmed"])
        self.assertIn(("nyc-dc1-leaf-1", "nyc-dc1-spine-2"), found["lldp unchecked"])
        self.assertNotIn("lldp missing", found)

    def test_values_are_escaped(self):
        """A neighbor can send any name, which must not inject HTML."""
        self.report("nyc-dc1-leaf-1", ("Ethernet1", "<img src=x onerror=alert(1)>", "<script>"))
        graph = self.lldp(name="nyc-dc1-leaf-1", show_neighbors="on")
        for item in (*graph["nodes"], *graph["edges"]):
            self.assertNotIn("<img", item["title"])
            self.assertNotIn("<script", item["title"])

    def test_query_count_does_not_grow(self):
        """Comparing more devices does not take more queries."""
        counts = []
        for params in ({"name": "nyc-dc1-leaf-1"}, {"name": "nyc-dc1-leaf-1"}, {}):
            with CaptureQueriesContext(connection) as queries:
                self.lldp(show_neighbors="on", **params)
            counts.append(len(queries))
        self.assertLessEqual(counts[2], counts[1] + 3)

    def test_query_count_with_links_to_other_devices(self):
        """Links to devices that are not selected do not take a query each."""
        counts = []
        for names in (["nyc-dc1-leaf-1"], ["nyc-dc1-leaf-1"], ["nyc-dc1-spine-1", "nyc-dc1-spine-2"]):
            with CaptureQueriesContext(connection) as queries:
                self.lldp(name=names)
            counts.append(len(queries))
        self.assertLessEqual(counts[2], counts[1] + 3)

    def test_drawio_export(self):
        """The export keeps the difference between the results."""
        with override_settings(STATIC_ROOT=str(Path(nautobot_topology.__file__).parent / "static")):
            response = self.client.get("/api/plugins/topology/xml-export/", {"show_lldp": "on"})
        self.assertIn(b"dashPattern=14 4 3 4", response.content)


class MatchingTest(LldpTestCase):
    """How reported names are matched with Nautobot."""

    def test_host_names(self):
        """Host names match with and without domain and serial number, in any case."""
        leaf = self.demo_device("nyc-dc1-leaf-1")
        hosts = {"nyc-dc1-leaf-1", "NYC-DC1-Leaf-1.example.com", "nyc-dc1-leaf-1(FDO1234)", "nyc-dc1-leaf-1."}
        self.assertEqual(find_devices(hosts), {host: leaf for host in hosts})
        self.assertEqual(find_devices({"", "nyc-dc1-leaf", "10.0.0.1", "leaf-1"}), {})

    def test_domain_in_nautobot(self):
        """A short host name matches a device whose name has a domain, if it is the only one."""
        device = self.demo_device("nyc-dc1-leaf-1")
        Device.objects.filter(pk=device.pk).update(name="sw1.a.example.com")
        self.assertEqual(find_devices({"sw1", "sw1.b.example.com"}), {"sw1": device})
        Device.objects.filter(name="nyc-dc1-leaf-2").update(name="sw1.b.example.com")
        self.assertEqual(find_devices({"sw1", "sw1.b.example.com"}).keys(), {"sw1.b.example.com"})

    def test_ip_address_as_host_name(self):
        """An IP address is not mistaken for a name with a domain."""
        Device.objects.filter(name="nyc-dc1-leaf-1").update(name="10")
        self.assertEqual(find_devices({"10.0.0.1"}), {})

    def test_interface_names(self):
        """Interface names match if abbreviated or with a logical unit."""
        for reported in ("Ethernet49", "Et49", "ethernet49", "Eth49", "Ethernet49.0"):
            with self.subTest(reported=reported):
                row = self.report("nyc-dc1-spine-1", ("Eth1/1", "nyc-dc1-leaf-1", reported)).neighbors.get()
                self.assertEqual(row.interface, self.demo_interface("nyc-dc1-spine-1", "Ethernet1/1"))
                self.assertEqual(row.remote_interface, self.demo_interface("nyc-dc1-leaf-1", "Ethernet49"))

    def test_same_interface_name_in_a_virtual_chassis(self):
        """A name that two members of a virtual chassis have matches neither of them."""
        master = self.demo_device("nyc-dc1-leaf-1")
        chassis = VirtualChassis.objects.create(name="stack")
        for position, name in enumerate(("nyc-dc1-leaf-1", "nyc-dc1-leaf-2"), start=1):
            Device.objects.filter(name=name).update(virtual_chassis=chassis, vc_position=position)
        VirtualChassis.objects.filter(pk=chassis.pk).update(master=master)
        row = self.report("nyc-dc1-spine-1", ("Ethernet1/1", "nyc-dc1-leaf-1", "Ethernet49")).neighbors.get()
        self.assertEqual(row.remote_device, master)
        self.assertIsNone(row.remote_interface)

    def test_interfaces_of_modules(self):
        """Interfaces match if they are on a module, or on a module in another one."""
        device = self.demo_device("nyc-dc1-spine-1")
        status = Status.objects.get_for_model(Module).first()
        module_type = ModuleType.objects.create(manufacturer=Manufacturer.objects.first(), model="Line card")
        parent = {"parent_device": device}
        for name in ("Ethernet7/1", "Ethernet7/2"):
            bay = ModuleBay.objects.create(name=name, position=name, **parent)
            module = Module.objects.create(module_type=module_type, parent_module_bay=bay, status=status)
            Interface.objects.create(
                name=name, module=module, status=Status.objects.get_for_model(Interface).first(), type="other"
            )
            row = self.report("nyc-dc1-leaf-1", ("Ethernet49", "nyc-dc1-spine-1", name)).neighbors.get()
            self.assertEqual(getattr(row.remote_interface, "module", None), module)
            self.assertEqual(row.remote_device, device)
            parent = {"parent_module": module}

    def test_nul_characters(self):
        """A neighbor can send characters that the database does not accept."""
        neighbor = Neighbor.clean(local_port="Ethernet1", remote_host="evil\x00host")
        report = save_report(self.demo_device("nyc-dc1-leaf-1"), [neighbor])
        self.assertEqual(report.neighbors.get().remote_host, "evilhost")

    def test_new_report_replaces_the_old_one(self):
        """Neighbors that are still there keep their row, and the others disappear."""
        first = self.report("nyc-dc1-leaf-1", ("Ethernet1", "a"), ("Ethernet2", "b"))
        kept = first.neighbors.get(remote_host="a")
        second = self.report("nyc-dc1-leaf-1", ("Ethernet1", "a"), ("Ethernet1", "a"), ("Ethernet3", "c"))
        self.assertEqual(first.pk, second.pk)
        self.assertGreater(second.collected, first.collected)
        self.assertEqual(sorted(row.remote_host for row in second.neighbors.all()), ["a", "c"])
        self.assertTrue(second.neighbors.filter(pk=kept.pk).exists())

    def test_demo_device_with_other_cables(self):
        """The demo data can be created if a demo device is connected to another one."""
        Device.objects.get(name="nyc-dc1-leaf-1").tags.clear()
        self.assertEqual(create_demo_reports(), 13)

    def test_deleted_device(self):
        """A neighbor stays known by its name if its device is deleted from Nautobot."""
        self.report("nyc-dc1-leaf-1", ("Ethernet49", "gone", "Eth1"))
        device = self.demo_device("nyc-dc1-leaf-2")
        DiscoveredNeighbor.objects.filter(remote_host="gone").update(remote_device=device)
        device.delete()
        self.assertIsNone(DiscoveredNeighbor.objects.get(remote_host="gone").remote_device)


class NeighborApiTest(LldpTestCase):
    """REST API and pages."""

    url = "/api/plugins/topology/neighbor-reports/"

    def post(self, data):
        """Send a report."""
        return self.client.post(self.url, data, content_type="application/json")

    def data(self, name="nyc-dc1-leaf-1", **values):
        """Return a report with one neighbor."""
        neighbor = {"local_port": "Et48", "remote_host": "nyc-dc1-leaf-2", "remote_port": "Et48"}
        return {"device": str(self.demo_device(name).pk), "neighbors": [neighbor], **values}

    def test_create_and_replace(self):
        """A report replaces the previous one of the device."""
        self.add_permissions("nautobot_topology.add_neighborreport", "nautobot_topology.change_neighborreport")
        for _ in range(2):
            response = self.post(self.data(source="Collector", collected="2026-01-02T03:04:05Z"))
            self.assertHttpStatus(response, 201)
        report = NeighborReport.objects.get(device__name="nyc-dc1-leaf-1")
        self.assertEqual((report.source, report.collected.year), ("Collector", 2026))
        row = report.neighbors.get()
        self.assertEqual(row.remote_interface, self.demo_interface("nyc-dc1-leaf-2", "Ethernet48"))
        response = self.client.get(f"{self.url}{report.pk}/?exclude_m2m=false")
        self.assertEqual(response.json()["neighbors"][0]["remote_host"], "nyc-dc1-leaf-2")

    def test_several_reports(self):
        """Reports of several devices fit in one request, which can also refer to devices by name."""
        self.add_permissions("nautobot_topology.add_neighborreport", "nautobot_topology.change_neighborreport")
        reports = [{"device": {"name": f"nyc-dc1-leaf-{number}"}, "neighbors": []} for number in (1, 2)]
        self.assertHttpStatus(self.post(reports), 201)
        self.assertFalse(DiscoveredNeighbor.objects.filter(report__device__name="nyc-dc1-leaf-1").exists())

    def test_invalid_reports(self):
        """Reports need a device and a local port for each neighbor."""
        self.add_permissions("nautobot_topology.add_neighborreport", "nautobot_topology.change_neighborreport")
        for data in ({"neighbors": []}, self.data(neighbors=[{"remote_host": "a"}]), {"device": self.data()["device"]}):
            with self.subTest(data=data):
                self.assertHttpStatus(self.post(data), 400)
        response = self.post([self.data(), self.data()])
        self.assertContains(response, "only one report for each device", status_code=400)

    def test_permissions(self):
        """Sending a report takes permission to add it, to change an existing one, and to view the device."""
        self.assertHttpStatus(self.post(self.data()), 403)
        self.add_permissions("nautobot_topology.add_neighborreport")
        before = NeighborReport.objects.get(device__name="nyc-dc1-leaf-1").collected
        self.assertHttpStatus(self.post(self.data()), 403)
        self.assertEqual(NeighborReport.objects.get(device__name="nyc-dc1-leaf-1").collected, before)
        # This device has no report yet.
        self.assertHttpStatus(self.post(self.data("lax-dc1-leaf-4")), 201)
        NeighborReport.objects.filter(device__name="lax-dc1-leaf-4").delete()
        self.limit("device", location__name="NYC-DC1")
        self.assertIn(self.post(self.data("lax-dc1-leaf-4")).status_code, (400, 403))
        self.assertFalse(NeighborReport.objects.filter(device__name="lax-dc1-leaf-4").exists())

    def test_neighbors_are_read_only(self):
        """Single neighbors can be listed and filtered, but not changed."""
        url = "/api/plugins/topology/discovered-neighbors/"
        response = self.client.get(url, {"in_nautobot": "false"})
        self.assertEqual([row["remote_host"] for row in response.json()["results"]], ["nyc-dc1-oob-switch"])
        self.assertEqual(self.client.get(url, {"device": "nyc-dc1-leaf-3"}).json()["count"], 3)
        self.assertIn(self.client.post(url, {}).status_code, (403, 405))

    def test_change_permission_is_checked_with_a_lock(self):
        """A report that appears just before the check cannot be replaced without permission to change it."""
        self.add_permissions("nautobot_topology.add_neighborreport")
        device = self.demo_device("lax-dc1-leaf-4")

        def lock(pks, neighbors):  # pylint: disable=unused-argument
            self.assertEqual(set(pks), {device.pk})
            self.assertTrue(connection.in_atomic_block)
            NeighborReport.objects.create(device=device, source="Other")

        with mock.patch("nautobot_topology.api.views.lock_devices", side_effect=lock):
            self.assertHttpStatus(self.post(self.data("lax-dc1-leaf-4")), 403)

    def test_hidden_matches(self):  # pylint: disable=too-many-locals
        """Lists and pages do not reveal matching devices and interfaces that the user may not view."""
        self.report("nyc-dc1-leaf-1", ("Ethernet49", "NYC-DC1-SPINE-1", "Eth1/1"))
        self.limit("device", name="nyc-dc1-leaf-1")
        self.limit("interface", device__name="nyc-dc1-leaf-1")
        row = DiscoveredNeighbor.objects.get(report__device__name="nyc-dc1-leaf-1")
        hidden = self.demo_device("nyc-dc1-spine-1"), self.demo_interface("nyc-dc1-spine-1", "Ethernet1/1")
        self.assertEqual((row.remote_device, row.remote_interface), hidden)

        api = "/api/plugins/topology/discovered-neighbors/"
        (found,) = self.client.get(api).json()["results"]
        self.assertEqual((found["remote_device"], found["remote_interface"]), (None, None))
        self.assertEqual(found["interface"]["id"], str(row.interface.pk))
        self.assertEqual(found["remote_host"], "NYC-DC1-SPINE-1")
        self.assertEqual(self.client.get("/api/plugins/topology/neighbor-reports/").json()["count"], 1)
        # Filters treat a hidden match like none.
        for query, count in (
            ({"in_nautobot": "true"}, 0),
            ({"in_nautobot": "false"}, 1),
            ({"remote_device": "nyc-dc1-spine-1"}, 0),
            ({"q": "spine"}, 1),
        ):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(api, query).json()["count"], count)
        self.assertHttpStatus(self.client.get(api, {"remote_device__isnull": "true"}), 400)
        # Nautobot's export job uses the models directly, and the serializer without a request.
        exported = DiscoveredNeighbor.objects.all().restrict(self.user, "view")
        self.assertEqual([found.pk for found in exported], [row.pk])
        self.assertIsNone(
            DiscoveredNeighborSerializer(exported, many=True, context={"request": None}).data[0]["remote_device"]
        )
        self.assertEqual(NeighborReport.objects.restrict(self.user, "view").count(), 1)
        # Without the queryset of the view, the serializer checks by itself.
        request = RequestFactory().get("/")
        request.user = self.user
        data = DiscoveredNeighborSerializer(row, context={"request": request}).data
        self.assertEqual((data["remote_device"], data["remote_interface"]), (None, None))
        self.assertIsNotNone(data["interface"])

        list_url = reverse("plugins:nautobot_topology:discoveredneighbor_list")
        for url, headers in ((list_url, {"HX-Request": "true"}), (row.get_absolute_url(), {})):
            response = self.client.get(url, headers=headers)
            self.assertContains(response, "NYC-DC1-SPINE-1")
            for obj in hidden:
                self.assertNotContains(response, str(obj.pk))
        # The interface is not a default column of the list, but it is on the page of the neighbor.
        self.assertContains(response, str(row.interface.pk))
        other = DiscoveredNeighbor.objects.filter(report__device__name="nyc-dc1-leaf-2").first()
        self.assertHttpStatus(self.client.get(other.get_absolute_url()), 404)

    def test_sorting_does_not_reveal_matches(self):
        """Neighbors can be sorted by what was reported, but not by what it matches."""
        api = "/api/plugins/topology/discovered-neighbors/"

        def ids(**params):
            return [row["id"] for row in self.client.get(api, {"limit": 0, **params}).json()["results"]]

        self.assertNotEqual(ids(sort="remote_port"), ids(sort="-remote_port"))
        for field in ("remote_device", "remote_interface", "interface"):
            with self.subTest(field=field):
                self.assertEqual(ids(sort=field), ids(sort=f"-{field}"))

    def test_hidden_neighbors_in_reports(self):
        """A report only contains the neighbors that the user may view."""
        self.limit("discoveredneighbor", remote_host__startswith="nyc-dc1-spine-1")
        response = self.client.get(self.url, {"device": "nyc-dc1-leaf-1", "exclude_m2m": "false"})
        (report,) = response.json()["results"]
        self.assertEqual([row["remote_host"] for row in report["neighbors"]], ["nyc-dc1-spine-1.example.com"])

    def test_validation_of_the_model(self):
        """Validation rules of other Apps apply, and their message reaches the client."""
        self.add_permissions("nautobot_topology.add_neighborreport", "nautobot_topology.change_neighborreport")
        with mock.patch.object(DiscoveredNeighbor, "full_clean", side_effect=ValidationError("Not allowed here")):
            response = self.post(self.data())
        self.assertContains(response, "Not allowed here", status_code=400)

    def test_filter_reports(self):
        """Reports can be filtered by device, source and time."""
        NeighborReport.objects.filter(device__name="nyc-dc1-leaf-1").update(
            source="Other", collected="2020-01-01T00:00:00Z"
        )
        total = NeighborReport.objects.count()
        for query, count in (
            ({"device": "nyc-dc1-leaf-1"}, 1),
            ({"source": "Other"}, 1),
            ({"collected__gt": "2021-01-01"}, total - 1),
        ):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(self.url, query).json()["count"], count)

    def test_delete(self):
        """Deleting a report takes permission and deletes its neighbors."""
        report = NeighborReport.objects.get(device__name="nyc-dc1-leaf-1")
        self.assertHttpStatus(self.client.delete(f"{self.url}{report.pk}/"), 403)
        self.add_permissions("nautobot_topology.delete_neighborreport")
        self.assertHttpStatus(self.client.delete(f"{self.url}{report.pk}/"), 204)
        self.assertFalse(DiscoveredNeighbor.objects.filter(report=report.pk).exists())

    def test_pages(self):
        """The list and detail pages work and need permission."""
        list_url = reverse("plugins:nautobot_topology:discoveredneighbor_list")
        response = self.client.get(list_url, {"device": "nyc-dc1-leaf-3"}, headers={"HX-Request": "true"})
        self.assertContains(response, "nyc-dc1-oob-switch")
        self.assertHttpStatus(self.client.get(list_url), 200)
        row = DiscoveredNeighbor.objects.get(remote_host="nyc-dc1-oob-switch")
        self.assertContains(self.client.get(row.get_absolute_url()), "00:00:5e:00:53:2a")
        ObjectPermission.objects.filter(object_types__model="discoveredneighbor").delete()
        self.assertHttpStatus(self.client.get(list_url), 403)


class FakeConnection:
    """Fake NAPALM driver for the tests."""

    detail = {
        "Ethernet49": [
            {
                "remote_system_name": "spine",
                "remote_port": "Eth1/1",
                "remote_chassis_id": "aa",
                "remote_port_description": "",
            }
        ]
    }

    def __init__(self, **arguments):
        """Keep the arguments."""
        self.arguments = arguments

    def __enter__(self):
        """Fail to connect to one of the devices."""
        if self.arguments["hostname"] == "broken":
            raise ConnectionError("Connection refused")
        return self

    def __exit__(self, *args):
        """Do nothing."""

    def get_lldp_neighbors_detail(self):
        """Return the neighbors of a device."""
        return self.detail


class BriefConnection(FakeConnection):
    """A platform without the detailed method."""

    def get_lldp_neighbors_detail(self):
        """Refuse."""
        raise NotImplementedError

    def get_lldp_neighbors(self):
        """Return the neighbors of a device."""
        return {"Ethernet49": [{"hostname": "spine", "port": "Eth1/1"}]}


@override_settings(NAPALM_USERNAME="global", NAPALM_PASSWORD="global-password", NAPALM_ARGS={"port": 22})
class DiscoverNeighborsTest(TransactionTestCase):
    """The job, without real devices."""

    databases = ("default", "job_logs")

    def setUp(self):
        """Create three devices."""
        super().setUp()
        self.user.is_superuser = True
        self.user.save()
        location_type = LocationType.objects.create(name="Lab site")
        location_type.content_types.add(ContentType.objects.get_for_model(Device))
        self.room_type = LocationType.objects.create(name="Lab room", parent=location_type)
        self.room_type.content_types.add(ContentType.objects.get_for_model(Device))
        status = Status.objects.get(name="Active")
        role = Role.objects.create(name="Lab switch")
        role.content_types.add(ContentType.objects.get_for_model(Device))
        maker = Manufacturer.objects.create(name="Lab maker")
        common = {
            "device_type": DeviceType.objects.create(manufacturer=maker, model="Lab model"),
            "location": Location.objects.create(name="Lab", location_type=location_type, status=status),
            "role": role,
            "status": status,
        }
        platform = Platform.objects.create(name="EOS", napalm_driver="eos", napalm_args={"transport": "https"})
        self.spine = Device.objects.create(name="spine", platform=platform, **common)
        self.broken = Device.objects.create(name="broken", platform=platform, **common)
        self.server = Device.objects.create(name="server", **common)

    def run_job(self, driver=FakeConnection, **data):
        """Run the job with a fake NAPALM and return its result and the drivers' arguments."""
        created = []

        def get_network_driver(name):
            def create(**arguments):
                created.append((name, arguments))
                return driver(**arguments)

            return create

        napalm = SimpleNamespace(get_network_driver=get_network_driver) if driver else None
        with mock.patch.dict("sys.modules", {"napalm": napalm}) if driver else nullcontext():
            result = create_job_result_and_run_job(
                "nautobot_topology.jobs", "DiscoverNeighbors", username=self.user.username, connections=2, **data
            )
        return result, created

    def test_run(self):
        """The job stores neighbors, reports failures and skips devices without a driver."""
        save_report(self.broken, [Neighbor("Ethernet1", "old")])
        result, created = self.run_job()
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.assertEqual(result.result, "Read 1 devices, 1 failed")
        self.assertEqual(len(created), 2)
        report = NeighborReport.objects.get(device=self.spine)
        self.assertEqual((report.source, str(report.neighbors.get())), ("NAPALM", "spine"))
        self.assertEqual(report.neighbors.get().remote_device, self.spine)
        # The last known neighbors stay, with their age.
        self.assertTrue(DiscoveredNeighbor.objects.filter(report__device=self.broken, remote_host="old").exists())
        self.assertTrue(JobLogEntry.objects.filter(job_result=result, message__contains="Connection refused").exists())

    def test_brief_method(self):
        """The job falls back to the method that every platform has."""
        self.run_job(driver=BriefConnection, devices=[str(self.spine.pk)])
        self.assertEqual(NeighborReport.objects.get().neighbors.get().remote_port, "Eth1/1")

    def test_error_while_saving(self):
        """The job goes on if it cannot save the neighbors of a device."""
        for error in (OperationalError("No luck"), ValidationError("No luck")):
            with self.subTest(error=error):
                with mock.patch.object(jobs, "save_report", side_effect=error):
                    result, _ = self.run_job()
                self.assertEqual(result.result, "Read 0 devices, 2 failed")
                self.assertTrue(JobLogEntry.objects.filter(job_result=result, message__contains="No luck").exists())

    def test_filters(self):
        """The job can be limited to locations with those below them, roles and tags."""
        other = Location.objects.create(
            name="Room", parent=self.spine.location, location_type=self.room_type, status=self.spine.status
        )
        role = Role.objects.create(name="Lab router")
        role.content_types.add(ContentType.objects.get_for_model(Device))
        Device.objects.filter(pk=self.broken.pk).update(location=other, role=role)
        tag = Tag.objects.create(name="Lab tag")
        tag.content_types.add(ContentType.objects.get_for_model(Device))
        self.broken.tags.add(tag)
        job = jobs.DiscoverNeighbors()
        with mock.patch.object(jobs.DiscoverNeighbors, "user", self.user):
            for filters, expected in (
                ({"locations": Location.objects.filter(name="Lab")}, {self.spine, self.broken}),
                ({"locations": Location.objects.filter(name="Room")}, {self.broken}),
                ({"roles": Role.objects.filter(name="Lab router")}, {self.broken}),
                ({"tags": Tag.objects.filter(name="Lab tag")}, {self.broken}),
            ):
                with self.subTest(filters=filters):
                    values = {"devices": None, "locations": None, "roles": None, "tags": None, **filters}
                    self.assertEqual(set(job.selected_devices(**values)), expected)

    def test_stop_early(self):
        """If the job stops, such as at its time limit, it does not connect to the remaining devices."""
        started, release = [], Event()

        def read(number):
            started.append(number)
            # Keep the worker busy with the second device until the job has stopped.
            if number:
                release.wait(30)
            return []

        class Executor(ThreadPoolExecutor):
            """Lets the worker go on after the other devices are canceled."""

            def shutdown(self, wait=True, *, cancel_futures=False):
                super().shutdown(wait=False, cancel_futures=cancel_futures)
                release.set()
                super().shutdown(wait=wait)

        with mock.patch.object(jobs, "read_neighbors", read), mock.patch.object(jobs, "ThreadPoolExecutor", Executor):
            results = jobs.read_all({number: (number,) for number in range(10)}, connections=1)
            next(results)
            results.close()
        self.assertLessEqual(len(started), 2)

    def test_time_limit_while_preparing(self):
        """The time limit stops the job, and does not count as a problem of a device."""
        with mock.patch.object(jobs, "connection_arguments", side_effect=SoftTimeLimitExceeded()):
            result, created = self.run_job()
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
        self.assertIn("SoftTimeLimitExceeded", result.traceback)
        self.assertEqual(created, [])

    @skipIfDBFeature("has_select_for_no_key_update")
    def test_lock_members_of_a_virtual_chassis(self):
        """Where saving a neighbor needs its lock, a device in the same virtual chassis is locked too."""
        chassis = VirtualChassis.objects.create(name="stack")
        Device.objects.filter(name="broken").update(virtual_chassis=chassis, vc_position=1)
        Device.objects.filter(name="server").update(virtual_chassis=chassis, vc_position=2)
        VirtualChassis.objects.filter(pk=chassis.pk).update(master=self.broken)
        with transaction.atomic(), CaptureQueriesContext(connection) as queries:
            lock_devices([self.spine.pk], [Neighbor("Ethernet1", "broken")])
        (query,) = (query["sql"] for query in queries if "FOR UPDATE" in query["sql"])
        for device in (self.spine, self.broken, self.server):
            self.assertIn(device.pk.hex, query.replace("-", ""))

    def test_devices_that_report_each_other(self):
        """Two devices can report each other at the same time."""
        barrier = Barrier(2)

        def report(device, neighbor):
            try:
                for number in range(20):
                    barrier.wait(30)
                    save_report(device, [Neighbor(f"Ethernet{number}", neighbor.name)])
            except BaseException:
                barrier.abort()
                raise
            finally:
                connection.close()

        with ThreadPoolExecutor(2) as executor:
            pairs = (self.spine, self.broken), (self.broken, self.spine)
            for future in [executor.submit(report, *pair) for pair in pairs]:
                future.result()
        self.assertEqual(DiscoveredNeighbor.objects.filter(remote_device__isnull=False).count(), 2)

    def test_nothing_read(self):
        """The job fails if it could not read any device."""
        result, _ = self.run_job(devices=[str(self.broken.pk), str(self.server.pk)])
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
        self.assertEqual(result.result, "Read 0 devices, 2 failed")

    def test_without_napalm(self):
        """The job explains what is missing if NAPALM is not installed."""
        with mock.patch.dict("sys.modules", {"napalm": None}):
            with self.assertRaises(ModuleNotFoundError) as raised:
                jobs.read_neighbors("eos", {})
        self.assertEqual(raised.exception.name, "napalm")
        with mock.patch.object(jobs, "read_neighbors", side_effect=ModuleNotFoundError(name="napalm")):
            result, _ = self.run_job(devices=[str(self.spine.pk)])
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
        self.assertEqual(result.result, "NAPALM is not installed")

    def test_devices_need_napalm_permission(self):
        """Users can only read devices that they may read with NAPALM."""
        self.user.is_superuser = False
        self.user.save()
        self.add_permissions("dcim.view_device")
        job = jobs.DiscoverNeighbors()
        for permissions, count in (((), 0), (("dcim.napalm_read_device",), 2)):
            self.add_permissions(*permissions)
            # Read the user again, because it caches its permissions.
            user = type(self.user).objects.get(pk=self.user.pk)
            with mock.patch.object(jobs.DiscoverNeighbors, "user", user):
                self.assertEqual(len(job.selected_devices(None, None, None, None)), count)

    def test_connection_arguments(self):
        """Credentials come from the secrets group, or else from the settings."""
        driver, arguments = jobs.connection_arguments(self.spine)
        self.assertEqual(driver, "eos")
        self.assertEqual((arguments["hostname"], arguments["username"]), ("spine", "global"))
        self.assertEqual(arguments["optional_args"], {"port": 22, "transport": "https"})

        group = SecretsGroup.objects.create(name="Lab secrets")
        with mock.patch.dict("os.environ", {"LAB_USER": "lab", "LAB_ENABLE": "enable"}):
            for secret_type, variable in (
                (SecretsGroupSecretTypeChoices.TYPE_USERNAME, "LAB_USER"),
                (SecretsGroupSecretTypeChoices.TYPE_SECRET, "LAB_ENABLE"),
            ):
                secret = Secret.objects.create(
                    name=variable, provider="environment-variable", parameters={"variable": variable}
                )
                SecretsGroupAssociation.objects.create(
                    secrets_group=group,
                    secret=secret,
                    access_type=SecretsGroupAccessTypeChoices.TYPE_GENERIC,
                    secret_type=secret_type,
                )
            self.spine.secrets_group = group
            _, arguments = jobs.connection_arguments(self.spine)
        self.assertEqual((arguments["username"], arguments["password"]), ("lab", "global-password"))
        self.assertEqual(arguments["optional_args"]["enable_password"], "enable")

    def test_device_without_driver(self):
        """A device without a NAPALM driver cannot be read."""
        with self.assertRaisesRegex(ValueError, "no NAPALM driver"):
            jobs.connection_arguments(self.server)


class DemoWithoutLldpTest(TopologyTestCase):
    """The demo sites without LLDP neighbors."""

    demo_options = ("--no-power", "--no-bgp", "--no-lldp")

    def test_no_reports(self):
        """The option of the demo command leaves out the reports."""
        self.assertTrue(Device.objects.exists())
        self.assertFalse(NeighborReport.objects.exists())
