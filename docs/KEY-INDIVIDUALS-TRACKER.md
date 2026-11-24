# Key individuals and document grouping: tracker (portal)

Spec: `Loans-Against-Securities/docs/KEY-INDIVIDUALS-GUIDE.md`. SAP side: `docs/KEY-INDIVIDUALS-SAP.md`. Updated 2026-11-24.
`[x]` built and tested here · `[ ]` not built · `[~]` built, needs a decision or another team first.

Nothing is emitted to LAS yet (LAS cannot accept or store `key_individuals`, `document_groups`, `holder`, `legal_entity_type` until SAP's side is live).

## Open decisions (the human's)
- [x] **Draft storage: B (human, 2026-11-24).** No portal table, column or migration. The people and the legal entity type are kept as `audit_log` rows (latest row wins,
  nothing written when unchanged), the holder in the file's metadata. SAP is the record from Send request (`docs/KEY-INDIVIDUALS-SAP.md`).
- [~] **No Authorised Signatory step exists in this portal's form** (steps: 1 contact/customer/demat, 2 address, 3 bank/documents, 4 review). A3 says the people step
  goes straight before it and A5 copies a person into it. Decide: add a signatory section, or insert the people step before step 3 and leave A5 out.

## Part B: backend
- [x] B1 no portal migration (decision B): the three migration files first written were deleted; the store is `audit_log` (`key_individuals.py`: `load`, `replace`, `save`, `load_entity`, `save_entity`)
- [x] B2 role per entity type, aliases, case-insensitive (`services/key_individuals.py`: `role_of`, `entity_type_of`)
- [x] B3 save validation with the exact messages, whole-list semantics, Aadhaar masked and kept by PAN, mobile normalised
- [x] B3 completion gate sentences, wired into the draft view (`keyIndividualRequirements`) and the submit guard; the exemption is one constant, `EXEMPT_LAS_ARRIVALS` in `services/vendors.py`
- [x] B4 signed attestation (HMAC over check, value, status, time, 24 h), verified only from it or the same PAN already verified; `POST /vendors/verify/pan` with `field_key` returns it and the name / mobile prefill
- [x] B5 checklist as configuration (`services/document_requirements.json`, `services/document_checklist.py`): groups, modes all / anyOf / coverage, counting, `missingSlots`, `typeGroups`
- [x] B6 upload with `holder` (validated against the group and its types, "Invalid document holder", replacement = same type and holder); `GET /vendors/me/documents` carries `holder` and `checklist`
- [ ] B6 submit gate from the checklist (today the old mandatory documents rule stands; the checklist's `submit_missing` is ready to be wired once the human confirms)
- [ ] B6 inbound LAS events resolve the holder (valid kept; `signatory` with no group files as ""; else "" + other + unmapped flag; malformed holder 422)
- [~] B7 API shapes: key individuals in and out on the draft / submit / `GET /vendors/me`; `holder` on documents (done)
- [ ] B8 emit `key_individuals`, `document_groups`, `holder`, `legal_entity_type` (+ document type id) to LAS at Send request: held until LAS says it accepts them
- [ ] B8 inbound `key_individuals` from LAS (verified by position and same PAN, from an authenticated event only)
- [x] B9 tests for the rules above (`tests/test_key_individuals.py`, 50 tests)
- [x] B9 tests for the checklist, the store and the upload holder (`tests/test_document_checklist.py`, `tests/services/test_document_store.py`)
- [ ] B9 tests for the draft / submit routes with people (the routes are written; `vendors.REQUIRE_LEGAL_ENTITY_TYPE` is off until the form asks for the type)

## Part A: frontend
- [ ] A1 legal entity type field for Organizations, the role wording everywhere
- [ ] A2 / A3 the people step (one card per person, Identity with PAN + Verify and Aadhaar beside it, details, the seven-field address, add / remove, "<Role> n")
- [ ] A3 progress and issue indicator, the review card with a masked Aadhaar, the gates on moving on and on submit
- [ ] A4 Verify per person (own field key per row, prefill only empty fields, edit invalidates, saved verified only for the same PAN, attestation sent only for an unchanged PAN)
- [ ] A5 copy into the Authorised Signatory (blocked by the open decision above)
- [ ] A6 wire shape
- [ ] A7 grouped documents list and upload dropdown (`<groupId>|<type>`, fallbacks, "Other Documents", dark-theme select arrow)
- [ ] A8 frontend tests

## Appendix
- [x] Document type ids and the entity / kit / banking / field investigation requirements, as `document_requirements.json` (25 ids; the six existing ids unchanged)

## Part C: rollout
- [x] C1 nothing to migrate in the portal (decision B); SAP's changes are in `docs/KEY-INDIVIDUALS-SAP.md`
- [~] C2 backend (above)
- [ ] C3 cross-portal fields, after LAS accepts them
- [ ] C4 frontend
- [x] C5 existing data keeps working: old documents read as holder "", the feature is off until its table / columns exist
- [ ] C6 backfill decision for customers already onboarded; the exemption lifted in `EXEMPT_LAS_ARRIVALS`
