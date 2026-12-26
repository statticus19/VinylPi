# VinylPi

VinylPi is a self-hosted music automation and media platform built around vinyl playback.

It captures and streams audio from a turntable, identifies what is playing, scrobbles listening activity, automates Apple Music and YouTube playlists, and exposes the experience through web, e-paper, and TV interfaces. Supporting services provide monitoring, notifications, deployment management, and integration with the rest of a home media environment.

What began as a Raspberry Pi vinyl-streaming project has grown into a modular personal music platform, with components for audio processing, music identification, service automation, dashboards, displays, and companion applications.

**Status:** Release candidate under clean-install validation. The installer is intended for a fresh Debian-based Raspberry Pi, but this RC has not yet been exercised end-to-end on a clean physical Pi.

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

1. Read [`docs/CLEAN_INSTALL.md`](docs/CLEAN_INSTALL.md), [`docs/RELEASE_CANDIDATE.md`](docs/RELEASE_CANDIDATE.md), and [`docs/OPTIONAL-EPAPER-ASSETS.md`](docs/OPTIONAL-EPAPER-ASSETS.md).
2. For a clean installation, run `sudo bash install.sh` and answer the guided configuration prompts. Secrets are written outside the repository.
3. The bundled `systemd-snapshot/` files are historical references only; the installer generates new parameterized units and does not install those snapshots verbatim.
4. Run `sudo bash install.sh --check-only` before installation and `sudo bash install.sh --validate` afterward. The regression tests remain useful in an isolated development environment.
