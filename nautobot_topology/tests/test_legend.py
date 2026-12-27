"""Tests for the legend of the topology."""

from unittest import skipUnless

from nautobot.dcim.models import Cable

from nautobot_topology.graph.optional import HAS_BGP_MODELS
from nautobot_topology.graph.render import DISABLED_COLOR, EDGE_STYLES, EDGE_TITLES, LEGEND
from nautobot_topology.tests.base import TopologyTestCase

ALL_LAYERS = ("show_cables", "show_logical_connections", "show_circuit", "show_power", "show_bgp", "show_lldp")


class LegendTest(TopologyTestCase):
    """The legend has an entry for each type of line in the diagram."""

    demo_options = ()

    def setUp(self):
        """Permit viewing all layers."""
        super().setUp()
        self.user.is_superuser = True
        self.user.save()

    def legend(self, *layers, **params):
        """Return the legend of some layers by label."""
        graph = self.get_topology(**{layer: "on" for layer in layers}, **params)
        return {entry["label"]: entry for entry in graph["legend"]}

    def test_every_type_has_a_label(self):
        """No type of line is missing."""
        self.assertEqual(set(LEGEND), set(EDGE_TITLES) | set(EDGE_STYLES))

    def test_only_visible_types(self):
        """The legend leaves out what is not in the diagram."""
        self.assertEqual(self.legend(show_unconnected="on"), {})
        self.assertEqual(list(self.legend("show_power")), ["Power feed", "Power cable (may have its own color)"])
        # Both kinds of links that are not documented look the same and share an entry.
        self.assertEqual(
            list(self.legend("show_lldp", "show_neighbors")),
            ["Documented and seen by LLDP", "Documented, not seen by LLDP", "Seen by LLDP, not documented"],
        )

    def test_styles_match_the_diagram(self):
        """Every line looks like an entry in the legend."""
        graph = self.get_topology(**{layer: "on" for layer in ALL_LAYERS}, show_neighbors="on")
        cables = {f"#{color}" for color in Cable.objects.exclude(color="").values_list("color", flat=True)}

        def style(line):
            return line["color"], str(line.get("dashes")), line.get("arrows")

        styles = {style(entry) for entry in graph["legend"]}
        missing = {style(edge) for edge in graph["edges"] if edge["color"] not in cables} - styles
        self.assertEqual(missing, set())

    def test_colored_cables(self):
        """The legend says if the color of a cable can differ."""
        Cable.objects.update(color="")
        self.assertEqual(list(self.legend("show_cables")), ["Cable"])
        cable = self.demo_interface("nyc-dc1-leaf-1", "Ethernet49").cable
        Cable.objects.filter(pk=cable.pk).update(color="ff0000")
        self.assertEqual(list(self.legend("show_cables")), ["Cable (may have its own color)"])

    @skipUnless(HAS_BGP_MODELS, "The BGP Models app is not installed")
    def test_bgp_sessions(self):
        """Disabled sessions have their own entry."""
        legend = self.legend("show_bgp")
        self.assertEqual(list(legend), ["eBGP session", "iBGP session", "BGP session, disabled"])
        self.assertEqual(legend["BGP session, disabled"]["color"], DISABLED_COLOR)
