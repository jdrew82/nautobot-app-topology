# Installing the App in Nautobot

Here you will find detailed instructions on how to **install** and **configure** the App within your Nautobot environment.

## Prerequisites

- The app is compatible with Nautobot 3.0.0 and higher, but not with 4.0.
- Databases supported: PostgreSQL, MySQL
- Optional: [BGP Models](https://docs.nautobot.com/projects/bgp-models/en/latest/) 3.0.0 and higher, for the layer with BGP sessions
- Optional: NAPALM (`pip install nautobot[napalm]`), for the job that reads LLDP neighbors

!!! note
    Please check the [dedicated page](compatibility_matrix.md) for a full compatibility matrix and the deprecation policy.

### Access Requirements

The diagram needs no access to other systems. Only the job **Discover LLDP Neighbors** does: the Nautobot workers have to reach the devices over the protocol of their NAPALM driver.

## Install Guide

!!! note
    Apps can be installed from the [Python Package Index](https://pypi.org/) or locally. See the [Nautobot documentation](https://docs.nautobot.com/projects/core/en/stable/user-guide/administration/installation/app-install/) for more details. The pip package name for this app is [`nautobot-topology`](https://pypi.org/project/nautobot-topology/).

The app is available as a Python package via PyPI and can be installed with `pip`:

```shell
pip install nautobot-topology
```

To ensure Nautobot Topology is automatically re-installed during future upgrades, create a file named `local_requirements.txt` (if not already existing) in the Nautobot root directory (alongside `requirements.txt`) and list the `nautobot-topology` package:

```shell
echo nautobot-topology >> local_requirements.txt
```

Once installed, the app needs to be enabled in your Nautobot configuration. The following block of code below shows the additional configuration required to be added to your `nautobot_config.py` file:

- Append `"nautobot_topology"` to the `PLUGINS` list.
- Append the `"nautobot_topology"` dictionary to the `PLUGINS_CONFIG` dictionary and override any defaults.

```python
# In your nautobot_config.py
PLUGINS = ["nautobot_topology"]

PLUGINS_CONFIG = {
    "nautobot_topology": {
        "allow_coordinates_saving": True,
    },
}
```

Once the Nautobot configuration is updated, run the Post Upgrade command (`nautobot-server post_upgrade`) to run migrations and clear any cache:

```shell
nautobot-server post_upgrade
```

Then restart (if necessary) the Nautobot services which may include:

- Nautobot
- Nautobot Workers
- Nautobot Scheduler

```shell
sudo systemctl restart nautobot nautobot-worker nautobot-scheduler
```

## App Configuration

The app behavior can be controlled with the following list of settings:

| Key | Example | Default | Description |
| --- | ------- | ------- | ----------- |
| `allow_coordinates_saving` | `True` | `False` | Lets users with permission save the positions of nodes that they move. |
| `always_save_coordinates` | `True` | `False` | Saves the position of every node that is moved, without the **Save Coordinates** option. It needs `allow_coordinates_saving` as well. |

To read LLDP neighbors from devices, see [Reading Neighbors from Devices](../user/app_use_cases.md#reading-neighbors-from-devices).
