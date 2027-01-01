"""URL definitions for nautobot_topology."""

from django.templatetags.static import static
from django.urls import path
from django.views.generic import RedirectView
from nautobot.apps.urls import NautobotUIViewSetRouter

from nautobot_topology import views

router = NautobotUIViewSetRouter()
router.register("views", views.TopologyViewUIViewSet)
router.register("discovered-neighbors", views.DiscoveredNeighborUIViewSet)

urlpatterns = [
    path("topology/", views.TopologyHomeView.as_view(), name="home"),
    path("images/", views.TopologyImagesView.as_view(), name="images"),
    path("individualoptions/", views.TopologyIndividualOptionsView.as_view(), name="individualoptions"),
    path("docs/", RedirectView.as_view(url=static("nautobot_topology/docs/index.html")), name="docs"),
    *router.urls,
]
