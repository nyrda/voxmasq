"""The settings app: setup and settings for Voxmasq, built with GTK 4 and libadwaita.

It writes the configuration files itself, downloads models through
`voxmasq.models`, manages the service through `voxmasq.service`, and talks to
the daemon only through `voxmasq.client`. Everything it does is also a CLI
command; see docs/cli.md.
"""
