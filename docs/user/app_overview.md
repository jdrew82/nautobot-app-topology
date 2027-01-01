# App Overview

This document provides an overview of the App.

!!! note
    Throughout this documentation, the terms "app" and "plugin" will be used interchangeably.

## Description

Nautobot Topology draws interactive diagrams of the devices in Nautobot and of what connects them: cables, circuits, power, BGP sessions and LLDP neighbors.

![Cables and BGP sessions](../images/topology-bgp.png)

## Audience (User Personas) - Who should use this App?

- Network engineers who want a diagram of a location, role or tenant without drawing it.
- Teams that want to find out where their documentation differs from the network.
- Data center staff who trace the power of a device back to its source.

## Authors and Maintainers

- Justin Drew (@jdrew82)

The App started as a fork of [netbox-topology-views](https://github.com/netbox-community/netbox-topology-views) by Mattijs Vanhaverbeke and its contributors.

## Nautobot Features Used

- The menu **Topology**, with the diagram, saved views, discovered neighbors, images and individual options.
- REST API endpoints, see [External Interactions](external_interactions.md).
- Global search for saved views.

### Extras

- Jobs: **Discover LLDP Neighbors**, which is disabled until an administrator enables it.
- The App does not create custom fields, relationships or statuses.
