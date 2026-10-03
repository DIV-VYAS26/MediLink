"""
Offline FHIR resource generator: writes CodeSystem / ConceptMap JSON files from the processed records.

It follows the same rules as the live API (api/services/terminology_view.py):
  * only AYUSH records; whitespace normalised
  * the source ``tm2_code`` column is interpreted with ``db.codes.parse_source_code``: only the compound
    form carries a real ICD-11 TM2 code, everything else is unmapped
  * a code that is empty, a placeholder ("-") or shared by several concepts is not published
    (the CodeSystem is then a fragment), so no duplicate codes are emitted
  * no invented text: unknown displays and versions are omitted; the publisher is not the
    Ministry or WHO; resources are "draft" until the owner approves them
"""
from __future__ import annotations

import json
import logging
import os
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from db.codes import clean_text, parse_source_code

logger = logging.getLogger("ayush_emr.etl.fhir_generator")

AYUSH_SYSTEMS = ("Ayurveda", "Siddha", "Unani")

DEFAULT_FHIR_CONFIG: Dict[str, Optional[str]] = {
    "namaste_system_uri": "http://namaste.ayush.gov.in",
    "icd11_tm2_system_uri": "http://id.who.int/icd/release/11/mms",
    "conceptmap_uri": "http://namaste.ayush.gov.in/fhir/ConceptMap/namaste-to-icd11-tm2",
    "publisher": "AYUSH EMR Terminology Microservice (unofficial; not issued by the Ministry of AYUSH or WHO)",
    "status": "draft",
    "version": None,  # supply the real release id; never guessed
}

WHO_COPYRIGHT = (
    "ICD-11 codes are (c) World Health Organization, used under the Creative Commons "
    "Attribution-NoDerivs 3.0 IGO licence. Codes and URIs are reproduced unchanged; anything else is an "
    "addition that does not originate from WHO."
)


def _usable_code(value: Optional[str]) -> Optional[str]:
    code = clean_text(value)
    return code if code and code != "-" else None


