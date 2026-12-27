"""Table definitions for nautobot_topology."""

import django_tables2 as tables
from nautobot.apps.tables import BaseTable, ButtonsColumn, TagColumn, ToggleColumn

from nautobot_topology.models import DiscoveredNeighbor, TopologyView


class TopologyViewTable(BaseTable):
    """Table for displaying TopologyView objects."""

    pk = ToggleColumn()
    name = tables.Column(linkify=True)
    topology = tables.Column(
        accessor="pk", linkify=lambda record: record.get_topology_url(), orderable=False, verbose_name="Topology"
    )
    saved_positions = tables.Column(orderable=False)
    tags = TagColumn()
    actions = ButtonsColumn(TopologyView)

    class Meta(BaseTable.Meta):  # pylint: disable=too-few-public-methods
        """Table configuration."""

        model = TopologyView
        fields = ("pk", "name", "topology", "description", "query", "saved_positions", "tags", "actions")
        default_columns = ("pk", "name", "topology", "description", "saved_positions", "actions")

    def render_topology(self):
        """Return the text of the link that opens the view."""
        return "Open"


class DiscoveredNeighborTable(BaseTable):
    """Table for displaying DiscoveredNeighbor objects."""

    pk = ToggleColumn()
    device = tables.Column(accessor="report__device", linkify=True)
    local_port = tables.Column(linkify=True)
    interface = tables.Column(linkify=True)
    remote_device = tables.Column(linkify=True)
    remote_interface = tables.Column(linkify=True)
    collected = tables.DateTimeColumn(accessor="report__collected", verbose_name="Last Checked")
    source = tables.Column(accessor="report__source")

    class Meta(BaseTable.Meta):  # pylint: disable=too-few-public-methods
        """Table configuration."""

        model = DiscoveredNeighbor
        fields = (
            "pk",
            "device",
            "local_port",
            "interface",
            "remote_host",
            "remote_port",
            "remote_chassis_id",
            "remote_device",
            "remote_interface",
            "collected",
            "source",
        )
        default_columns = (
            "device",
            "local_port",
            "remote_host",
            "remote_port",
            "remote_device",
            "remote_interface",
            "collected",
        )
