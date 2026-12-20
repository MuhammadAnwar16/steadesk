"""One place to configure Steadesk's logging.

Modules log through ``logging.getLogger(__name__)``; entry points call
``configure_logging()``. ``STEADESK_LOG_LEVEL`` (DEBUG, INFO, WARNING...) overrides
the default; DEBUG shows every model call and tool result.
"""

from __future__ import annotations

import logging
import os

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def configure_logging(default_level: str = "INFO") -> None:
    level = os.environ.get("STEADESK_LOG_LEVEL", default_level).upper()
    logging.basicConfig(level=logging.WARNING, format=FORMAT, datefmt="%H:%M:%S")
    # Our own modules at the chosen level; third-party libraries stay at WARNING.
    logging.getLogger("steadesk").setLevel(getattr(logging, level, logging.INFO))
