"""
Start ProfitBridge.

    python serve.py          (or start.bat on Windows)

Everything it needs is built in bootstrap/application.py. This file only reads the
port from config and opens the dashboard in a browser.
"""

from __future__ import annotations

import threading
import webbrowser

import uvicorn

import config
from bootstrap.application import app

if __name__ == "__main__":
    if config.OPEN_DASHBOARD:
        threading.Timer(2.0, webbrowser.open, [f"http://127.0.0.1:{config.PORT}/"]).start()
    uvicorn.run(app, host=config.HOST, port=config.PORT, proxy_headers=config.BEHIND_PROXY)
