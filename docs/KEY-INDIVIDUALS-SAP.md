# Key individuals and document grouping: SAP as the only store

Written 2026-11-24 from the SAP findings in the LAS repo (`Loans-Against-Securities/docs/SAP-INTEGRATION.md`,
`SAP-PERSISTENCE-REQUIREMENTS.md`, `abap/ZFS_SD_LASWEB-demat-fields.md`; Claude has no live SAP access, so the `$metadata`
facts below are the ones those documents record, last read 2026-10-19 and 2026-10-28). Direction (human, 2026-11-24): SAP is the
database, no other store. This lists where the changes go and what they are; nothing here is built in SAP.

## Where the data lives today, and what changes

| Data | Lives in SAP today | What is missing in SAP |
|---|---|---|
| The customer request (the Organization's details) | `ZFS_LAS_WEB_T009`, service `ZFS_SD_LASWEB` (OData V4), entity set `LasWebTP`, key `RequestID` | the legal entity type |
| The customer's documents | SAP DMS (category `C67`) + link table `ZFS_LAS_WEB_T017`, service `ZAPI_FS_LAS_WEB_T017_O4`, entity set `LasCustomerDocument`, key `RequestID` + `DocNumber` | who the document is about (the holder); document types beyond D01-D06 |
| The key individuals (partners, directors, co-parceners, trustees) | nowhere | a table, its service and entity set |

The portal and LAS never talk to SAP tables directly: the portal sends to LAS, LAS reads and writes SAP's OData services.

## SAP changes (for the ABAP team)

### 1. `LasWebTP` (T009): the legal entity type
One column, `NOT NULL` with an initial value like the rest, added to the table, the interface view, the projection view `ZFS_C_LASWEBTP`,
the service `ZFS_SD_LASWEB` and the behavior definition's `mapping for` (not `readonly`). Same shape as the demat fields change.

| Property | Column | Type | Length | Values LAS sends |
|---|---|---|---|---|
| `legal_entity_type` | `LEGAL_ENTITY_TYPE` | CHAR | 24 | `Sole proprietorship`, `Partnership`, `LLP`, `Private limited company`, `Public limited company`, `HUF`, `Trust`, `Other`; blank for an Individual |

(Follow the lower-case column spelling `$metadata` uses for `demat_id`, `dp_id`.) The longest value is 23 characters.

### 2. A new table for the key individuals
A new table, next free number after the ones in use (T001-T022 are named in the LAS docs; confirm with the SAP team, for example
`ZFS_LAS_WEB_T023`), exposed like T017: a RAP service (for example `ZAPI_FS_LAS_WEB_T023_O4`), entity set `LasKeyIndividual`.

Key: `RequestID` (CHAR 10, the T009 request) + `RowNo` (INT or NUMC 2, from 1, the order entered). Every field `NOT NULL` with an initial
value, so a half-filled draft row saves.

| Property | Type | Length | Notes |
|---|---|---|---|
| `Pan` | CHAR | 10 | upper case |
| `PersonName` | CHAR | 100 | |
| `Aadhaar` | CHAR | 20 | the **masked form only** (`XXXX XXXX 1234`); the full number is never sent to SAP |
| `Mobile` | CHAR | 16 | `+91` plus ten digits |
| `AddressLine1`, `AddressLine2`, `AddressLine3` | CHAR | 100 each | |
| `District`, `City`, `StateName` | CHAR | 60 each | |
| `PinCode` | CHAR | 10 | |
| `PanVerified` | CHAR | 1 | `X` or blank; written by LAS only, never from a browser |
| `PanVerifiedDate`, `PanVerifiedTime` | DATS, TIMS | | set by LAS from its signed proof (SAP's own `CreatedBy/Date/Time`, `ChangedBy/Date/Time` as on T017) |

Behavior: create, update (`If-Match` ETag) and delete, as T017. Deleting a request must remove its rows: make the rows a composition
child of `LasWebTP`, or LAS deletes them itself before it deletes a request. Replacing the list is "delete the rows, then create the new
ones" (the guide's whole-list save), so deletes by key must be allowed. A read must support `$filter=RequestID eq '...'`. The role label
(Partner, Director, Co-Parcener, Trustee) is worked out from the legal entity type and is not stored.

### 3. `ZFS_LAS_WEB_T017` (the document link): the holder
One column on the link table, the interface and projection views and the service `ZAPI_FS_LAS_WEB_T017_O4`:

| Property | Column | Type | Length | Values |
|---|---|---|---|---|
| `Holder` | `HOLDER` | CHAR | 20 | blank (the customer itself, banking and tax, and every row that exists today), `signatory`, or `ki:<PAN>` (pattern `^(signatory\|ki:[A-Z]{5}[0-9]{4}[A-Z])?$`) |

`NOT NULL` with an initial value, so every existing row reads as blank and nothing needs a backfill. The key stays `RequestID` + `DocNumber`;
"the same type and the same holder" is LAS's rule (blank and `signatory` are one slot). Writable on POST and PATCH.

### 4. DMS category C67 (`ZFS_SD_DMSCATEGORY`): more document types (optional)
SAP has D01 PAN card, D02 Aadhaar card, D03 GST registration certificate, D04 Bank account proof, D05 CIN / certificate of incorporation,
D06 Other supporting documents. LAS has decided to file every id it has no type for under D06 with the type's name, so **nothing is
required here**. If SAP should tell them apart, add one type per id (D07 onward) and LAS maps them in its table. The ids, shared with LAS
exactly (`pan`, `aadhaar`, `gstin`, `bank`, `cin`, `other` are D01-D06 today):

`passport`, `driving_licence`, `voter_id`, `signature_verification`, `udyam_certificate`, `shop_establishment_licence`, `partnership_deed`,
`registration_certificate`, `authority_letter`, `llp_resolution`, `memorandum_articles`, `board_resolution`, `huf_declaration`,
`huf_ca_letter`, `huf_authorisation_letter`, `huf_bank_statement`, `trust_deed`, `trust_resolution`, `field_investigation_report`
(labels and the groups that use each are in `backend/portal/services/document_requirements.json`). The field investigation report is the
bank's own, produced by the site visit.

### 5. Not needed
The business partner (`API_BUSINESS_PARTNER`) has no node for these people and none is asked for. Recording the directors as BP relationships
is a separate decision.

## LAS changes (the LAS repo, another session)
1. `customer-requests.mjs`: write and read `legal_entity_type` (`toRow`, `rowToRequest`), with the length check by name as for the demat fields.
2. A new client for the key individuals table (like `customer-documents.mjs`): list by request, replace the whole list, delete with the request;
   the masked Aadhaar only; `PanVerified` set from LAS's own signed proof, and from the portal only on its authenticated event, by row position and
   the same PAN.
3. `customer-documents.mjs`: write and read `Holder`; "the same type and the same holder" decides a replacement; the checklist groups; "Invalid
   document holder" (400) and the inbound holder resolution (the guide's B6).
4. Accept `key_individuals`, `document_groups`, `holder`, `legal_entity_type` from the portal before the portal sends them (additive, optional).

## What this means for the portal (this repo)
A customer's request is not in SAP until it is sent, so what a customer has typed but not sent has to be held somewhere until Send request.
Today that is the portal's own database (the `vendor` row and `onboarding_document`), which is how every field and file is held before
submit. Options for the people and the holder:

* **A. Hold the draft in the portal, SAP is the record from submit.** What is built: `key_individual` (key_individual.sql), `onboarding_document.holder`
  and `vendor.legal_entity_type`. At submit they go to LAS, and LAS writes them to SAP; after the approval the portal keeps nothing.
* **B. No new tables or columns in the portal.** Keep the draft in `audit_log` rows, as the demat fields already are while their columns are missing
  (`demat_fallback`), and the holder in the file's metadata (already done: it is read from the column, else the metadata). Nothing to migrate in the
  portal; the draft is read back from the latest row.
* **C. Create the SAP request when the customer first saves**, so the rows go straight to SAP. Not possible today: LAS sends the request to SAP at
  Send request, and a half-filled one has no PAN yet.

Decided 2026-11-24: **B**. The portal has no migration; the draft is `audit_log` rows and the holder is in the file's metadata. SAP changes 1-3 above (and the LAS `DocTypeId` addition in LAS's own spec) are the record.
