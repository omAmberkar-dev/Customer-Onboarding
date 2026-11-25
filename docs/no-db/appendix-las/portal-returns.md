# Planned (not implemented): field-wise return tagging for portal applications

Requested by LASCO-UI-Worker on 2026-11-25. Status: plan only. Open points are listed at the end.
T024 and T025 are unused anywhere in the LAS repo (grep), and T001-T023 are taken (see existing-tables.md).

## ZFS_LAS_WEB_T024: return round (RAP root, entity LasPortalReturn)
| Field | Type | Key | Notes |
|---|---|---|---|
| Mandt | CLNT 3 | K | |
| PortalAppId | NUMC 10 | K | the portal's application id (/api/portal/application?id=) |
| RoundNo | NUMC 3 | K | LAS-computed, 1..n; no number range |
| RequestID | CHAR 10 | | T009 request, blank until one exists (reuse the T009 RequestID data element) |
| ReturnedTo | CHAR 1 | | domain fixed values C customer, M maker |
| ReturnedByRole | CHAR 10 | | maker / checker |
| ReturnedBy | CHAR 12 | | LAS user (SAP stamps CreatedBy with the technical user, so this must be explicit) |
| ReturnedDate / ReturnedTime | DATS / TIMS | | |
| OverallRemark | CHAR 1000 | | CHAR, not STRING, so it can be shown in lists |
| Status | CHAR 2 | | new domain: 01 Pending send, 02 With customer, 03 Resubmitted, 04 Failed, 05 With maker. Not ZDE_LAS_STATUS (its 01-04 mean other things) |
| PortalRoundNo | NUMC 3 | | nullable; the portal's round, filled when the portal confirms (01→02), for reconciliation |
| PortalReply | CHAR 255 | | |
| SentDate / SentTime | DATS / TIMS | | |
| ResubmittedDate / ResubmittedTime | DATS / TIMS | | |
| ItemCount | NUMC 3 | | determination from the items, not client-sent |
| CreatedBy/Date/Time, ChangedBy/Date/Time, LocalLastChangedAt | managed | | as in T017; LocalLastChangedAt is the ETag |

## ZFS_LAS_WEB_T025: flagged field (RAP child, entity LasPortalReturnItem)
| Field | Type | Key | Notes |
|---|---|---|---|
| Mandt, PortalAppId, RoundNo | | K | from parent |
| ItemNo | NUMC 3 | K | LAS-supplied 1..n |
| FieldKey | CHAR 40 | | portal field_key; unique per (PortalAppId, RoundNo): RAP validation + secondary unique index |
| FieldLabel | CHAR 60 | | |
| Section | CHAR 30 | | Contact / Vendor / Address / Bank / Demat |
| ReasonCode | CHAR 40 | | portal reason_code, OTHER, or blank |
| ReasonLabel | CHAR 120 | | |
| Remark | CHAR 255 | | required when ReasonCode is blank or OTHER (validation) |
| ValueShown | CHAR 255 | | stored already masked by LAS (Aadhaar, account number) |
| Fixed | CHAR 1 | | X = changed by customer |
| FixedDate / FixedTime | DATS / TIMS | | |
| audit fields | managed | | |

## Service
- Managed RAP, T024 root with composition to T025. Lock master and total ETag on the root.
- New V4 service: ZFS_R_/ZFS_C_LASPORTALRETURN(TP), ZFS_SD_LASPORTALRETURN, ZAPI_FS_LAS_WEB_T024_O4. Registry key proposal: `lasPortalReturn`.
- Deep create (header + _Items) in one POST. Key is supplied by LAS (early numbering, external).
- PATCH header: Status, PortalReply, Sent*, Resubmitted*. PATCH item: Fixed, Fixed*. Both need If-Match with the root ETag. An item PATCH changes the root ETag, so re-read it before the next PATCH.
- Read: $filter=PortalAppId eq '…'&$orderby=RoundNo&$expand=_Items.
- Follow the T017 behaviour: after a PATCH or DELETE that answers 501, drop the HTTP session (client.mjs does this today).

## Transitions (enforced as RAP validations, not only in LAS)
01→02 (portal confirmed, PortalRoundNo set), 01→04 (portal refused, PortalReply required), 02→03 (customer resubmitted), 05→03 (maker sent it back to the checker). A ReturnedTo M round is created at 05, and a ReturnedTo C round at 01. Everything else is refused.
Only one round per PortalAppId may be open (01, 02 or 05) at a time.
RoundNo = SAP max(RoundNo)+1 per PortalAppId (decided 2026-11-25).
Fixed is set from the portal's per-field `fixed` flag (vendor_rejection_item.fixed_at) at resubmit, never by comparing values. ValueShown is for display only.

## Edge cases LAS must handle
- Idempotent create: if the POST times out, read the round by key before retrying. A 409 on an existing key means "already saved, continue with the portal call".
- Crash between the SAP save and the portal call leaves the round at 01: on the next open, LAS retries the send or marks 04.
- Two reviewers returning at once could compute the same max+1: the second deep create gets a 409, so re-read and retry with the next RoundNo (and the one-open-round rule refuses it anyway).

## Open (from LASCO-UI-Worker, waiting on the user)
- Drafts not saved (assumed).
- Checker→maker returns stored here with ReturnedTo M (assumed).
- Rows kept after approval as history (assumed); no deletion.
