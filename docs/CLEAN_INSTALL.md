# Clean installation

The release candidate is designed for a fresh Debian installation on Raspberry Pi.

## Quick start

Clone the release branch and run the installer as root:

    git clone --branch release/v1.0.0-rc1 https://github.com/statticus19/VinylPi.git
    cd VinylPi
    sudo bash install.sh

The installer is interactive. It asks for the values that cannot safely be distributed in a public repository, generates secrets locally, detects ALSA devices, creates the required virtual environments, installs system packages, writes configuration files with restrictive permissions, creates systemd units, and provides separate validation checks.

Use a fresh system only. Clone outside /home/vinyl. Do not run this on an existing installation. Run `sudo bash install.sh --check-only` for a command inventory and `sudo bash install.sh --validate` after installation. Use HTTPS for dashboard access.

## External account setup

Depending on the features selected, the installer may still require browser-based setup for Last.fm API credentials and account authorization, Google Calendar OAuth client credentials, YouTube Data API credentials, Discord bot token and recipient ID, a routing-provider API key, Tailscale installation/login, and CrowPanel firmware flashing/Wi-Fi configuration.

These are deliberately not embedded in the public repository.

## Safety model

The installer does not copy files from the systemd-snapshot directory into /etc/systemd/system. Those files document the original installation and may contain historical, site-specific assumptions.

Dashboard restart permissions are provided by the small support/vinylpi-control-server helper and an explicit service allow-list.
