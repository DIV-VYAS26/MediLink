"""
Application-level dependencies and shared singleton state.

Manages the hash index singleton so it is loaded once
at startup and reused across all requests — avoids reloading per request.
"""
from __future__ import annotations

import logging
from typing import Optional

from indexing.hash_index import TerminologyHashIndex
from indexing.build_indexes import build_hash_index_from_db

logger = logging.getLogger("ayush_emr.api.dependencies")

# ------------------------------------------------------------------ #
#  Application State                                                  #
# ------------------------------------------------------------------ #

class AppState:
    """Holds the singleton instances shared across the application lifetime."""

    def __init__(self) -> None:
        self._hash_index: Optional[TerminologyHashIndex] = None

    def init_hash_index(self) -> TerminologyHashIndex:
        """Build (or rebuild) the index from the database."""
        self._hash_index = build_hash_index_from_db()
        logger.info(f"Hash index initialised: {len(self._hash_index)} records.")
        return self._hash_index

    @property
    def hash_index(self) -> Optional[TerminologyHashIndex]:
        return self._hash_index


# Singleton application state
_app_state: AppState = AppState()


def get_app_state() -> AppState:
    return _app_state


# ------------------------------------------------------------------ #
#  FastAPI Dependencies                                               #
# ------------------------------------------------------------------ #

def get_hash_index() -> TerminologyHashIndex:
    """
    FastAPI dependency. Returns the shared hash index.
    If not yet initialised (e.g., startup failed), builds it on demand.
    """
    state = _app_state
    if state.hash_index is None:
        logger.warning("Hash index not initialised at startup; building on demand.")
        state.init_hash_index()
    return state.hash_index
