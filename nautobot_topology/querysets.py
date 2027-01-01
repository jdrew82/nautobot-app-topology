"""Querysets that take the permissions on related objects into account."""

from django.db.models import Exists, OuterRef, Prefetch
from nautobot.apps.models import RestrictedQuerySet
from nautobot.dcim.models import Device


class NeighborReportQuerySet(RestrictedQuerySet):
    """Reports of devices."""

    def restrict(self, user, action="view"):
        """Users may only view the reports of devices that they may view, with the neighbors that they may view.

        This also applies where Nautobot brings its own views of the model, such as in its export job.
        """
        queryset = super().restrict(user, action)
        if action != "view":
            return queryset
        neighbors = self.model._meta.get_field("neighbors").related_model.objects.restrict(user, "view")
        # Start over, because a queryset that is restricted twice cannot have the same prefetch twice.
        return (
            queryset.filter(device__in=Device.objects.restrict(user, "view"))
            .prefetch_related(None)
            .prefetch_related(Prefetch("neighbors", queryset=neighbors))
        )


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
