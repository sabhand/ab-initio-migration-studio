# Generated copy of abinitio_migration_studio.helpers.logging_utils.
# Source of truth is the package; regenerate after editing it there.
"""Logging helpers for generated migration jobs: one logger per job,
console output with timestamps, and a ``log_step`` context manager that
logs the start/end (and elapsed time) of each pipeline step.
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from typing import Iterator

__all__ = ["get_logger", "log_step"]


def get_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    """Return a logger writing ``HH:MM:SS LEVEL name: message`` to stderr."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s",
                              datefmt="%H:%M:%S")
        )
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
    return logger


@contextmanager
def log_step(logger: logging.Logger, step: str) -> Iterator[None]:
    """Log the start and end of a step, with elapsed seconds."""
    logger.info("START %s", step)
    started = time.monotonic()
    try:
        yield
    except Exception:
        logger.exception("FAILED %s after %.2fs", step, time.monotonic() - started)
        raise
    logger.info("DONE %s (%.2fs)", step, time.monotonic() - started)
