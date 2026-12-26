#!/usr/bin/env python3
"""Restricted root controller for the VinylPi dashboard."""
from __future__ import annotations
import os, socket, subprocess
SOCKET = "/run/vinylpi-control.sock"
ALLOWED = {
    "alsaloop.service","darkice.service","icecast2.service","music-bridge.service",
    "pi-epaper.service","vinyl-hls.service","vinyl-learning.service",
    "vinyl-orchestrator.service","vinylpi-dashboard.service","vinylpi-health-monitor.service",
}
def handle(command: str) -> str:
    command = command.strip()
    if command == "reboot":
        subprocess.Popen(["/usr/bin/systemctl","reboot"])
        return "OK\n"
    if command.startswith("restart "):
        unit = command[8:].strip()
        if unit not in ALLOWED:
            return "ERR\n"
        result = subprocess.run(["/usr/bin/systemctl","restart",unit],
                                timeout=60, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, check=False)
        return "OK\n" if result.returncode == 0 else "ERR\n"
    return "ERR\n"
def main():
    try: os.unlink(SOCKET)
    except FileNotFoundError: pass
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(SOCKET); os.chmod(SOCKET, 0o660); server.listen(8)
        while True:
            conn,_ = server.accept()
            with conn:
                try:
                    command = conn.recv(256).decode("ascii","strict")
                    conn.sendall(handle(command).encode("ascii"))
                except Exception:
                    conn.sendall(b"ERR\n")
if __name__ == "__main__":
    main()
