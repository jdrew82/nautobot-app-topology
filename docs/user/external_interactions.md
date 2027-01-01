# External Interactions

This document describes how the App exchanges data with other systems.

## External System Integrations

- The job **Discover LLDP Neighbors** reads devices over NAPALM. See [Reading Neighbors from Devices](app_use_cases.md#reading-neighbors-from-devices).
- Other tools can send LLDP neighbors to the REST API.

## Nautobot REST API endpoints

### Topology

`/api/plugins/topology/topology-data/` returns a topology as JSON. It takes the same filters and options as the topology page, such as `?location=NYC-DC1&show_cables=on`.

`/api/plugins/topology/views/` manages saved views.

### LLDP Neighbors

Tools that already collect LLDP neighbors can send them to `/api/plugins/topology/neighbor-reports/`. A report contains all neighbors of a device and replaces the previous one. An empty list means that the device was read and has no neighbors. Several reports can be sent as a list.

```shell
curl -X POST https://nautobot.example.com/api/plugins/topology/neighbor-reports/ \
  -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{
    "device": {"name": "nyc-leaf-1"},
    "source": "My collector",
    "neighbors": [
      {"local_port": "Ethernet49", "remote_host": "nyc-spine-1.example.com", "remote_port": "Ethernet1/1"}
    ]
  }'
```

Only `local_port` is required for a neighbor. `remote_chassis_id` and `collected`, the time when the device was read, are optional.

To send a report, you need permission to view the device and to add neighbor reports. To replace a report, you also need permission to change neighbor reports.

`/api/plugins/topology/discovered-neighbors/` lists single neighbors with the devices and interfaces that they match. For example, `?in_nautobot=false` returns those without a matching device that you may view.
