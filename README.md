# Nautobot Topology

<p align="center">
  <img src="https://raw.githubusercontent.com/jdrew82/nautobot-app-topology/develop/docs/images/icon-nautobot-topology.png" class="logo" height="200px">
  <br>
  <a href="https://github.com/jdrew82/nautobot-app-topology/actions"><img src="https://github.com/jdrew82/nautobot-app-topology/actions/workflows/ci.yml/badge.svg?branch=develop"></a>
  <a href="https://pypi.org/project/nautobot-topology/"><img src="https://img.shields.io/pypi/v/nautobot-topology"></a>
  <br>
  A community App for <a href="https://nautobot.com/">Nautobot</a>.
</p>

## Overview

Nautobot Topology draws interactive network diagrams from the data that is already in Nautobot. Filter the devices, choose the layers, and arrange the result. Nothing has to be drawn by hand, and the diagram follows your documentation.

It can show:

- Cables, logical connections through patch panels, and circuits.
- Power from the utility to the device, over power panels, UPSs and PDUs.
- BGP sessions, if the [BGP Models app](https://docs.nautobot.com/projects/bgp-models/en/latest/) is installed.
- A comparison of the documented links with the LLDP neighbors that the devices report.

Filters, layers and node positions can be stored as saved views. Diagrams can be downloaded as PNG or for draw.io, and the REST API returns them as JSON. Users see only what their Nautobot permissions allow.

> **Note:** This is a beta release. The job that reads LLDP neighbors is experimental, because it has not been tried on real devices yet.

### Screenshots

Documented links compared with LLDP. One cable was not seen, and two links are missing from Nautobot:

![Comparison of cables with LLDP neighbors](https://raw.githubusercontent.com/jdrew82/nautobot-app-topology/develop/docs/images/topology-lldp.png)

Cables and BGP sessions:

![Cables and BGP sessions](https://raw.githubusercontent.com/jdrew82/nautobot-app-topology/develop/docs/images/topology-bgp.png)

## Requirements

- Nautobot 3.0.0 or later, but not 4.0.
- PostgreSQL or MySQL.

## Installation

```shell
pip install nautobot-topology
```

Add `"nautobot_topology"` to `PLUGINS` in `nautobot_config.py`, run `nautobot-server post_upgrade`, and restart Nautobot. The [installation guide](https://github.com/jdrew82/nautobot-app-topology/blob/develop/docs/admin/install.md) has the details.

## Documentation

- [Getting Started](https://github.com/jdrew82/nautobot-app-topology/blob/develop/docs/user/app_getting_started.md)
- [Using the App](https://github.com/jdrew82/nautobot-app-topology/blob/develop/docs/user/app_use_cases.md)
- [Install and Configure](https://github.com/jdrew82/nautobot-app-topology/blob/develop/docs/admin/install.md)
- [REST API](https://github.com/jdrew82/nautobot-app-topology/blob/develop/docs/user/external_interactions.md)
- [Extending the App](https://github.com/jdrew82/nautobot-app-topology/blob/develop/docs/dev/extending.md)
- [Frequently Asked Questions](https://github.com/jdrew82/nautobot-app-topology/blob/develop/docs/user/faq.md)

## Questions and Contributions

Please open an [issue](https://github.com/jdrew82/nautobot-app-topology/issues) for questions, bugs and ideas. Pull requests are welcome, see the [contribution guide](https://github.com/jdrew82/nautobot-app-topology/blob/develop/docs/dev/contributing.md).

## Credits

This App started as a fork of [netbox-topology-views](https://github.com/netbox-community/netbox-topology-views) by Mattijs Vanhaverbeke and its contributors. It is a personal project of Justin Drew and is not an official product of Network to Code.
