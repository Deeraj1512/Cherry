"""
Cherry - bootstrap.py

Patch P-10 (M-2, V-7): pythonw-safe logging bootstrap. This module MUST be
imported and setup() MUST run before ANY other Cherry import, so that:

- under pythonw.exe (no console) print() never raises AttributeError
  (sys.stdout is replaced with a log-backed stream);
- in console mode the original stdout keeps working (tee behaviour is not
  needed - prints just stay on the console);
- everything lands in a rotating cherry.log next to this file;
- faulthandler dumps crashes into the same log.
"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cherry.log")


class _LogStream:
    """File-like object that replaces sys.stdout/sys.stderr under pythonw."""

    def __init__(self, logger, level=logging.INFO):
        self._logger = logger
        self._level = level
        self._buf = ""

    def write(self, text):  # noqa: D401 - file-like protocol
        try:
            self._buf += str(text)
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                if line.strip():
                    self._logger.log(self._level, line.rstrip())
        except Exception:
            pass

    def flush(self):
        pass

    def isatty(self):
        return False


def setup() -> None:
    """Install the rotating log + stdout shim. Idempotent and never raises."""
    try:
        handler = RotatingFileHandler(
            LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(threadName)s %(message)s",
            handlers=[handler],
        )
    except Exception:
        # Even if the log file cannot be opened, keep the process alive.
        handler = None

    log = logging.getLogger("cherry.stdout")

    # Only shim stdout when there is no usable console (pythonw.exe):
    # under a real console the original stream keeps working normally.
    has_console = False
    try:
        original = sys.stdout
        has_console = bool(original) and original.fileno() >= 0
    except Exception:
        has_console = False

    if not has_console:
        try:
            sys.stdout = _LogStream(log)
            sys.stderr = _LogStream(log, logging.ERROR)
        except Exception:
            pass

    try:
        import faulthandler

        faulthandler.enable(open(LOG_PATH, "a", encoding="utf-8"))
    except Exception:
        pass