class FHIRGenerator:
    """Builds FHIR R4 resources from processed NAMASTE records."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = {**DEFAULT_FHIR_CONFIG, **(config or {})}

    # ── shared selection ────────────────────────────────────────────────────
    def _publishable(self, records: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        coded: List[Tuple[str, Dict[str, Any]]] = []
        invalid = 0
        for r in records:
            if r.get("system") not in AYUSH_SYSTEMS:
                continue
            code = _usable_code(r.get("source_term") or r.get("term")) or _usable_code(r.get("code"))
            if code is None:
                invalid += 1
                continue
            coded.append((code, r))
        counts = Counter(code for code, _ in coded)
        items = []
        for code, r in coded:
            if counts[code] == 1:
                parsed = parse_source_code(r.get("tm2_code"))
                items.append({
                    "code": code,
                    "display": clean_text(r.get("display_name") or r.get("english")) or code,
                    "system": r["system"],
                    "namaste_code": parsed.namaste_code,
                    "tm2_code": parsed.icd11_tm2_code,
                    "relationship": r.get("mapping_relationship", "equivalent"),
                })
        stats = {
            "invalid": invalid,
            "ambiguous_rows": sum(n for n in counts.values() if n > 1),
            "ambiguous_codes": sum(1 for n in counts.values() if n > 1),
        }
        return items, stats

    def _base(self, resource_type: str, rid: str, name: str, title: str, description: str) -> Dict[str, Any]:
        resource: Dict[str, Any] = {
            "resourceType": resource_type,
            "id": rid,
            "name": name,
            "title": title,
            "status": self.config["status"],
            "experimental": False,
            "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "publisher": self.config["publisher"],
            "description": description,
        }
        if self.config.get("version"):
            resource["version"] = self.config["version"]
        return resource

    # ── resources ───────────────────────────────────────────────────────────
    def generate_namaste_codesystem(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        items, stats = self._publishable(records)
        concepts = []
        for it in items:
            props = [{"code": "system_category", "valueString": it["system"]}]
            if it["namaste_code"]:
                props.append({"code": "namaste_code", "valueString": it["namaste_code"]})
            if it["tm2_code"]:
                props.append({"code": "tm2_code", "valueString": it["tm2_code"]})
            concepts.append({"code": it["code"], "display": it["display"], "property": props})
        complete = stats["invalid"] == 0 and stats["ambiguous_rows"] == 0
        note = "" if complete else (
            f" {stats['ambiguous_rows']} concepts ({stats['ambiguous_codes']} shared codes) and {stats['invalid']} "
            "without a usable code are not listed; this CodeSystem is a fragment."
        )
        cs = self._base(
            "CodeSystem", "namaste-ayush", "NAMASTEAYUSHTerminology", "NAMASTE AYUSH Terminology",
            "Traditional-medicine terminology (Ayurveda, Siddha, Unani) from a local copy of the NAMASTE data; "
            "not an official publication of the Ministry of AYUSH." + note,
        )
        cs.update({
            "url": self.config["namaste_system_uri"], "caseSensitive": True,
            "content": "complete" if complete else "fragment", "count": len(concepts),
            "property": [
                {"code": "system_category", "type": "string"},
                {"code": "namaste_code", "type": "string"},
                {"code": "tm2_code", "type": "string"},
            ],
            "concept": concepts,
        })
        return cs

    def generate_icd11_tm2_codesystem(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        items, _ = self._publishable(records)
        codes = sorted({it["tm2_code"] for it in items if it["tm2_code"]})
        cs = self._base(
            "CodeSystem", "icd11-tm2", "ICD11TM2Fragment", "ICD-11 TM2 codes referenced by the NAMASTE mapping",
            "Only the ICD-11 TM2 codes that occur in the NAMASTE data. Not the WHO CodeSystem: no titles.",
        )
        cs.update({
            "url": self.config["icd11_tm2_system_uri"], "copyright": WHO_COPYRIGHT, "caseSensitive": True,
            "content": "fragment", "count": len(codes), "concept": [{"code": c} for c in codes],
        })
        return cs

    def generate_namaste_tm2_conceptmap(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        items, _ = self._publishable(records)
        equivalence = {"exact": "equal", "equivalent": "equivalent", "broader": "wider", "narrower": "narrower",
                       "related": "relatedto"}
        elements = [
            {"code": it["code"], "display": it["display"],
             "target": [{"code": it["tm2_code"], "equivalence": equivalence.get(it["relationship"], "relatedto")}]}
            for it in items if it["tm2_code"]
        ]
        cm = self._base(
            "ConceptMap", "namaste-to-icd11-tm2", "NAMASTEToICD11TM2Map", "NAMASTE to ICD-11 TM2",
            "NAMASTE concepts that carry an ICD-11 TM2 code. Concepts without one are unmapped and not listed.",
        )
        cm.update({
            "url": self.config["conceptmap_uri"], "copyright": WHO_COPYRIGHT,
            "sourceUri": self.config["namaste_system_uri"], "targetUri": self.config["icd11_tm2_system_uri"],
            "group": [{"source": self.config["namaste_system_uri"], "target": self.config["icd11_tm2_system_uri"],
                       "element": elements}] if elements else [],
        })
        return cm

    def export_fhir_resources(self, records: List[Dict[str, Any]], output_dir: str) -> Dict[str, str]:
        os.makedirs(output_dir, exist_ok=True)
        outputs = {
            "codesystem_namaste": self.generate_namaste_codesystem(records),
            "codesystem_icd11_tm2": self.generate_icd11_tm2_codesystem(records),
            "conceptmap_namaste_tm2": self.generate_namaste_tm2_conceptmap(records),
        }
        paths: Dict[str, str] = {}
        for key, resource in outputs.items():
            paths[key] = os.path.join(output_dir, f"{key}.json")
            with open(paths[key], "w", encoding="utf-8") as f:
                json.dump(resource, f, indent=2, ensure_ascii=False)
        logger.info("Generated FHIR resources in %s", output_dir)
        return paths
