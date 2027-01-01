# Getting Started with the App

## Install the App

To install the App, please follow the instructions detailed in the [Installation Guide](../admin/install.md).

## First steps with the App

1. Open **Topology > Topology**. You need permission to view devices and locations.
2. Choose a filter, such as a location, and at least one layer, such as **Show Cables**. Turn on **Show Neighbors** to include devices at the other end of a link.
3. Apply the filter. Drag nodes to arrange them, or switch to the hierarchical layout in the toolbar.
4. Choose **Save as View** to keep the filters, layers and positions.

To choose the layers that are on by default, open **Topology > Individual Options**.

## Try it with Example Data

On a test system, this command creates two data centers with cables, circuits, power and LLDP neighbors, and BGP sessions if the BGP Models app is installed:

```shell
nautobot-server populate_topology_demo
```

Filter by the location `NYC-DC1` to see it. To remove the example data, run the command again with `--flush`.

!!! warning
    Do not run this command on a production system.

## What are the next steps?

- [Compare the cables with LLDP](app_use_cases.md#comparing-cables-with-lldp).
- [Trace the power of a device](app_use_cases.md#power).
- Choose an icon for each role under **Topology > Images**.
