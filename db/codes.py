"""
Interpretation of the source ``tm2_code`` column.

In the NAMASTE dataset that column holds one of two things:
  * the concept's own NAMASTE hierarchical code, e.g. ``AA-1.2``, ``A-9``      (about 89% of rows)
  * a compound ``<ICD-11 TM2 code> (<NAMASTE code>)``, e.g. ``SR11 (AAA-1)``  (about 11% of rows)

Only the compound form carries an ICD-11 TM2 code. Treating the whole column as a TM2 code (as the
original ingestion did) claims mappings that do not exist, so every output derives the two codes
separately with ``parse_source_code``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# "SL41(EA-3)", "SR10\xa0 (AAA-2.1)": TM2 code, optional spaces, NAMASTE code in brackets
_COMPOUND = re.compile(r"^\s*([^()\s]+)\s*\(\s*([^()]+?)\s*\)\s*$")


@dataclass(frozen=True)
class ParsedCode:
    namaste_code: Optional[str]
    icd11_tm2_code: Optional[str]


def clean_text(value: Optional[str]) -> Optional[str]:
    """Collapse all whitespace (including non-breaking spaces); None for empty."""
    if value is None:
        return None
    cleaned = " ".join(str(value).replace("\xa0", " ").split())
    return cleaned or None


def parse_source_code(raw: Optional[str]) -> ParsedCode:
    text = clean_text(raw)
    if text is None:
        return ParsedCode(None, None)
    match = _COMPOUND.match(text)
    if match:
        return ParsedCode(namaste_code=match.group(2), icd11_tm2_code=match.group(1))
    return ParsedCode(namaste_code=text, icd11_tm2_code=None)
