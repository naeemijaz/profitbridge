"""
The Cloudflare quick tunnel.

TradingView has to reach this computer from the internet. `cloudflared tunnel --url ...`
prints a public https address; this module starts it, reads that address and saves it as
PUBLIC_URL, so the webhook URL shown on the Tickers page is always the right one.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import config

log = logging.getLogger("dashboard")


# ============================================================================= tunnel
# Runs "cloudflared tunnel --url http://localhost:PORT" for you, reads the public
# address it prints and saves it as PUBLIC_URL.
TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


_tunnel: dict[str, Any] = {"proc": None, "running": False, "url": None, "error": None, "started": None, "lines": []}


def _find_cloudflared() -> str | None:
    found = shutil.which("cloudflared")
    if found:
        return found
    for candidate in (r"C:\Program Files (x86)\cloudflared\cloudflared.exe", r"C:\Program Files\cloudflared\cloudflared.exe"):
        if Path(candidate).exists():
            return candidate
    return None


def _tunnel_reader(proc: subprocess.Popen) -> None:
    try:
        for raw in proc.stdout:  # type: ignore[union-attr]
            line = raw.strip()
            if not line:
                continue
            _tunnel["lines"] = (_tunnel["lines"] + [line])[-30:]
            match = TUNNEL_URL_RE.search(line)
            if match and _tunnel["url"] != match.group(0) and _tunnel["proc"] is proc:
                _tunnel["url"] = match.group(0)
                try:
                    config.update_settings({"PUBLIC_URL": match.group(0)})
                except Exception:  # noqa: BLE001
                    log.exception("Could not save the tunnel address")
                log.info("Tunnel is up: %s (saved as public address)", match.group(0))
    finally:
        code = proc.wait()
        if _tunnel["proc"] is proc:
            _tunnel.update(running=False, proc=None)
            if not _tunnel["url"]:
                _tunnel["error"] = "cloudflared stopped before giving an address. " + " | ".join(_tunnel["lines"][-3:])
            log.warning("Tunnel stopped (exit code %s)", code)


def start_tunnel() -> dict[str, Any]:
    if _tunnel["running"]:
        return tunnel_status()
    exe = _find_cloudflared()
    if not exe:
        _tunnel.update(error="cloudflared is not installed. Run:  winget install Cloudflare.cloudflared  then restart start.bat.")
        return tunnel_status()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(
            [exe, "tunnel", "--no-autoupdate", "--url", f"http://localhost:{config.PORT}"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", creationflags=flags,
        )
    except OSError as exc:
        _tunnel.update(error=f"Could not start cloudflared: {exc}")
        return tunnel_status()
    _tunnel.update(proc=proc, running=True, url=None, error=None, started=time.time(), lines=[])
    threading.Thread(target=_tunnel_reader, args=(proc,), daemon=True, name="tunnel-reader").start()
    log.info("Starting Cloudflare tunnel for port %s", config.PORT)
    return tunnel_status()


def stop_tunnel() -> dict[str, Any]:
    proc = _tunnel["proc"]
    _tunnel.update(proc=None, running=False, url=None)
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.info("Tunnel stopped")
    return tunnel_status()


def tunnel_status() -> dict[str, Any]:
    return {
        "running": _tunnel["running"], "url": _tunnel["url"], "error": _tunnel["error"], "started": _tunnel["started"],
        "installed": _find_cloudflared() is not None, "autostart": config.TUNNEL_AUTOSTART,
        "webhook_url": f"{_tunnel['url']}/webhook" if _tunnel["url"] else None,
    }


def running() -> bool:
    """True while cloudflared is up. Read by the status pills in the dashboard."""
    return bool(_tunnel["running"])
