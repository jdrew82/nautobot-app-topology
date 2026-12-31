"""Querysets that take the permissions on related objects into account."""

from django.db.models import Exists, OuterRef
from nautobot.core.models.querysets import RestrictedQuerySet
from nautobot.dcim.models import Device


class NeighborReportQuerySet(RestrictedQuerySet):
    """Reports of devices."""

    def restrict(self, user, action="view"):
        """Users may only view the reports of devices that they may view.

        This also applies where Nautobot brings its own views of the model, such as in its export job.
        """
        queryset = super().restrict(user, action)
        if action != "view":
            return queryset
        return queryset.filter(device__in=Device.objects.restrict(user, "view"))


class DiscoveredNeighborQuerySet(RestrictedQuerySet):
    """Neighbors in the reports."""

    def restrict(self, user, action="view"):
        """Users may only view the neighbors of devices that they may view.

        Filters can use `has_viewable_match` to tell if the user may view the device that matches the neighbor.
        """
        queryset = super().restrict(user, action)
        if action != "view":
            return queryset
        devices = Device.objects.restrict(user, "view")
        return queryset.filter(report__device__in=devices).alias(
            has_viewable_match=Exists(devices.filter(pk=OuterRef("remote_device")))
        )
