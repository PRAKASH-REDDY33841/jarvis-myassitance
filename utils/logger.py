"""Local rotating file and console logger for JARVIS."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from utils.paths import LOGS_DIR, ensure_directories

_LOGGER_INITIALIZED = False


def get_logger(name: str = "jarvis") -> logging.Logger:
    """Return a configured logger writing to logs/jarvis.log and stdout."""
    global _LOGGER_INITIALIZED
    root_logger = logging.getLogger("jarvis")

    if not _LOGGER_INITIALIZED:
        ensure_directories()
        root_logger.setLevel(logging.INFO)
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

        log_file: Path = LOGS_DIR / "jarvis.log"
        file_handler = RotatingFileHandler(
            log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        file_handler.setLevel(logging.INFO)

        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        console_handler.setLevel(logging.INFO)

        root_logger.addHandler(file_handler)
        root_logger.addHandler(console_handler)
        root_logger.propagate = False
        _LOGGER_INITIALIZED = True

    if name == "jarvis":
        return root_logger
    return root_logger.getChild(name)
