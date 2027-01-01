# Role Image

A role image sets the icon of a device role, or of a type of object such as circuits or power panels. Role images are edited under **Topology > Images**.

- `image` (string): Path of the icon within the static files of Nautobot.
- `content_type` (foreign key): The role model, or the type of object that the icon is for.
- `object_id` (UUID, optional): The role. Empty if the icon is for a type of object.
