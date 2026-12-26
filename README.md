# VinylPi

VinylPi is a self-hosted music automation and media platform built around vinyl playback.

It captures and streams audio from a turntable, identifies what is playing, scrobbles listening activity, automates Apple Music and YouTube playlists, and exposes the experience through web, e-paper, and TV interfaces. Supporting services provide monitoring, notifications, deployment management, and integration with the rest of a home media environment.

What began as a Raspberry Pi vinyl-streaming project has grown into a modular personal music platform, with components for audio processing, music identification, service automation, dashboards, displays, and companion applications.

**Status:** Offline-reviewed source snapshot, not a turnkey release or installation-tested package. See [`docs/PUBLICATION-DECISION.md`](docs/PUBLICATION-DECISION.md) and [`docs/OFFLINE-VALIDATION-AND-LIMITATIONS.md`](docs/OFFLINE-VALIDATION-AND-LIMITATIONS.md).

## Platform components

- **Audio capture & streaming** — turntable capture, Icecast streaming, loopback/playback management, HLS conversion, and the underlying audio pipeline.
- **Music identification & scrobbling** — automatic track recognition, Last.fm scrobbling, learning mode, confidence/duplicate handling, and notifications.
- **Music Bridge** — automation between identified music and Apple Music/YouTube, including playlist creation, music-video matching, quota handling, job tracking, and Discord notifications.
- **VinylPi Dashboard** — authenticated web control and monitoring for playback, playlists, display, notifications, learning, and service health.
- **E-paper display** — a 400×300 BMP-based ambient display for now-playing information, artwork, weather, calendar data, music statistics, and related information.
- **TV and companion interfaces** — larger-screen VinylPi clients, including the Android TV and LG webOS companion applications.
- **Home media integration** — Plex/NAS integration and supporting media services.
- **Operations & automation** — managed deployments, health monitoring, downtime notifications, release management, and service orchestration.

## Repository components

- `pi_epaper/`: recognition integration, display renderer, weather, calendar, Last.fm, learning, and BMP services.
- `vinyl_orchestrator/`: original track-recognition orchestration source. **Do not run alongside the active `pi_epaper/orchestrator_display_ready.py` without deciding which systemd override applies.**
- `firmware/`: the remote-BMP v3 sketch and companion driver source; Wi-Fi/BMP URL are configured locally.
- `music-bridge/`: playlist conversion, MusicLink sharing, quota/notification services.
- `vinylpi-dashboard/`: authenticated dashboard for stream, playlists, display, notifications, learning, and service health.
- `vinylpi-guest/`: limited guest stream player.
- `support/`, `systemd-snapshot/`: service-control broker and **site-specific**, non-installable service references.
- `config-examples/`: generic examples that must be adapted to local installation.
- `docs/`: installation/service map, optional assets, security review and limitations.

## Before using

1. Read [`docs/INSTALLATION_AND_SERVICE_MAP.md`](docs/INSTALLATION_AND_SERVICE_MAP.md), [`docs/FRESH_INSTALL_GAPS.md`](docs/FRESH_INSTALL_GAPS.md), and [`docs/OPTIONAL-EPAPER-ASSETS.md`](docs/OPTIONAL-EPAPER-ASSETS.md).
2. Inspect public configuration examples and supply your own Last.fm, Google, YouTube, Discord, weather and routing credentials.
3. Install the appropriate system packages, Python environments and firmware libraries before enabling any service. The bundled `systemd-snapshot/` files describe an existing Pi and must not be installed verbatim.
4. Run read-only checks: `python3 tools/install_preflight.py` and `python3 tools/prepublish_check.py`. The regression tests are `python3 -m pytest -q tests/` in an isolated environment with testing dependencies installed.
