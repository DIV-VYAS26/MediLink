"""Explicit local presentation dataset. Never runs automatically or in production.

Run: docker-compose exec backend python -m db.presentation_seed
Existing rows are preserved; reruns only insert missing presentation rows.
"""
import argparse
import datetime as dt
import secrets
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from api.config import get_settings
from db.models import (
    ClinicalCondition, ClinicalHistoryItem, ConsentRecord, DoctorPatientConnection,
    FHIRBundle, UserAccount,
)
from security.accounts import PASSWORDS
from security.audit_logger import AuditEvent, AuditLogger
from security.deps import audit_or_refuse

MARKER = "synthetic-presentation-v1"
TAG_SYSTEM = "urn:medilink:data-provenance"
SYNTHETIC_TAG = {"system": TAG_SYSTEM, "code": MARKER, "display": "Synthetic presentation data"}
ACCOUNTS = [
    ("admin", "Presentation Administrator (Demo)", "admin@demo.medilink.example.com"),
    ("doctor", "Dr. Asha Mehta (Demo)", "asha.doctor@demo.medilink.example.com"),
    ("doctor", "Dr. Sameer Khan (Demo)", "sameer.doctor@demo.medilink.example.com"),
    ("doctor", "Dr. Priya Raman (Demo)", "priya.doctor@demo.medilink.example.com"),
    ("patient", "Rahul Shah (Demo)", "rahul.patient@demo.medilink.example.com"),
    ("patient", "Meera Joshi (Demo)", "meera.patient@demo.medilink.example.com"),
    ("patient", "Arjun Nair (Demo)", "arjun.patient@demo.medilink.example.com"),
    ("patient", "Kavya Rao (Demo)", "kavya.patient@demo.medilink.example.com"),
    ("patient", "Ishan Patel (Demo)", "ishan.patient@demo.medilink.example.com"),
    ("patient", "Nisha Das (Demo)", "nisha.patient@demo.medilink.example.com"),
]
CASES = [
    ("Cough review", "DEMO-COUGH"), ("Digestive discomfort review", "DEMO-DIGESTION"),
    ("Joint discomfort review", "DEMO-JOINT"), ("Cough review", "DEMO-COUGH"),
    ("Digestive discomfort review", "DEMO-DIGESTION"), ("Joint discomfort review", "DEMO-JOINT"),
]
VISITS = [(14, "Initial consultation", "active"), (7, "Follow-up: symptoms improving", "active"),
          (1, "Review: symptoms resolved", "resolved")]


def identifier(key: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"urn:medilink:{MARKER}:{key}"))


