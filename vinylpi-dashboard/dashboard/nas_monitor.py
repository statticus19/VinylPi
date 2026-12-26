"""Generic, opt-in NAS connectivity checks for the VinylPi health monitor.

Configure VINYLPI_NAS_DEVICES_JSON with a JSON array of device definitions:
[
  {
    "id": "primary",
    "name": "Primary NAS",
    "ip": "100.64.0.10",
    "services": [
      {"label": "DSM", "port": 5001, "route": "/", "https": true},
      {"label": "Plex", "port": 32400, "route": "/identity"},
      {"label": "Syncthing", "port": 8384, "route": "/"}
    ]
  }
]

Addresses are configuration, never hard-coded into the public source.
"""
import json
import os
import socket
import ssl
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

_CACHE = {"at": 0.0, "items": []}
_LOCK = threading.Lock()


def _config():
    config_file = os.getenv("VINYLPI_NAS_DEVICES_FILE", "").strip()
    if config_file:
        if not os.path.exists(config_file):
            return []
        try:
            with open(config_file, "r", encoding="utf-8") as stream:
                devices = json.load(stream)
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("NAS configuration file could not be read") from exc
    else:
        raw = os.getenv("VINYLPI_NAS_DEVICES_JSON", "").strip()
        if not raw:
            return []
        devices = json.loads(raw)
    if not isinstance(devices, list):
        raise ValueError("VINYLPI_NAS_DEVICES_JSON must be a JSON array")
    return devices


def _port(ip, port):
    started = time.monotonic()
    try:
        with socket.create_connection((ip, int(port)), timeout=2.5):
            return {"reachable": True, "ms": round((time.monotonic() - started) * 1000)}
    except (OSError, TimeoutError, ValueError):
        return {"reachable": False, "ms": None}


def _http(ip, service):
    port = int(service["port"])
    route = service.get("route", "/")
    https = bool(service.get("https", False))
    scheme = "https" if https else "http"
    req = Request(
        f"{scheme}://{ip}:{port}{route}",
        headers={"User-Agent": "VinylPi-Monitor/1"},
        method="GET",
    )
    try:
        context = ssl._create_unverified_context() if https else None
        with urlopen(req, timeout=3, context=context) as resp:
            return resp.status in (200, 401, 403)
    except HTTPError as exc:
        return exc.code in (401, 403)
    except (URLError, OSError, TimeoutError, ValueError):
        return False


def _tailscale():
    try:
        result = subprocess.run(
            ["tailscale", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        data = json.loads(result.stdout)
        peers = {}
        for peer in data.get("Peer", {}).values():
            for ip in peer.get("TailscaleIPs", []):
                peers[ip] = {
                    "online": bool(peer.get("Online", False)),
                    "active": bool(peer.get("Active", False)),
                    "relay": peer.get("Relay", "") or None,
                }
        return peers
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def _device(device, peers):
    device_id = str(device["id"])
    name = str(device.get("name", device_id))
    ip = str(device["ip"])
    services = device.get("services", [])
    checks = {}
    ports = {}

    for service in services:
        label = str(service["label"])
        port = int(service["port"])
        ports[label] = _port(ip, port)
        checks[label] = _http(ip, service) if ports[label]["reachable"] else False

    return {
        "id": device_id,
        "name": name,
        "ip": ip,
        "tailscale": peers.get(ip),
        "ports": ports,
        "checks": checks,
    }


def sample(force=False):
    with _LOCK:
        now = time.monotonic()
        if not force and _CACHE["items"] and now - _CACHE["at"] < 30:
            return {"checked_at": _CACHE["checked_at"], "devices": _CACHE["items"]}

        devices = _config()
        peers = _tailscale()
        with ThreadPoolExecutor(max_workers=max(1, min(8, len(devices) or 1))) as pool:
            items = list(pool.map(lambda device: _device(device, peers), devices))

        checked_at = time.time()
        _CACHE.update(at=now, items=items, checked_at=checked_at)
        return {"checked_at": checked_at, "devices": items}
