"""
How ProfitBridge logs.

Three places at once:
  storage/logs/bridge.log   rotating text file, 5 MB each
  the console               the window start.bat opens
  the logs table            per account, shown on the Logs page
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

import config
from app.models import database as db


# Every logger ProfitBridge writes to. A line from any of these reaches the Logs page;
# anything else (a library) only gets there when it is a warning or an error.
OUR_LOGGERS = ("bridge", "dashboard", "groww", "rh_client", "rh_login")

log = logging.getLogger("bridge")


def setup_logging() -> None:
    root = logging.getLogger()
    if any(getattr(h, "_bridge", False) for h in root.handlers):
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    file_handler = RotatingFileHandler(config.LOG_DIR / "bridge.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(fmt)
    file_handler._bridge = True  # type: ignore[attr-defined]
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    console._bridge = True  # type: ignore[attr-defined]
    db_handler = db.DBLogHandler(logging.DEBUG if config.LOG_LEVEL == "DEBUG" else logging.INFO)
    # ProfitBridge's own modules from INFO up (DEBUG when LOG_LEVEL=DEBUG),
    # anything else only from WARNING up, so other libraries cannot flood the page.
    floor = logging.DEBUG if config.LOG_LEVEL == "DEBUG" else logging.INFO
    db_handler.addFilter(lambda r: r.levelno >= logging.WARNING
                         or (r.levelno >= floor and r.name.split(".")[0] in OUR_LOGGERS))
    db_handler._bridge = True  # type: ignore[attr-defined]
    root.addHandler(file_handler)
    root.addHandler(console)
    root.addHandler(db_handler)
    root.setLevel(logging.DEBUG if config.LOG_LEVEL == "DEBUG" else logging.INFO)
    for noisy in ("httpx2", "httpx", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    log.info("Logging at %s. Everything is in %s and on the Logs page.", config.LOG_LEVEL, config.LOG_DIR / "bridge.log")
