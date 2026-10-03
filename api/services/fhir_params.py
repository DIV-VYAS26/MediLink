"""Helpers for FHIR ``Parameters`` resources (operation inputs and outputs)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

_VALUE_KEYS = (
    "valueString", "valueCode", "valueUri", "valueUrl", "valueCanonical", "valueBoolean", "valueInteger",
    "valueCoding", "valueCodeableConcept", "valueDecimal",
)


def params_to_dict(resource: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten the top-level parameters of a Parameters resource into {name: value}."""
    result: Dict[str, Any] = {}
    for p in (resource or {}).get("parameter", []) or []:
        name = p.get("name")
        if not name:
            continue
        for key in _VALUE_KEYS:
            if key in p:
                result[name] = p[key]
                break
        else:
            if "part" in p:
                result[name] = p["part"]
    return result


def first_coding(value: Any) -> Optional[Dict[str, Any]]:
    """A Coding from either valueCoding or valueCodeableConcept."""
    if isinstance(value, dict):
        if "coding" in value:
            codings = value.get("coding") or []
            return codings[0] if codings else None
        return value
    return None


def parameters(parts: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"resourceType": "Parameters", "parameter": parts}


def present(**named: Any) -> List[Dict[str, Any]]:
    """[{"name": k, "<valueX>": v}] for each non-None value, choosing the value[x] by Python type."""
    out: List[Dict[str, Any]] = []
    for name, value in named.items():
        if value is None:
            continue
        if isinstance(value, bool):
            out.append({"name": name, "valueBoolean": value})
        elif isinstance(value, int):
            out.append({"name": name, "valueInteger": value})
        else:
            out.append({"name": name, "valueString": str(value)})
    return out
