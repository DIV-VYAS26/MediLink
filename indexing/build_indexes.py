"""Factories for the in-memory terminology index."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from indexing.hash_index import TerminologyHashIndex


def build_hash_index(json_path: Optional[Path] = None) -> TerminologyHashIndex:
    """Build the index from a processed JSON file (tests and tooling)."""
    return TerminologyHashIndex(data_path=json_path)


def build_hash_index_from_db() -> TerminologyHashIndex:
    """Build the index from the database, the single source of truth."""
    from db.session import SessionLocal

    with SessionLocal() as db:
        return TerminologyHashIndex.from_database(db)
