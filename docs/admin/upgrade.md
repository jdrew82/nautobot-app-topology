# Upgrading the App

Read the [release notes](release_notes/index.md) first. Then upgrade the package, update the database, and restart Nautobot:

```shell
pip install --upgrade nautobot-topology
nautobot-server post_upgrade
sudo systemctl restart nautobot nautobot-worker nautobot-scheduler
```

To get a certain beta release, name its version, such as `nautobot-topology==1.0.0b2`. Avoid `--pre`, which also allows beta releases of Nautobot itself.
