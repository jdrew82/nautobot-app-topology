"""Nautobot Jobs of this app."""

from concurrent.futures import ThreadPoolExecutor, as_completed

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db import DatabaseError
from nautobot.apps.jobs import IntegerVar, Job, MultiObjectVar, register_jobs
from nautobot.dcim.models import Device, Location
from nautobot.extras.choices import SecretsGroupAccessTypeChoices, SecretsGroupSecretTypeChoices
from nautobot.extras.models import Role, Tag

from nautobot_topology.neighbors import Neighbor, save_report

name = "Topology"  # pylint: disable=invalid-name


def get_secret(device, secret_type):
    """Return a secret from the device's secrets group, or None if the group does not have it."""
    if device.secrets_group is None:
        return None
    try:
        return device.secrets_group.get_secret_value(
            SecretsGroupAccessTypeChoices.TYPE_GENERIC, secret_type, obj=device
        )
    except ObjectDoesNotExist:
        return None


def connection_arguments(device):
    """Return the NAPALM driver of a device and its arguments, chosen as in Nautobot's own NAPALM integration.

    Raises ValueError if the device lacks a setting.
    """
    if device.platform is None or not device.platform.napalm_driver:
        raise ValueError("Its platform has no NAPALM driver.")
    host = str(device.primary_ip.address.ip) if device.primary_ip else device.name
    if not host:
        raise ValueError("It has neither a primary IP address nor a name.")

    driver = device.platform.napalm_driver
    options = {**settings.NAPALM_ARGS, **(device.platform.napalm_args or {})}
    if enable_secret := get_secret(device, SecretsGroupSecretTypeChoices.TYPE_SECRET):
        options["enable_password" if driver.lower() == "eos" else "secret"] = enable_secret
    username = get_secret(device, SecretsGroupSecretTypeChoices.TYPE_USERNAME)
    password = get_secret(device, SecretsGroupSecretTypeChoices.TYPE_PASSWORD)
    return driver, {
        "hostname": host,
        "username": settings.NAPALM_USERNAME if username is None else username,
        "password": settings.NAPALM_PASSWORD if password is None else password,
        "timeout": settings.NAPALM_TIMEOUT,
        "optional_args": options,
    }


def read_neighbors(driver, arguments):
    """Connect to a device and return its LLDP neighbors. Runs in a thread, so it must not use the database."""
    # NAPALM is an optional dependency. The job fails with an explanation if it is missing.
    import napalm  # pylint: disable=import-outside-toplevel,import-error

    with napalm.get_network_driver(driver)(**arguments) as connection:
        try:
            # The other method is quicker to run, but some platforms cut off long host names in it.
            found = connection.get_lldp_neighbors_detail()
            fields = {
                "remote_host": "remote_system_name",
                "remote_port": "remote_port",
                "remote_chassis_id": "remote_chassis_id",
            }
        except NotImplementedError:
            found = connection.get_lldp_neighbors()
            fields = {"remote_host": "hostname", "remote_port": "port"}
    return [
        Neighbor.clean(local_port=port, **{field: neighbor.get(key) for field, key in fields.items()})
        for port, neighbors in found.items()
        for neighbor in neighbors
    ]


def read_all(targets, connections):
    """Read several devices at the same time. Yield each one with its neighbors, or with an error."""
    executor = ThreadPoolExecutor(max_workers=connections)
    try:
        futures = {executor.submit(read_neighbors, *target): device for device, target in targets.items()}
        for future in as_completed(futures):
            error = future.exception()
            if isinstance(error, ModuleNotFoundError) and error.name == "napalm":
                raise error
            yield futures[future], None if error else future.result(), error
    finally:
        # Do not connect to more devices if the job stops early, such as at its time limit.
        executor.shutdown(cancel_futures=True)


class DiscoverNeighbors(Job):
    """Reads LLDP neighbors for the comparison with cables."""

    devices = MultiObjectVar(model=Device, required=False)
    locations = MultiObjectVar(model=Location, required=False, description="Including the locations below them")
    roles = MultiObjectVar(model=Role, required=False, query_params={"content_types": "dcim.device"})
    tags = MultiObjectVar(model=Tag, required=False, query_params={"content_types": "dcim.device"})
    connections = IntegerVar(
        default=10, min_value=1, max_value=100, description="Number of devices to connect to at the same time"
    )

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Discover LLDP Neighbors"
        description = (
            "Reads the LLDP neighbors of devices over NAPALM. The topology compares them with the cables in Nautobot. "
            "Nothing changes on the devices. Without a filter, the job reads all devices with a NAPALM driver."
        )
        has_sensitive_variables = False
        # Devices that do not answer take the whole NAPALM timeout.
        soft_time_limit = 1800
        time_limit = 2000

    def selected_devices(self, devices, locations, roles, tags):
        """Return the devices that match the filters and that the user may read with NAPALM."""
        permitted = Device.objects.restrict(self.user, "napalm_read").values("pk")
        queryset = Device.objects.restrict(self.user, "view").filter(pk__in=permitted)
        if devices:
            queryset = queryset.filter(pk__in=devices.values("pk"))
        else:
            queryset = queryset.exclude(platform__isnull=True).exclude(platform__napalm_driver="")
        if locations:
            pks = {
                pk
                for location in locations
                for pk in location.descendants(include_self=True).values_list("pk", flat=True)
            }
            queryset = queryset.filter(location__in=pks)
        if roles:
            queryset = queryset.filter(role__in=roles)
        if tags:
            queryset = queryset.filter(tags__in=tags).distinct()
        return queryset.select_related("platform", "primary_ip4", "primary_ip6", "secrets_group")

    def run(self, devices=None, locations=None, roles=None, tags=None, connections=10):  # pylint: disable=arguments-differ,too-many-arguments
        """Read all devices and store what they report. A device that fails keeps its previous report."""
        targets, failed = {}, 0
        for device in self.selected_devices(devices, locations, roles, tags):
            try:
                targets[device] = connection_arguments(device)
            except SoftTimeLimitExceeded:
                raise
            except Exception as error:  # pylint: disable=broad-exception-caught
                failed += 1
                self.logger.error("Cannot connect: %s", error, extra={"object": device})
        if not targets and not failed:
            self.fail("No devices match the filters, or you lack the permission to read them with NAPALM.")
            return "No devices"

        count = 0
        try:
            for device, neighbors, error in read_all(targets, connections):
                if error:
                    failed += 1
                    self.logger.error("Could not read the neighbors: %s", error, extra={"object": device})
                    continue
                try:
                    report = save_report(device, neighbors, source="NAPALM")
                except (DatabaseError, ValidationError) as error:
                    failed += 1
                    self.logger.error("Could not save the neighbors: %s", error, extra={"object": device})
                    continue
                count += 1
                unknown = report.neighbors.filter(remote_device__isnull=True).count()
                self.logger.info(
                    "Found %s neighbors, %s of them not in Nautobot.", len(neighbors), unknown, extra={"object": device}
                )
        except ModuleNotFoundError as error:
            if error.name != "napalm":
                raise
            self.fail("NAPALM is not installed. Install it with: pip install nautobot[napalm]")
            return "NAPALM is not installed"
        if not count:
            self.fail("No device could be read.")
        return f"Read {count} devices, {failed} failed"


register_jobs(DiscoverNeighbors)
