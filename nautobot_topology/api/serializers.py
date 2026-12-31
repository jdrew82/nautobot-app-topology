"""REST API serializers for nautobot_topology."""

from nautobot.apps.api import NautobotModelSerializer, TaggedModelSerializerMixin
from nautobot.core.api.serializers import ValidatedModelSerializer
from nautobot.dcim.models import Device
from rest_framework import serializers

from nautobot_topology.models import (
    INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS,
    DiscoveredNeighbor,
    IndividualOptions,
    NeighborReport,
    RoleImage,
    TopologyView,
)
from nautobot_topology.neighbors import Neighbor, save_report


class TopologyDummySerializer(ValidatedModelSerializer):  # pylint: disable=too-many-ancestors
    """Minimal serializer used as a placeholder for topology API endpoints."""

    class Meta:
        """Model metadata."""

        model = Device
        fields = ("id", "name")


class RoleImageSerializer(ValidatedModelSerializer):  # pylint: disable=too-many-ancestors
    """Serializer for RoleImage objects."""

    class Meta:
        """Model metadata."""

        model = RoleImage
        fields = ("content_type", "object_id", "image")


class TopologyViewSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """Serializer for TopologyView objects."""

    class Meta:
        """Model metadata."""

        model = TopologyView
        fields = "__all__"


class IndividualOptionsSerializer(ValidatedModelSerializer):  # pylint: disable=too-many-ancestors
    """Serializer for IndividualOptions objects."""

    class Meta:
        """Model metadata."""

        model = IndividualOptions
        fields = ("ignore_cable_type",) + INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS


class DiscoveredNeighborSerializer(ValidatedModelSerializer):  # pylint: disable=too-many-ancestors
    """Serializer for DiscoveredNeighbor objects."""

    class Meta:
        """Model metadata."""

        model = DiscoveredNeighbor
        fields = "__all__"

    def to_representation(self, instance):
        """Leave out matching objects that the user may not view."""
        data = super().to_representation(instance)
        for name in ("interface", "remote_device", "remote_interface"):
            if data.get(name) is not None and not self._is_viewable(instance, name):
                data[name] = None
        return data

    def _is_viewable(self, instance, name):
        attribute = f"viewable_{name}"
        if hasattr(instance, attribute):
            return getattr(instance, attribute) is not None
        # Others, such as Nautobot's export job, bring their own queryset.
        request = self.context.get("request")
        if request is None:
            return False
        model = DiscoveredNeighbor._meta.get_field(name).related_model
        return model.objects.restrict(request.user, "view").filter(pk=getattr(instance, f"{name}_id")).exists()


class ReportedNeighborSerializer(serializers.Serializer):  # pylint: disable=abstract-method
    """A neighbor as a device describes it."""

    local_port = serializers.CharField(max_length=255)
    remote_host = serializers.CharField(max_length=255, required=False, allow_blank=True)
    remote_port = serializers.CharField(max_length=255, required=False, allow_blank=True)
    remote_chassis_id = serializers.CharField(max_length=255, required=False, allow_blank=True)


class NeighborReportSerializer(ValidatedModelSerializer):  # pylint: disable=too-many-ancestors
    """Serializer for NeighborReport objects, together with their neighbors."""

    neighbors = ReportedNeighborSerializer(many=True)

    class Meta:
        """Model metadata."""

        model = NeighborReport
        fields = "__all__"
        # A new report replaces the device's previous one, which would not be possible with a unique device.
        extra_kwargs = {"device": {"validators": []}}

    def validate(self, attrs):
        """Skip the validation of the model, which rejects a second report on a device."""
        return attrs

    def create(self, validated_data):
        """Replace the report of the device."""
        neighbors = [Neighbor.clean(**neighbor) for neighbor in validated_data["neighbors"]]
        return save_report(
            validated_data["device"],
            neighbors,
            source=validated_data.get("source") or "REST API",
            collected=validated_data.get("collected"),
        )
