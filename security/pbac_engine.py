"""
Policy-Based Access Control. Deny by default: an (resource, action) pair that is not listed is
refused for every role.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, Tuple

from security.auth import Principal

_CLINICAL = frozenset({"doctor", "practitioner"})
_ANY = frozenset({"admin", "doctor", "patient", "practitioner", "researcher", "insurance_clerk"})

# (resource, action) -> roles allowed
POLICY: Dict[Tuple[str, str], FrozenSet[str]] = {
    ("Terminology", "read"): _ANY - frozenset({"patient"}),
    ("Condition", "read"): _CLINICAL | frozenset({"patient", "admin"}),
    ("Condition", "write"): _CLINICAL,
    ("Connection", "read"): _CLINICAL | frozenset({"patient", "admin"}),
    ("Connection", "write"): frozenset({"admin"}),
    ("Consent", "read"): _CLINICAL | frozenset({"patient", "admin"}),
    ("Consent", "write"): frozenset({"patient", "admin"}),
    ("Claim", "read"): frozenset({"admin", "insurance_clerk", "doctor", "patient"}),
    ("Claim", "validate"): frozenset({"admin", "insurance_clerk", "doctor"}),
    ("AggregateData", "read"): frozenset({"admin", "researcher"}),
    ("PatientData", "export"): frozenset({"admin"}),
    ("PatientData", "erase"): frozenset({"admin"}),
    ("Audit", "verify"): frozenset({"admin"}),
    ("Account", "manage"): frozenset({"admin"}),
    ("Profile", "read"): _ANY,
    ("Terminology", "reindex"): frozenset({"admin"}),
}


@dataclass
class PBACDecision:
    allowed: bool
    reason: str = ""


class PBACEngine:
    def evaluate(self, role: str, resource: str, action: str) -> PBACDecision:
        roles = POLICY.get((resource, action))
        if roles is None:
            return PBACDecision(False, f"No policy grants '{action}' on '{resource}'.")
        if role in roles:
            return PBACDecision(True, f"Role '{role}' may {action} {resource}.")
        return PBACDecision(False, f"Role '{role}' may not {action} {resource}.")

    def check_permission(self, user: Principal, action: str, resource: str) -> bool:
        return self.evaluate(user.role, resource, action).allowed


_engine = PBACEngine()


def get_pbac_engine() -> PBACEngine:
    return _engine
