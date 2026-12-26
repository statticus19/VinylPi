# VinylPi 1.0.0-rc1

This branch is the first release candidate for a reproducible, clean VinylPi installation.

## What changed

- Added a guided installer that creates configuration, Python virtual environments, systemd units, and local state directories.
- Replaced the collected live-unit snapshots as installation instructions with generated, parameterized units.
- Added interactive configuration for Last.fm, Icecast/DarkIce, dashboard authentication, Music Bridge, Discord notifications, weather, Google Calendar, routing, NAS monitoring, and optional learning/e-paper services.
- Added a restricted Unix-socket control helper for dashboard service restarts/reboot.
- Added preflight and post-install validation.
- Kept personal credentials, NAS addresses, Tailnet identities, local paths, and private tokens outside the repository.

## Scope

The installer can produce a functional VinylPi core on a fresh Debian-based Raspberry Pi. Optional integrations that require an external account or device are left in a clearly identified configuration step rather than silently failing.

The Android TV and LG webOS companion clients are part of the VinylPi platform but are not installed by this Linux installer. Their source is being upstreamed separately and will be documented as companion releases.

## Candidate validation

Use:

    sudo ./install.sh --check-only

on a fresh Debian/Raspberry Pi image before performing the install.

After installation:

    vinylpi-install --validate
    systemctl --failed
    curl -fsS http://127.0.0.1:8780/health

A release should not be described as a turnkey release until those checks pass on a clean test machine.
