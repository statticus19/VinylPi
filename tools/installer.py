#!/usr/bin/env python3
from __future__ import annotations
import argparse
from xml.sax.saxutils import escape
import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys

ROOT = Path(os.environ.get("VINYLPI_SOURCE_ROOT", Path(__file__).resolve().parents[1])).resolve()
USER = "vinyl"
HOME = Path("/home") / USER
CONFIG = Path("/etc/vinylpi")
ENV = CONFIG / "vinylpi.env"

PACKAGES = [
    "python3","python3-venv","python3-pip","python3-dev","build-essential",
    "git","curl","ca-certificates","ffmpeg","alsa-utils","libasound2-dev",
    "darkice","icecast2","fonts-dejavu-core"
]

def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)

def ask(prompt, default=""):
    v = input(f"{prompt}" + (f" [{default}]" if default else "") + ": ").strip()
    return v or default

def secret(prompt):
    return getpass.getpass(prompt + ": ").strip()

def yes(prompt, default=True):
    v = input(f"{prompt} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    return default if not v else v in ("y","yes")

def write(path: Path, text: str, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=mode, exist_ok=True)
    os.chmod(path, mode)
    path.write_text(text)
    os.chmod(path, mode)

def scrypt(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    return salt.hex() + ":" + digest.hex()

def install_packages():
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    run(["apt-get","update"], env=env)
    run(["apt-get","install","-y",*PACKAGES], env=env)

def ensure_user():
    if subprocess.run(["id",USER], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        run(["useradd","--create-home","--shell","/bin/bash",USER])
    HOME.mkdir(parents=True, exist_ok=True)
    run(["chown",f"{USER}:{USER}",str(HOME)])
    HOME.chmod(0o750)

def install_source():
    target = HOME / "VinylPi"
    if target.exists():
        raise SystemExit(f"{target} exists; remove it for a clean install.")
    shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns(".git","__pycache__","*.pyc"))
    run(["chown","-R",f"{USER}:{USER}",str(target)])
    for name in ("pi_epaper","music-bridge","vinylpi-dashboard","vinyl_orchestrator","vinylpi-guest"):
        dst = HOME / name
        if dst.exists():
            raise SystemExit(f"Refusing to replace {dst}")
        shutil.copytree(target / name, dst)
        run(["chown","-R",f"{USER}:{USER}",str(dst)])

def venv(path: Path, requirements: Path):
    run(["runuser","-u",USER,"--","python3","-m","venv",str(path)])
    run(["runuser","-u",USER,"--",str(path/"bin/pip"),"install","--upgrade","pip","wheel"])
    run(["runuser","-u",USER,"--",str(path/"bin/pip"),"install","-r",str(requirements)])

def capture_device():
    print("\nDetected ALSA capture devices:")
    try:
        print(subprocess.check_output(["arecord","-l"], text=True))
    except Exception:
        print("Unable to enumerate devices.")
    return ask("ALSA capture device", "plughw:CARD=CODEC,DEV=0")

def playback_device():
    v = ask("ALSA playback device for passthrough ('none' to skip)", "none")
    return None if v.lower() == "none" else v

def configure():
    print("\n--- VinylPi configuration ---")
    tz = ask("Timezone", "UTC")
    luser = ask("Last.fm username")
    lkey = secret("Last.fm API key")
    lsecret = secret("Last.fm API secret")
    lpass = secret("Last.fm password (used only to generate the local session hash)") if luser else ""
    lhash = hashlib.md5(lpass.encode()).hexdigest() if lpass else ""

    dash_user = ask("Dashboard username", USER)
    dash_pass = secret("Dashboard password (minimum 12 characters)")
    if len(dash_pass) < 12:
        raise SystemExit("Dashboard password must be at least 12 characters.")
    dash_hash = scrypt(dash_pass)
    dash_session = secrets.token_urlsafe(48)

    source_pw = secret("Icecast source password")
    relay_pw = secret("Icecast relay password")
    admin_pw = secret("Icecast admin password")
    if not all((source_pw, relay_pw, admin_pw)):
        raise SystemExit("All three Icecast passwords are required.")
    mount = "vinyl"
    capture = capture_device()
    playback = playback_device()

    weather_label = ask("Weather label", "Local weather")
    lat = ask("Weather latitude")
    lon = ask("Weather longitude")
    unit = ask("Temperature unit", "fahrenheit")

    route_enabled = yes("Enable drive-time estimates", True)
    route_key = secret("Routing API key") if route_enabled else ""
    route_origin = secret("Routing origin address") if route_enabled else ""

    discord_enabled = yes("Enable private Discord notifications", False)
    discord_token = secret("Discord bot token") if discord_enabled else ""
    discord_user = ask("Discord recipient user ID") if discord_enabled else ""
    public_url = ask("Private dashboard URL for notification links", "")

    guest = yes("Enable the separate guest listening page", True)
    learning = yes("Enable the optional learning service", False)
    calendars = yes("Enable Google Calendar on the display", False)
    google_redirect = ask("Google Calendar HTTPS OAuth redirect URI", "") if calendars else ""
    google_client = ask("Google Calendar OAuth client JSON path", "") if calendars else ""
    if calendars and (not google_redirect or not google_client):
        raise SystemExit("Calendar was enabled, but its OAuth redirect URI and client JSON path were not provided.")
    youtube = yes("Enable YouTube playlist features", False)
    youtube_client = ask("YouTube Desktop OAuth client JSON path (blank to authorize later)", "") if youtube else ""
    nas = ask("NAS monitoring JSON array (blank to configure later)", "")

    pi_config = {
        "host":"0.0.0.0","port":5001,"timezone":tz,"idle_seconds":600,
        "lastfm_poll_seconds":15,"state_file":"state/playback.json",
        "lastfm":{"username":luser,"api_key":""},
        "weather":{"label":weather_label,"latitude":float(lat) if lat else None,
                   "longitude":float(lon) if lon else None,"temperature_unit":unit},
        "google":{"token_file":"token.json","calendars":[]},
        "corner":{"enabled":True,"seconds":900,"uk":True,"stats":True,"sun":True,"pokemon":True},
        "routing":{"enabled":route_enabled,"api_key":"","origin_address":route_origin,
                   "origin_coordinates":None,"cache_seconds":86400,
                   "cache_file":"state/routes.json","address_overrides":{}}
    }
    if google_client:
        src = Path(google_client).expanduser().resolve()
        if not src.is_file():
            raise SystemExit(f"Google OAuth client file not found: {src}")
        shutil.copy2(src, HOME/"pi_epaper/dashboard_oauth_credentials.json")
        os.chmod(HOME/"pi_epaper/dashboard_oauth_credentials.json", 0o600)
        run(["chown",f"{USER}:{USER}",str(HOME/"pi_epaper/dashboard_oauth_credentials.json")])
    secrets_dir = HOME/"music-bridge/secrets"
    secrets_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(secrets_dir, 0o700)
    run(["chown","-R",f"{USER}:{USER}",str(secrets_dir)])
    if youtube_client:
        src = Path(youtube_client).expanduser().resolve()
        if not src.is_file():
            raise SystemExit(f"YouTube OAuth client file not found: {src}")
        shutil.copy2(src, secrets_dir/"youtube-client.json")
        os.chmod(secrets_dir/"youtube-client.json", 0o600)
        run(["chown",f"{USER}:{USER}",str(secrets_dir/"youtube-client.json")])
    if google_redirect:
        pi_config["google"]["token_file"] = "state/dashboard-oauth/token.json"
    write(HOME/"pi_epaper/config.json", json.dumps(pi_config, indent=2)+"\n")
    run(["chown",f"{USER}:{USER}",str(HOME/"pi_epaper/config.json")])

    bridge_token = secrets.token_urlsafe(32)
    env = f"""VINYLPI_DASHBOARD_USER={dash_user}
VINYLPI_DASHBOARD_PASSWORD_SCRYPT={dash_hash}
VINYLPI_DASHBOARD_SESSION_SECRET={dash_session}
VINYLPI_DASHBOARD_COOKIE_SECURE=true
VINYLPI_STREAM_URL=http://127.0.0.1:8000/{mount}
VINYLPI_STREAM_LAN_URL=http://127.0.0.1:8000/{mount}
VINYLPI_MUSIC_BRIDGE_TOKEN={bridge_token}
MUSIC_BRIDGE_TOKEN={bridge_token}
LASTFM_API_KEY={lkey}
LASTFM_API_SECRET={lsecret}
LASTFM_USERNAME={luser}
LASTFM_PASSWORD_HASH={lhash}
ICECAST_URL=http://127.0.0.1:8000
ICECAST_MOUNT=/{mount}
ICECAST_METADATA_USERNAME=admin
ICECAST_METADATA_PASSWORD={admin_pw}
ICECAST_METADATA_URL=http://127.0.0.1:8000
SILENCE_THRESHOLD_DB=-35
VINYLPI_DASHBOARD_PUBLIC_URL={public_url}
MUSIC_BRIDGE_DISCORD_BOT_TOKEN={discord_token}
MUSIC_BRIDGE_DISCORD_USER_ID={discord_user}
ORS_API_KEY={route_key}
VINYLPI_NAS_DEVICES_FILE=/etc/vinylpi/nas.json
VINYLPI_HEALTH_TIMEZONE={tz}
VINYLPI_YOUTUBE_ENABLED={'true' if youtube else 'false'}
VINYLPI_CALENDAR_ENABLED={'true' if calendars else 'false'}
VINYLPI_GOOGLE_CALENDAR_REDIRECT_URI={google_redirect}
"""
    CONFIG.mkdir(parents=True, exist_ok=True)
    nas_config = nas.strip()
    if nas_config:
        try:
            parsed_nas = json.loads(nas_config)
            if not isinstance(parsed_nas, list): raise ValueError()
            write(CONFIG/"nas.json", json.dumps(parsed_nas, indent=2)+"\n")
            os.chmod(CONFIG/"nas.json", 0o640)
            run(["chown","root:"+USER,str(CONFIG/"nas.json")])
        except (json.JSONDecodeError, ValueError) as exc:
            raise SystemExit("NAS monitoring configuration must be a valid JSON array.") from exc
    write(ENV, env)
    if youtube_client:
        print("YouTube OAuth client saved to /home/vinyl/music-bridge/secrets/youtube-client.json")
        print("Authorize later with: /home/vinyl/music-bridge/.venv/bin/python /home/vinyl/music-bridge/scripts/youtube_authorize.py --client /home/vinyl/music-bridge/secrets/youtube-client.json --token /home/vinyl/music-bridge/secrets/youtube-token.json")
    write(Path("/etc/darkice.cfg"), f"""[general]
duration = 0
bufferSecs = 5
reconnect = yes

[input]
device = {capture}
sampleRate = 48000
bitsPerSample = 16
channel = 2

[icecast2-0]
serverType = Icecast2
bitrateMode = cbr
format = mp3
bitrate = 320
server = 127.0.0.1
port = 8000
password = {source_pw}
mountPoint = {mount}
name = VinylPi
""")
    write(Path("/etc/icecast2/icecast.xml"), f"""<?xml version="1.0" encoding="UTF-8"?>
<icecast>
  <location>VinylPi</location>
  <admin>admin@localhost</admin>
  <limits><clients>25</clients><sources>2</sources><queue-size>524288</queue-size><client-timeout>30</client-timeout><header-timeout>15</header-timeout><source-timeout>10</source-timeout><burst-size>65535</burst-size></limits>
  <authentication>
    <source-password>{escape(source_pw)}</source-password>
    <relay-password>{escape(relay_pw)}</relay-password>
    <admin-user>admin</admin-user>
    <admin-password>{escape(admin_pw)}</admin-password>
  </authentication>
  <hostname>127.0.0.1</hostname>
  <listen-socket><bind-address>127.0.0.1</bind-address><port>8000</port></listen-socket>
  <fileserve>1</fileserve>
  <paths><basedir>/usr/share/icecast2</basedir><logdir>/var/log/icecast2</logdir><webroot>/usr/share/icecast2/web</webroot><adminroot>/usr/share/icecast2/admin</adminroot></paths>
  <logging><accesslog>access.log</accesslog><errorlog>error.log</errorlog><loglevel>3</loglevel></logging>
</icecast>
""",0o640)
    if subprocess.run(["id","icecast"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        run(["chown","root:icecast","/etc/icecast2/icecast.xml"])
    return guest, learning, playback

def install_units(guest, learning, playback):
    run(["install", "-d", "-m", "0700", "-o", USER, "-g", USER, str(HOME/"pi_epaper/state")])
    units = {
        "darkice.service": f"""[Unit]
Description=VinylPi DarkIce
After=icecast2.service
Requires=icecast2.service
[Service]
ExecStart=/usr/bin/darkice -c /etc/darkice.cfg
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
""",
        "music-bridge.service": f"""[Unit]
Description=VinylPi Music Bridge
After=network-online.target
Wants=network-online.target
[Service]
User={USER}
WorkingDirectory={HOME/'music-bridge'}
EnvironmentFile={ENV}
ExecStart={HOME/'music-bridge'}/.venv/bin/uvicorn music_bridge.app:app --host 127.0.0.1 --port 8765 --no-access-log
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=true
StateDirectory=music-bridge
Environment=MUSIC_BRIDGE_DB=/var/lib/music-bridge/jobs.db
UMask=0077
[Install]
WantedBy=multi-user.target
""",
        "pi-epaper.service": f"""[Unit]
Description=VinylPi E-paper
After=network-online.target
Wants=network-online.target
[Service]
User={USER}
WorkingDirectory={HOME/'pi_epaper'}
EnvironmentFile={ENV}
ExecStart={HOME/'pi_epaper'}/.venv/bin/python {HOME/'pi_epaper'}/display_service.py
Restart=on-failure
RestartSec=10
UMask=0077
[Install]
WantedBy=multi-user.target
""",
        "vinyl-orchestrator.service": f"""[Unit]
Description=VinylPi Recognition Orchestrator
After=darkice.service
Requires=darkice.service
[Service]
User={USER}
WorkingDirectory={HOME/'pi_epaper'}
EnvironmentFile={ENV}
ExecStart={HOME/'pi_epaper'}/.venv-orchestrator/bin/python {HOME/'pi_epaper'}/orchestrator_display_ready.py
Restart=on-failure
RestartSec=10
UMask=0077
[Install]
WantedBy=multi-user.target
""",
        "vinylpi-dashboard.service": f"""[Unit]
Description=VinylPi Dashboard
After=network-online.target music-bridge.service pi-epaper.service
Wants=network-online.target
[Service]
User={USER}
WorkingDirectory={HOME/'vinylpi-dashboard'}
StateDirectory=vinylpi-dashboard
StateDirectoryMode=0700
ReadWritePaths={HOME}/pi_epaper/state {HOME}/pi_epaper/config.json
EnvironmentFile={ENV}
ExecStart={HOME/'vinylpi-dashboard'}/.venv/bin/uvicorn dashboard.main:app --host 127.0.0.1 --port 8780
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=true
UMask=0077
[Install]
WantedBy=multi-user.target
""",
        "vinylpi-health-monitor.service": f"""[Unit]
Description=VinylPi Health Monitor
After=music-bridge.service
[Service]
Type=oneshot
User={USER}
WorkingDirectory={HOME/'music-bridge'}
EnvironmentFile={ENV}
Environment=PYTHONPATH={HOME/'music-bridge'}
Environment=VINYLPI_HEALTH_DB=/home/{USER}/.local/share/vinylpi-health/incidents.db
ExecStart={HOME/'music-bridge'}/.venv/bin/python {HOME/'music-bridge'}/scripts/vinylpi_health_monitor.py 
""",
        "vinylpi-health-monitor.timer": """[Unit]
Description=VinylPi Health Monitor Timer
[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
Persistent=true
[Install]
WantedBy=timers.target
""",
    }
    if guest:
        units["vinylpi-guest-player.service"] = f"""[Unit]
Description=VinylPi Guest Player
After=icecast2.service
[Service]
User={USER}
WorkingDirectory={HOME/'vinylpi-guest'}
EnvironmentFile={ENV}
ExecStart=/usr/bin/python3 {HOME/'vinylpi-guest'}/guest_player.py
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=true
[Install]
WantedBy=multi-user.target
"""
    if learning:
        units["vinyl-learning.service"] = f"""[Unit]
Description=VinylPi Learning Service
After=network-online.target
Wants=network-online.target
[Service]
User={USER}
WorkingDirectory={HOME/"pi_epaper"}
EnvironmentFile={ENV}
ExecStart={HOME/"pi_epaper"}/.venv-learning/bin/python {HOME/"pi_epaper"}/learning_service.py
Restart=on-failure
RestartSec=10
UMask=0077
[Install]
WantedBy=multi-user.target
"""
    if playback:
        units["alsaloop.service"] = f"""[Unit]
Description=VinylPi ALSA Passthrough
After=sound.target
[Service]
User={USER}
ExecStart=/usr/bin/alsaloop -C {playback} -P {playback} -t 50000 -r 48000
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
"""
    unit_dir = Path("/etc/systemd/system")
    libexec = Path("/usr/local/libexec")
    libexec.mkdir(parents=True, exist_ok=True)
    run(["install", "-o", "root", "-g", "root", "-m", "0755",
         str(ROOT/"support/vinylpi-control-server"), str(libexec/"vinylpi-control-server")])
    for suffix in ("socket", "service"):
        name = "vinylpi-control." + suffix
        units[name] = (ROOT/"support"/name).read_text()
    for name, content in units.items():
        write(unit_dir/name, content, 0o644)
    run(["systemctl","daemon-reload"])
    run(["systemctl","restart","icecast2.service"])
    for name in ("icecast2.service","darkice.service","music-bridge.service","pi-epaper.service",
                 "vinyl-orchestrator.service","vinylpi-dashboard.service","vinylpi-health-monitor.timer","vinylpi-control.socket"):
        run(["systemctl","enable","--now",name])
    if guest:
        run(["systemctl","enable","--now","vinylpi-guest-player.service"])
    if learning:
        run(["systemctl","enable","--now","vinyl-learning.service"])
    if playback:
        run(["systemctl","enable","--now","alsaloop.service"])

def install_envs(learning):
    venv(HOME/"pi_epaper/.venv", HOME/"pi_epaper/requirements.txt")
    venv(HOME/"pi_epaper/.venv-orchestrator", HOME/"pi_epaper/requirements-orchestrator.txt")
    if learning:
        venv(HOME/"pi_epaper/.venv-learning", HOME/"pi_epaper/requirements-learning.txt")
    venv(HOME/"music-bridge/.venv", HOME/"music-bridge/requirements.txt")
    venv(HOME/"vinylpi-dashboard/.venv", HOME/"vinylpi-dashboard/requirements.txt")

def validate():
    checks = [
        (["systemctl","is-active","icecast2.service"],"Icecast"),
        (["systemctl","is-active","darkice.service"],"DarkIce"),
        (["systemctl","is-active","music-bridge.service"],"Music Bridge"),
        (["systemctl","is-active","pi-epaper.service"],"E-paper"),
        (["systemctl","is-active","vinyl-orchestrator.service"],"Recognition"),
        (["systemctl","is-active","vinylpi-dashboard.service"],"Dashboard"),
        (["systemctl","is-active","vinylpi-control.socket"],"Dashboard control helper"),
        (["curl","-fsS","http://127.0.0.1:8765/health"],"Music Bridge health"),
        (["curl","-fsS","http://127.0.0.1:8780/health"],"Dashboard health"),
    ]
    failed = []
    for cmd, label in checks:
        try:
            run(cmd,stdout=subprocess.DEVNULL)
            print("PASS",label)
        except Exception:
            print("FAIL",label)
            failed.append(label)
    return 1 if failed else 0

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--validate", action="store_true")
    args = ap.parse_args()
    if os.geteuid() != 0:
        raise SystemExit("Run as root.")
    if args.check_only:
        print("VinylPi RC1 preflight")
        for cmd in ("python3","systemctl","curl","arecord","ffmpeg","darkice","icecast2"):
            print(("PASS " if shutil.which(cmd) else "WARN ")+cmd)
        return 0
    if args.validate:
        return validate()

    for path in (CONFIG, HOME/"VinylPi", HOME/"pi_epaper", HOME/"music-bridge",
                 HOME/"vinylpi-dashboard", HOME/"vinyl_orchestrator", HOME/"vinylpi-guest",
                 Path("/etc/darkice.cfg"), Path("/etc/icecast2/icecast.xml"),
                 Path("/usr/local/libexec/vinylpi-control-server")):
        if path.exists() or path.is_symlink():
            raise SystemExit(f"Fresh installations only. Refusing to replace {path}")
    for pattern in ("vinyl*", "music-bridge.*", "pi-epaper.*", "darkice.service", "alsaloop.service"):
        if any(Path("/etc/systemd/system").glob(pattern)):
            raise SystemExit(f"Existing service matches {pattern}. Installation stopped.")
    skip_apt = os.getenv("VINYLPI_SKIP_APT") == "1"
    if not skip_apt:
        install_packages()
    ensure_user()
    install_source()
    guest, learning, playback = configure()
    install_envs(learning)
    install_units(guest, learning, playback)
    print("\nVinylPi clean installation complete.")
    print("Dashboard: http://127.0.0.1:8780")
    print("Music Bridge: http://127.0.0.1:8765")
    print("Config: /etc/vinylpi/vinylpi.env")
    print("Validate with: sudo bash install.sh --validate")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
