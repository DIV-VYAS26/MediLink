"""
Gold-standard mapping check.

tests/gold/mapping_gold.json lists inputs with the expected outcome. TODAY it is only a regression
baseline generated from the loaded data (see its _status field). It protects against accidental
changes, but only a clinician-reviewed file proves the mappings are RIGHT: run
`python scripts/check_gold_review.py` as a release gate; it fails until a reviewer has signed off.
"""
import json
from pathlib import Path

import pytest

GOLD = json.loads((Path(__file__).parent / "gold" / "mapping_gold.json").read_text(encoding="utf-8"))
ENTRIES = GOLD["entries"]


def _outcome(client, entry):
    r = client.post("/$translate", json={"source_code": entry["input"]})
    if r.status_code == 409:
        return "ambiguous", None, None
    if r.status_code == 404:
        return "unknown", None, None
    body = r.json()
    return ("mapped" if body["tm2_code"] else "unmapped"), body["tm2_code"], body["namaste_code"]


@pytest.mark.parametrize("entry", ENTRIES, ids=[e["input"] for e in ENTRIES])
def test_gold_entry(client, entry):
    outcome, tm2, namaste = _outcome(client, entry)
    assert outcome == entry["expect"]
    if entry["expect"] in ("mapped", "unmapped"):
        assert tm2 == entry["tm2_code"] and namaste == entry["namaste_code"]


def test_gold_set_has_all_outcome_kinds():
    assert {e["expect"] for e in ENTRIES} == {"mapped", "unmapped", "ambiguous", "unknown"}


def test_accuracy_report(client):
    correct = sum(_outcome(client, e)[0] == e["expect"] for e in ENTRIES)
    assert correct == len(ENTRIES), f"{correct}/{len(ENTRIES)} gold entries agree"
