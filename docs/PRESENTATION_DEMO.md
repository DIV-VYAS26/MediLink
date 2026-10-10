# MediLink presentation walkthrough

This dataset contains fictional people and invented clinical histories. Every account name includes
`(Demo)`, every history says `Synthetic demo`, and FHIR resources carry a synthetic provenance tag.
Claims and stored-data analytics label the presentation data. No real ABHA numbers, government IDs,
WHO mappings, or verified clinical codes are invented. Symptoms and visits illustrate software behavior only.

## Load the dataset

```bash
docker-compose up -d --build backend
docker-compose exec backend python -m db.presentation_seed
```

The command creates 1 active administrator, 3 approved doctors, 6 patients, 6 care assignments,
6 fictional treatment consents, 18 history entries, 18 conditions, and 18 FHIR bundles. It prints a
random initial password for newly created presentation accounts. Save that password for your demo.
It does not run automatically and refuses production mode. Existing accounts and passwords are preserved;
rerunning only adds missing presentation rows. A conflicting reserved email or account ID stops the seed.

| Role | Name | Email | Assigned patients |
|---|---|---|---|
| Administrator | Presentation Administrator | admin@demo.medilink.example.com | All synthetic records |
| Doctor | Dr. Asha Mehta | asha.doctor@demo.medilink.example.com | Rahul, Meera |
| Doctor | Dr. Sameer Khan | sameer.doctor@demo.medilink.example.com | Arjun, Kavya |
| Doctor | Dr. Priya Raman | priya.doctor@demo.medilink.example.com | Ishan, Nisha |
| Patient | Rahul Shah | rahul.patient@demo.medilink.example.com | Dr. Asha |
| Patient | Meera Joshi | meera.patient@demo.medilink.example.com | Dr. Asha |
| Patient | Arjun Nair | arjun.patient@demo.medilink.example.com | Dr. Sameer |
| Patient | Kavya Rao | kavya.patient@demo.medilink.example.com | Dr. Sameer |
| Patient | Ishan Patel | ishan.patient@demo.medilink.example.com | Dr. Priya |
| Patient | Nisha Das | nisha.patient@demo.medilink.example.com | Dr. Priya |

## Suggested presentation

1. Open http://localhost:3002. Choose Patient and log in as Rahul. Show his three dated history entries,
   assigned doctor and treatment consent. Clinical editing and administrative tools are absent.
2. Sign out. Choose Doctor and log in as Asha. Show the two assigned patients and six history entries.
   Use Terminology and Translate to inspect the existing source dataset. The fictional symptom codes
   are deliberately separate from that official-code lookup flow.
3. Show Claims: stored synthetic bundles are labeled Demo and need review because they do not contain
   verified ICD mappings. This demonstrates validation rather than pretending claims were submitted.
4. Sign out. Choose Administrator and log in with the presentation admin. Show Accounts, assignments,
   all synthetic history and the analytics chart (three symptom groups, six records each).
5. Optionally register a new doctor to demonstrate the pending-approval workflow, then approve it as admin.

Analytics counts records, not unique patients. The seed adds no shared terminology definitions or mappings.
Presentation logins use the same password hashing, sessions and role checks as ordinary database accounts;
there is no shared backend token or authentication bypass.
