"""Filter definitions for nautobot_topology."""

import django_filters
from django.db.models import Q
from nautobot.core.filters import (
    BaseFilterSet,
    MultiValueCharFilter,
    MultiValueMACAddressFilter,
    NaturalKeyOrPKMultipleChoiceFilter,
    SearchFilter,
    TreeNodeMultipleChoiceFilter,
)
from nautobot.dcim.choices import DeviceStatusChoices
from nautobot.dcim.models import (
    Device,
    DeviceType,
    Location,
    Manufacturer,
    Platform,
    Rack,
)
from nautobot.extras.filters import NautobotFilterSet
from nautobot.extras.models import Role
from nautobot.tenancy.filter_mixins import TenancyModelFilterSetMixin

from nautobot_topology.models import DiscoveredNeighbor, NeighborReport, TopologyView


class DeviceFilterSet(NautobotFilterSet, TenancyModelFilterSetMixin):  # pylint: disable=too-many-ancestors
    """FilterSet for Device objects used in the topology view."""

    q = SearchFilter(filter_predicates={"name": "icontains"})
    manufacturer = django_filters.ModelMultipleChoiceFilter(
        field_name="device_type__manufacturer",
        queryset=Manufacturer.objects.all(),
        to_field_name="name",
        label="Manufacturer",
    )
    device_type = django_filters.ModelMultipleChoiceFilter(
        queryset=DeviceType.objects.all(),
        to_field_name="name",
        label="DeviceType",
    )
    role_id = django_filters.ModelMultipleChoiceFilter(
        field_name="role_id",
        queryset=Role.objects.all(),
        label="Role (ID)",
    )
    platform_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Platform.objects.all(),
        label="Platform (ID)",
    )
    location = TreeNodeMultipleChoiceFilter(
        prefers_id=True,
        queryset=Location.objects.all(),
        to_field_name="name",
        label="Location (name or ID)",
    )
    location_id = TreeNodeMultipleChoiceFilter(
        queryset=Location.objects.all(),
        field_name="location",
        lookup_expr="in",
        label="Location",
    )
    rack_id = django_filters.ModelMultipleChoiceFilter(
        queryset=Rack.objects.all(),
        field_name="rack_id",
        label="Rack (ID)",
    )
    status = django_filters.MultipleChoiceFilter(
        choices=DeviceStatusChoices,
        null_value=None,
    )
    mac_address = MultiValueMACAddressFilter(
        field_name="interfaces__mac_address",
        label="MAC address",
    )
    serial = MultiValueCharFilter(lookup_expr="iexact")
    console_ports = django_filters.BooleanFilter(
        method="_console_ports",
        label="Has console ports",
    )
    console_server_ports = django_filters.BooleanFilter(
        method="_console_server_ports",
        label="Has console server ports",
    )
    power_ports = django_filters.BooleanFilter(
        method="_power_ports",
        label="Has power ports",
    )
    power_outlets = django_filters.BooleanFilter(
        method="_power_outlets",
        label="Has power outlets",
    )
    interfaces = django_filters.BooleanFilter(
        method="_interfaces",
        label="Has interfaces",
    )
    pass_through_ports = django_filters.BooleanFilter(
        method="_pass_through_ports",
        label="Has pass-through ports",
    )
    has_primary_ip = django_filters.BooleanFilter(
        method="_has_primary_ip",
        label="Has a primary IP",
    )
    has_oob_ip = django_filters.BooleanFilter(
        method="_has_oob_ip",
        label="Has an out-of-band IP",
    )
    virtual_chassis_member = django_filters.BooleanFilter(
        method="_virtual_chassis_member",
        label="Is a virtual chassis member",
    )

    class Meta:
        """FilterSet configuration."""

        model = Device
        fields = "__all__"

    def _console_ports(self, queryset, _name, value):
        return queryset.exclude(consoleports__isnull=value)

    def _console_server_ports(self, queryset, _name, value):
        return queryset.exclude(consoleserverports__isnull=value)

    def _power_ports(self, queryset, _name, value):
        return queryset.exclude(powerports__isnull=value)

    def _power_outlets(self, queryset, _name, value):
        return queryset.exclude(poweroutlets__isnull=value)

    def _interfaces(self, queryset, _name, value):
        return queryset.exclude(interfaces__isnull=value)

    def _pass_through_ports(self, queryset, _name, value):
        return queryset.exclude(frontports__isnull=value, rearports__isnull=value)

    def _has_primary_ip(self, queryset, _name, value):
        params = Q(primary_ip4__isnull=False) | Q(primary_ip6__isnull=False)
        if value:
            return queryset.filter(params)
        return queryset.exclude(params)

    def _has_oob_ip(self, queryset, _name, value):
        params = Q(oob_ip__isnull=False)
        if value:
            return queryset.filter(params)
        return queryset.exclude(params)

    def _virtual_chassis_member(self, queryset, _name, value):
        return queryset.exclude(virtual_chassis__isnull=value)


class TopologyViewFilterSet(NautobotFilterSet):
    """FilterSet for TopologyView objects."""

    q = SearchFilter(filter_predicates={"name": "icontains", "description": "icontains"})

    class Meta:
        """FilterSet configuration."""

        model = TopologyView
        exclude = ["positions"]


class NeighborReportFilterSet(BaseFilterSet):
    """FilterSet for NeighborReport objects."""

    device = NaturalKeyOrPKMultipleChoiceFilter(
        queryset=Device.objects.all(), to_field_name="name", label="Device (name or ID)"
    )

    class Meta:
        """FilterSet configuration."""

        model = NeighborReport
        fields = ["id", "device", "collected", "source"]


class DiscoveredNeighborFilterSet(BaseFilterSet):
    """FilterSet for DiscoveredNeighbor objects."""

    q = SearchFilter(
        filter_predicates={
            "report__device__name": "icontains",
            "local_port": "icontains",
            "remote_host": "icontains",
            "remote_port": "icontains",
            "remote_chassis_id": "icontains",
        }
    )
    device = NaturalKeyOrPKMultipleChoiceFilter(
        field_name="report__device",
        queryset=Device.objects.all(),
        to_field_name="name",
        label="Device (name or ID)",
    )
    remote_device = NaturalKeyOrPKMultipleChoiceFilter(
        queryset=Device.objects.all(), to_field_name="name", label="Remote device (name or ID)"
    )
    in_nautobot = django_filters.BooleanFilter(method="filter_in_nautobot", label="Neighbor is in Nautobot")

    class Meta:
        """FilterSet configuration."""

        model = DiscoveredNeighbor
        fields = ["id", "device", "local_port", "remote_host", "remote_port", "remote_chassis_id", "remote_device"]

    @classmethod
    def get_filters(cls):
        """Leave out the generated filters that would reveal matches with devices that the user may not view."""
        return {name: item for name, item in super().get_filters().items() if not name.startswith("remote_device__")}

    def filter_queryset(self, queryset):
        """Only find neighbors by a matching device if the user may view it."""
        queryset = super().filter_queryset(queryset)
        if self.form.cleaned_data.get("remote_device"):
            queryset = self.filter_in_nautobot(queryset, "in_nautobot", True)
        return queryset

    def filter_in_nautobot(self, queryset, name, value):  # pylint: disable=unused-argument
        """Filter by whether a neighbor matches a device, as far as the user may view it."""
        if "has_viewable_match" in queryset.query.annotations:
            return queryset.filter(has_viewable_match=value)
        return queryset.filter(remote_device__isnull=not value)