def seed_presentation(db: Session, password: str, as_of: dt.date | None = None) -> dict:
    if get_settings().is_production:
        raise ValueError("Presentation seeding is disabled in production.")
    if not 12 <= len(password) <= 128:
        raise ValueError("Use a presentation password of 12–128 characters.")
    as_of = as_of or dt.datetime.now(ZoneInfo("Asia/Kolkata")).date()
    # Validate all reserved identities before inserting anything; never take over a real account.
    for role, name, email in ACCOUNTS:
        row = db.query(UserAccount).filter(UserAccount.email == email).first()
        by_id = db.get(UserAccount, identifier(email))
        if (row and (row.id != identifier(email) or row.role != role or row.name != name)) or (by_id and by_id.email != email):
            raise ValueError(f"Reserved presentation identity conflicts with an existing account: {email}")
    counts = {"accounts": 0, "assignments": 0, "consents": 0, "history": 0, "conditions": 0, "bundles": 0}

    def add(model, key, **values):
        if db.get(model, key) is not None:
            return False
        db.add(model(id=key, **values))
        db.flush()
        return True

    for role, name, email in ACCOUNTS:
        if not db.get(UserAccount, identifier(email)):
            counts["accounts"] += add(UserAccount, identifier(email), name=name, email=email,
                                      role=role, status="active", password_hash=PASSWORDS.hash(password))
    doctors, patients = ACCOUNTS[1:4], ACCOUNTS[4:]
    for index, (_, patient_name, patient_email) in enumerate(patients):
        _, doctor_name, doctor_email = doctors[index // 2]
        pid, did = identifier(patient_email), identifier(doctor_email)
        system = ("Ayurveda", "Unani", "Siddha")[index // 2]
        connection = db.query(DoctorPatientConnection).filter_by(patient_id=pid).first()
        if not connection:
            counts["assignments"] += add(DoctorPatientConnection, identifier(f"assignment:{pid}"),
                patient_id=pid, patient_name=patient_name, doctor_id=did, doctor_name=doctor_name, system=system)
        # Synthetic consent artifacts for fictional people only, never on behalf of real patients.
        counts["consents"] += add(ConsentRecord, identifier(f"consent:{pid}"), patient_id=pid,
            purpose="treatment", recorded_by=pid, notice_version=MARKER,
            granted_at=dt.datetime.combine(as_of - dt.timedelta(days=15), dt.time(9), tzinfo=dt.timezone.utc))
        complaint, code = CASES[index]
        for visit, (days_ago, note, status) in enumerate(VISITS):
            when = dt.datetime.combine(as_of - dt.timedelta(days=days_ago), dt.time(10, index), tzinfo=dt.timezone.utc)
            key = f"visit:{pid}:{visit}"
            cid, bid, eid = identifier(f"condition:{key}"), identifier(f"bundle:{key}"), identifier(f"encounter:{key}")
            label = f"Synthetic demo: {complaint}"
            condition = {
                "resourceType": "Condition", "id": cid, "meta": {"tag": [SYNTHETIC_TAG]},
                "subject": {"reference": f"Patient/{pid}"}, "encounter": {"reference": f"Encounter/{eid}"},
                "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": status}]},
                "verificationStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-ver-status", "code": "unconfirmed"}]},
                "code": {"coding": [{"system": "urn:medilink:presentation", "code": code, "display": label}], "text": label},
                "onsetDateTime": when.isoformat(), "note": [{"text": f"SYNTHETIC PRESENTATION ONLY. {note}. No real patient or clinical coding."}],
            }
            bundle = {"resourceType": "Bundle", "id": bid, "type": "collection", "timestamp": when.isoformat(),
                "meta": {"tag": [SYNTHETIC_TAG]}, "entry": [
                    {"fullUrl": f"Patient/{pid}", "resource": {"resourceType": "Patient", "id": pid,
                      "meta": {"tag": [SYNTHETIC_TAG]}, "name": [{"text": patient_name}]}},
                    {"fullUrl": f"Encounter/{eid}", "resource": {"resourceType": "Encounter", "id": eid,
                      "status": "finished", "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB"},
                      "subject": {"reference": f"Patient/{pid}"}}},
                    {"fullUrl": f"Condition/{cid}", "resource": condition},
                ]}
            counts["history"] += add(ClinicalHistoryItem, identifier(f"history:{key}"), patient_id=pid,
                patient_name=patient_name, submitted_by=doctor_name, term=f"{label} — {note}", system=system,
                added_date=when.date().isoformat(), recorded_by=did, created_at=when, updated_at=when)
            counts["conditions"] += add(ClinicalCondition, cid, condition_id=cid, patient_id=pid,
                encounter_id=eid, bundle_id=bid, source_term=label, display=label,
                namaste_system="urn:medilink:presentation", mapping_source=MARKER, mapping_relationship="not-mapped",
                clinical_status=status, verification_status="unconfirmed", onset_datetime=when.isoformat(),
                fhir_payload=condition, recorded_by=did, created_at=when, updated_at=when)
            counts["bundles"] += add(FHIRBundle, bid, bundle_id=bid, patient_id=pid, encounter_id=eid,
                raw_payload=bundle, status="processed", created_at=when, updated_at=when)
    if any(counts.values()):
        audit_or_refuse(AuditLogger(), db, AuditEvent(event_type="PRESENTATION_DATA_SEEDED",
            actor_id=identifier(ACCOUNTS[0][2]), action="write", details={"dataset": MARKER, "added": counts}))
    db.commit()
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--password-env", help="Read the initial password from this environment variable, otherwise generate it.")
    args = parser.parse_args()
    import os
    from db.session import SessionLocal
    password = os.environ.get(args.password_env, "") if args.password_env else secrets.token_urlsafe(15)
    with SessionLocal() as db:
        counts = seed_presentation(db, password)
    print(f"Synthetic presentation dataset added: {counts}")
    if counts["accounts"]:
        print(f"Initial password for newly created presentation accounts: {password}")
    else:
        print("Existing passwords, approvals, assignments and records were preserved.")
    for role, name, email in ACCOUNTS:
        print(f"{role:7} {email:42} {name}")


if __name__ == "__main__":
    main()
