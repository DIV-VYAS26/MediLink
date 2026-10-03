# Data Protection Impact Assessment: DRAFT

> **Status: engineering draft for the Data Protection Officer / legal counsel to complete and approve. It is not legal advice and has not been reviewed by anyone qualified to give it.** Items marked **[DPO]** need a decision from the data fiduciary.

## 1. Processing described
| Item | Description (from the code as of 2026-10-03) |
|---|---|
| Purpose | Map traditional-medicine diagnoses to ICD-11 TM2 / biomedical codes; record double-coded diagnoses; check claim readiness; produce de-identified morbidity statistics |
| Data subjects | Patients (identified by a patient id; optionally name and ABHA number in history/connection records), practitioners (practitioner id, key name) |
| Personal data stored | Patient id; patient name and ABHA number (history items, connections); diagnoses (health data); FHIR Bundles/Conditions; consent records; API-key names; client IPs in audit entries |
| Sensitive | Health data (diagnoses) |
| Recipients | Authorised API clients by role; insurers via claims workflow; researchers receive aggregates only |
| Hosting / transfers | **[DPO]** not yet chosen (D4); health data should remain in India |

## 2. Necessity and proportionality
- Data minimisation: audit log stores ids and counts only; correction free text is stored as digest only; analytics suppress groups under `MIN_CELL_SIZE`.
- **[DPO]** Do patient name and ABHA number need to be stored at all? If not, remove them from history/connection records.
- **[DPO]** Lawful basis per purpose (consent vs. medical emergency / health services exemptions).
- Retention: **[DPO]** no periods are defined; nothing is auto-deleted. Medical-record retention rules may override erasure requests.

## 3. Rights support (implemented)
| Right | Mechanism |
|---|---|
| Consent, specific and revocable | `POST /api/consents`, `.../revoke`; optional enforcement via `REQUIRE_CONSENT_FOR_WRITES` |
| Access / portability | `GET /api/admin/patients/{id}/export` (admin) |
| Erasure | `DELETE /api/admin/patients/{id}?confirm=true&reason=...` (admin, audited, irreversible; bundles shared with other patients are kept) |
| Grievance contact, notice text | **[DPO]** notice content, contact details and the process are not written yet |
| Requests from patients themselves | Not implemented: patients have no login; requests go through an administrator **[DPO]** |

## 4. Risks and mitigations
| Risk | Likelihood / impact | Mitigation in place | Residual / action |
|---|---|---|---|
| Unauthorised access to records | impact high | API keys, roles, per-patient access, audit of reads, rate limits | independent security review pending; self-asserted connections |
| Insider misuse | high | read/write audit with hash chain | DB-level REVOKE on audit table to be applied at deployment |
| Re-identification from analytics | medium | small-cell suppression | no formal anonymisation test **[DPO]** |
| Data loss | high | backup scripts written | not rehearsed; RPO/RTO undecided |
| Breach not detected / reported in time | high | audit chain verification, error logging | monitoring and alerting not yet built (Phase 9); see breach plan draft |
| Over-retention | medium | none | retention schedule **[DPO]** |
| Demo data mistaken for real | medium | demo data labelled and disabled in production | none |

## 5. Significant Data Fiduciary obligations
Health-data processors are likely to be designated Significant Data Fiduciaries, which brings a DPO in India, independent audit and periodic DPIAs. **[DPO]** Confirm designation status and appoint accordingly.

## 6. Sign-off
Prepared by: engineering draft. Reviewed by: _pending_. Approved by: _pending_. Date: _pending_.
