"""Release gate: fails until the gold mapping set has been reviewed by a qualified person."""
import json
import sys
from pathlib import Path

gold = json.loads((Path(__file__).resolve().parent.parent / "tests" / "gold" / "mapping_gold.json").read_text("utf-8"))
if not gold.get("reviewed_by") or not gold.get("reviewed_on"):
    print("FAIL: tests/gold/mapping_gold.json has not been clinician-reviewed (reviewed_by / reviewed_on empty).")
    sys.exit(1)
print(f"OK: reviewed by {gold['reviewed_by']} on {gold['reviewed_on']} ({len(gold['entries'])} entries)")
