"""Structured event log for agentd — chat, actions, provider failovers.

Separate from the process stdout log: this is a durable record under
state_dir()/actions.log so a failed chat action (e.g. the 2026-07-15
GN5008/CH5002 removal that silently did nothing) leaves a trace. Handler
setup is lazy — importing this module touches nothing; the file is created
on the first get_logger() call.
"""
from __future__ import annotations

import logging

from .config import state_dir

_LOGGER_NAME = "agentd"
_configured = False


def get_logger() -> logging.Logger:
    global _configured
    logger = logging.getLogger(_LOGGER_NAME)
    if not _configured:
        try:
            handler = logging.FileHandler(state_dir() / "actions.log")
        except OSError:
            # never let logging setup break a chat turn
            handler = logging.NullHandler()
        else:
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)s %(message)s")
            )
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
        _configured = True
    return logger
