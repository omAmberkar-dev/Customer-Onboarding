# Existing SAP tables, services and numbering (scope: existing-tables)

Paths are relative to `C:/Users/FSL153 Rakshit/Projects/Loans-Against-Securities/` unless absolute. Table names are the SAP-side names. Where a field name is not verified it is marked "unverified".

## 1. Inventory: LAS tables and their OData services

| Table | Service (config key, `config/sap-services.json`) | Entity set | Status |
|---|---|---|---|
| ZFS_LAS_WEB_T001 | `lasSanction` (l.42-55), ZFS_SD_LASSANCTION OData V4 | LasSanction | In use. Key CompanyCode + SrNo. Full field list in ABAP doc |
| ZFS_LAS_WEB_T002 | `trmSecClass` (l.96-105), ZFS_SD_TRMSECCLASS | Stock / InvestmentCertificate / Bond | In use. Keyed by class id (SecurityClass). ABAP not in repo |
| ZFS_LAS_WEB_T003 | `lasSanction` (CollateralLines) | LasSanctionCollateral | In use. Key conflicts (see section 3) |
| ZFS_LAS_WEB_T004 | `lasDrawdown` (l.106-120), ZFS_SD_LASDRAWDOWN | LasDrawdown | In use |
| ZFS_LAS_WEB_T005 | `lasFee` (l.189-198), ZAPI_FS_LAS_WEB_T005_O4 | ZC_FS_LAS_WEB_T005 | In use. Key SrNo. ABAP not in repo |
| ZFS_LAS_WEB_T007 | `lasReceipt` (l.199-210), ZAPI_FS_LAS_WEB_T007_O4 | LasWebReceipt | In use. Key CompanyCode + SrNo. ABAP not in repo |
| ZFS_LAS_WEB_T008 | `lasAllocation` (l.244-257), ZAPI_FS_LAS_WEB_T008_O4 | AllocationItem | In use (read; SAP action `allocate` writes it). ABAP only partly in repo |
| ZFS_LAS_WEB_T009 | `lasWeb` (l.323-331), ZFS_SD_LASWEB | LasWebTP | In use. Key RequestID |
| ZFS_LAS_WEB_T010 | `lasInvoice` (l.121-129), ZFS_SD_LASINVOICE | LasInvoice | In use (published 2026-11-09). ABAP in repo |
| ZFS_LAS_WEB_T012 | none | none | Read by SAP only (flow-type priority). LAS has no service for it |
| ZFS_LAS_WEB_T013 | `lasAllocationHistory` (l.258-266), ZAPI_FS_LAS_WEB_T013_O4 | LasAllocationHistory | In use, read only. No ABAP doc |
| ZFS_LAS_WEB_T014 | `lasPrepay` (l.267-275), ZFS_SD_LASPREPAY | LasPrePayTP | In use. No ABAP doc |
| ZFS_LAS_WEB_T015 | `lasSanctionDoc` (l.56-69), ZAPI_FS_LAS_WEB_T015_O4 | LasSanctionDocument | In use. No table change; see ABAP doc |
| ZFS_LAS_WEB_T017 | `lasCustomerDoc` (l.332-340), ZAPI_FS_LAS_WEB_T017_O4 | LasCustomerDocument | In use |
| ZFS_LAS_WEB_T018 | `lasRepaySch` (l.130-138), ZFS_SD_LASREPAYSCH | LasRepaySchedule | In use (published 2026-11-09) |
| ZFS_LAS_WEB_T019 | `lasSale` (l.211-219), ZAPI_FS_LAS_WEB_T019_O4 / ZFS_SD_LASSALE | LasSale | In use (published 2026-11-16) |
| ZFS_LAS_WEB_T020 | `lasSale` (_Lines) | LasSaleLine | In use (sale lines) |
| ZFS_LAS_WEB_T021 | `lasClosure` (l.276-284), ZFS_SD_LASCLOSURE | LasClosure | In use. No ABAP doc in repo |
| ZFS_LAS_WEB_T022 | `lasClosure` (_Lines) | LasClosureLine | In use. No ABAP doc in repo |
| ZFS_LAS_WEB_T023 | `lasKeyInd` (l.341-349), ZFS_SD_LASKEYIND | LasKeyIndividual | In use (tested 2026-11-24). ABAP in repo |
| ZFS_T_017 / ZFS_T_018 | `lasDocTypes` (l.360-372) | DmsDocType (read only) | Shared LMS customising, not LAS-owned |
| SAP DMS (type TRM / DRAW) | `lasDms` (l.350-359), ZFS_SB_ALMDMSDOC_O4_API | Document | Files, 5 MB limit per file |
| ZFS_LAS_WEB_T006, T011, T016 | none | none | No references anywhere. Unknown |

Other standard or custom services LAS uses (not LAS tables): `bp`, `lasSanc` (ZFS_LAS_SANC_2026_SRV, read), `trmFac`, `trmSecDeal`, `trmIrate`, `trmPosVal`, `trmDealItem`, `trmFlowPost`, `fiAccDoc`, `paymentMonitor`, `f110Payment`, `trmMaster`, `bankMaster`, `bpSiAuth`. The `paymentMonitor` service is no longer read (config l.293).

Number ranges used (from code and docs): ZFS_LAS01 (sanction SrNo), ZFS_LAS02 (allocation no.), ZFS_LAS03 (receipt SrNo, NUMC 8, 10000000 to 99999999), ZFS_LAS05 (invoice numbers, R019 format), ZFS_LAS12 (T003 line_no), ZFS_LAS13 (sale request no., NUMC 8). The closure number range is not named in the repo (`ZclosureNo` is SAP-numbered). The prepayment SNRO (`ZprepaySnro`) is not named in the repo.

## 2. Per-table detail

### ZFS_LAS_WEB_T001 (LasSanction)
- Key: MANDT, company_code (BUKRS), sr_no NUMC 8. Source: `docs/abap/ZFS_LAS_WEB_T001-T015-sanction-agreement.md` section 3.
- Fields (ABAP): status ZDE_LAS_STATUS; proposal_date DATS; customer_code TB_KUNNR_NEW; customer_name CHAR 255; customer_type CHAR 20; penal_interest PKOND; loan_type GSART; requested_amount TPM_AMOUNT; start_date, end_date DATS; collateral_type VVSART; security RANL; quantity TPM_AMOUNT; currency WAERS; collateral_value TPM_AMOUNT; ltv_pct PKOND; max_loan_amount TPM_AMOUNT; sanction_no TB_RFHA (13); remark ZDE_LAS_REMARK; tpi_status ZDE_LAS_TPI_ST; sanc_stage ZDE_LAS_SANC_STAGE; checker_appr_by XUBNAME; checker_appr_on, agreement_signed_on, pledged_on DATS. Plus log stamps (ZFS_LAS_LOG_STRUC) and local_* / last_changed_at.
- OData properties in use (`server/integrations/sap/loan-sanction.mjs` ~l.546-600): CompanyCode, SrNo, SanctionNo, CustomerCode, CustomerName, CustomerType, ProposalDate, StartDate, EndDate, RequestedAmount, Currency, PenalInterest, LoanType, CollateralType, Security, Quantity, CollateralValue, LtvPct, MaxLoanAmount, Status, CreatedBy/Date/Time, ChangedBy/Date/Time. Remarks via `defaults.RemarksProperty` = "Remark" (config l.51). Stage via `defaults.StageProperty` = "SancStage" (l.53). Unverified whether SAP has these fields active (sanction-agreement ABAP doc is marked NEW 18-11-2026).
- Status (`src/utils/lasStatus.js:7`, LAS_STATUS): 01 pending, 02 approved, 03 rejected, 04 reversed. Stage 99 is rejection (`loan-sanction.mjs:92`). Other SancStage codes are in the ABAP doc (not verified here).
- Lifecycle: created at maker save (live mode), updated at each stage change, deleted with the application (config l.49). Checker Reject sets 03, Return sets 04.
- Missing: remarks have no field until `Remark` is confirmed. Stage and agreement dates are proposed.

### ZFS_LAS_WEB_T002 (collateral master, ISIN and LTV per class)
- Key: class id (SecurityClass, 13 chars, SAP-numbered). Source: `server/integrations/sap/security-class.mjs` l.11-26, l.180-222.
- Fields: Isin (CHAR 12 expected, unverified), Ltv (number, unverified length). Joined in on read by SAP.
- Status: "01" active (`ACTIVE_STATUS`, l.175), "2" deleted logical (`DELETED_STATUS`, l.208). Status is Edm.String(2).
- Filter: `Status ne '2' and (Isin ne '' or Ltv gt 0)` (l.222). Ltv cannot be filtered in SAP, so LAS filters in code.
- Missing: the T002 ABAP definition is not in the repo. Length and type of Isin and Ltv are unverified.

### ZFS_LAS_WEB_T003 (sanction collateral lines)
- Key: conflicting (section 3). Code uses `LineNum` (NUMC 8, from ZFS_LAS12) with a Security fallback (`loan-sanction.mjs:110`, `lineKey`).
- Fields (OData): CompanyCode, SrNo, LineNum, Security, Quantity, CollateralValue, LtvPct, MaxLoanAmount, Currency (always INR, `COLLATERAL_CURRENCY` l.167), ProductType, PurCoCode, PurPrdType, PurTransaction, Status, SanctionNo, SaleCoCode, SaleTransaction, LineNum, CreatedBy/Date/Time, ChangedBy/Date/Time.
- Status: as the parent sanction (not separate).
- Source: `docs/abap/ZFS_LAS_WEB_T003-repledge-line-item.md` section status, and `docs/SAP-INTEGRATION.md` ~l.144.
- Missing: the ABAP field list for T003 is not in the repo. Quantity and value types are unverified.

### ZFS_LAS_WEB_T004 (LasDrawdown)
- Key: CompanyCode (CHAR 4), SrNo (CHAR 8, SAP-computed). Source: `server/integrations/sap/drawdown.mjs` l.2-30.
- Fields: TransactionNo (13), ProductType (3), BusinessPartner (10), StartDate, EndDate (Date), DrawdownAmount (Decimal), Currency (3), InterestCategory (1: 1 Fixed, 2 Variable), InterestRate (Decimal 10,7), InterestCalculationMethod (1: 3 ACT/365, 4 ACT/366, 6 ACT/ACTY), InterestFrequency (10: 01 Monthly, 02 Quarterly, 03 Semi-Annually, 04 Annually, 05 End of Term), SanctionNo (13), MonthEnd (2: 01 yes, 02 no), PrincipleRepaymentType (2: 01 Installment, 02 Bullet, 03 EMI, 04 User Defined), PrincipleRepaymentFreq (2: 01-04; blank for Bullet and User Defined), Remark, Status (see below), CreatedBy/Date/Time, ChangedBy/Date/Time, LocalLastChangedAt.
- Status: `defaults.StatusProperty` = "Status" (config l.115), but the sap-services description says the field was removed 2026-10-08 and config should be empty until it returns. Status codes: 01 pending, 02 approved, 03 rejected (04 never set). Conflict, see section 3.
- Source: `docs/abap/ZFS_SD_LASDRAWDOWN-repayment-schedule.md` section 1 (T004 PrincipleRepaymentFreq, mapping line required).
- Lifecycle: POST when the maker raises a request (live mode), PATCH TransactionNo on checker Approve, Remark on Reject.

### ZFS_LAS_WEB_T005 (fee and charges register)
- Key: SrNo (the request number; `ZC_FS_LAS_WEB_T005`, `fee-register.mjs` l.33, l.37).
- Fields: SrNo, SanctionNo (13), TransactionNo (13), FlowType (text), Amount (Number), FeesDate (Date), Direction (fixed "-", `fee-register.mjs` l.58), Currency, BelongsTo (SANCTION / DRAWDOWN, l.34), Remark, CreatedBy/Date/Time, ChangedBy/Date/Time (l.52-64, l.121, l.155).
- Lifecycle: saved with the sanction or drawdown. SanctionNo and TransactionNo written when the checker's Approve posts it.
- Missing: ABAP definition not in repo. Amount precision and FlowType length unverified.

### ZFS_LAS_WEB_T007 (receipts)
- Key: CompanyCode + SrNo (`receipt.mjs` l.72 `receiptKeyOf`, l.83 `receiptPath`). SrNo from ZFS_LAS03.
- Fields (create, `receipt.mjs` l.112-127): CompanyCode, CustomerNo, ProductType, SanctionNo, CollateralID (blank), DisbursementNo, ZrecDate, SrNo, UtrType, UtrNo (22 chars, `services/receipts.mjs` l.64), Zpurpose, Amount (Decimal, precision 21, `services/receipts.mjs` l.64-65), Currency, Zstatus, CreatedBy/Date/Time. Update (l.304-308): Zstatus, Remark (`slice` to a max length, l.305), ChangedBy/Date/Time. Allocation fields (ZbAmt, ZrecNo, ZallNo, ZwriteOff) written by SAP action `allocate`.
- Status (`services/receipts.mjs` l.61, RECEIPT_STATUS): SAP codes 01 pending (CREATE_STATUS), 02 approved, 03 rejected, 04 returned (shown as Reversed). "Allocated" is LAS-derived, not a SAP code.
- Limits: 50 receipts per submission (`services/receipts.mjs` l.63, a LAS bound, not SAP).
- Lifecycle: POST per receipt, PATCH on checker decision, DELETE allowed (cited in ABAP docs). SAP never holds an approved receipt past allocation (`receipt.mjs` l.278 comment).
- Missing: ABAP not in repo. Remark length unverified (LAS slices it, value is not shown).

### ZFS_LAS_WEB_T008 (dues and allocation, AllocationItem)
- Key (11 fields, `allocation.mjs` l.49-61, `flowKeyOf`): Zbukrs, Zcustomer, Zranl, ZdisburseRfha, ZpayDate, Zsno, ZcDate, ZcTime, ZtransFlow, Zflow, ZsanctionNo (added to key 2026-10-14; blank on older rows, `docs/SAP-INTEGRATION.md` ~l.326).
- Fields: Zamt (scheduled), ZaAmt (allocated so far), ZbAmt (signed since 2026-11-03: ZaAmt − Zamt, `docs/abap/ZBP_FS_LAS_WEB_T007-signed-balance.md`), Zcurr, ZaFull (Boolean), ZallNo, ZrecNo, ZrecDate, ZallocDate, Zpriority (CHAR, from T012), Zcustomer, ZdueDate, ZpayDate.
- Status: none on the row. ZaFull is the "full" marker. Flow category 10 is paid out (not a due).
- Lifecycle: SAP writes flows when a TRM deal is made. SAP's `allocate` action writes ZaAmt, ZbAmt, ZaFull and the receipt link. LAS only reads.
- Missing: ABAP for the ZFS_LAS_WEB_T008 table is not in repo. ZprepaySnro and allocation numbering: `ZFS_LAS02`.

### ZFS_LAS_WEB_T009 (LasWebTP, customer requests)
- Key: RequestID (String 10). Created by LAS (`customer-requests.mjs` l.146 `newRequestId` = "CR" + 8 hex = 10 chars).
- Fields and max lengths (code, `customer-requests.mjs` l.43-49, LIMITS): RequestID 10, BusinessPartner 10, Gstin 20, Pan 10, Aadhar 12, CustomerType 2 (01 Individual, 02 Organization; `config/sap-customer-fields.json` l.39-42), YearEst 4, MsmeStatus 3 (01 Registered, 02 Not registered, 03 Not applicable; config l.43-47), UdyamRegNo 20, Rm 10, ClientName 200, ClientAddress 200, Country 3, PostalCode 10, StateName 20, City 40, CompRegno 21, MobileNo 30, Email 241, AcNo 20, AcName 200, BankName 20, Branch 20, Ifsc 20, Currency 3, CreatedBy 12, ChangedBy 12, demat_id 16, dp_id 8, bo_id 16, depository 4, status 2, LegalEntityType 30. Plus CreatedTime/Date, ChangedTime/Date, LocalLastChangedAt.
- Status (config l.32-38, confirmed true): 01 Pending, 02 Approved, 03 Rejected, 04 Reversed. Returned and Resubmit are not supported (`docs/SAP-INTEGRATION.md` ~l.95).
- Identification types in config (`identificationTypes`, l.8-13) are all blank (unconfirmed).
- Lifecycle: POST on Send request; PATCH with ETag on Approve (BusinessPartner, status 02), Reject (03), Reverse (04). Email uniqueness check via `Email eq '<lowercase>'` (`docs/SAP-INTEGRATION.md`).
- Missing: no remarks column, no history, no return or resubmit state. Demat values are not checked against SAP's DMS.

### ZFS_LAS_WEB_T010 (invoice register, LasInvoice)
- Key (ABAP, `docs/abap/ZFS_LAS_WEB_T010-invoice-register.md` l.45-100): MANDT, zbukrs (BUKRS), gsart (VVSART), zsanc_no (TB_RFHA), zdisb_no (TB_RFHA), zdue_date (DATS), zflow (ZDE_LAS_FLOW). OData keys: CompanyCode, ProductType, SanctionNo, DisbursementNo, DueDate, FlowType (matches).
- Fields: zbustransid (TPM_BUSTRANSID; left the key), zflow_desc, zupdate_type, zcustomer (KUNNR), zinv_amt (TPM_AMOUNT), currency, zinvoice_no (ZDT_LAS_INVOICENO), zdoc_no (BELNR), zinv_date, zint_calc_method (ZFS_LAS_ICM), zint_rate (ZFS_LAS_IRATE), zgjahr, zpost_status (ZDE_LAS_STATUS), zcalc_from/to, zgroup_tag (CHAR 20), zbase_amt, zno_of_days (ATAGE), remark, zbase_days, status.
- Status: zpost_status ZDO_LAS_STATUS: 01 Pending (before post), 02 posted (domain text says Approved). `status` not used yet.
- Lifecycle: POST before TBB1 with PostStatus 01 (SAP returns InvoiceNo in FY:yy-yy/n, same number for a same-customer same-month dues row). PATCH to 02 after posting.
- Missing: InvoiceNo length (ZDT_LAS_INVOICENO) unverified.

### ZFS_LAS_WEB_T012 (flow-type priority)
- No LAS service. Read by SAP only. Used for allocation priority (`server/services/allocation-queue.mjs` l.7; `docs/testing/LAS-E2E-TEST-SUITE.md` l.27, l.69). Structure unknown to LAS. Pre-check PRE-08 is open.

### ZFS_LAS_WEB_T013 (allocation history)
- Key (from `allocation.mjs` l.40 comment, $metadata read 2026-10-15): Zbukrs, Gsart, ZsancNo, ZdisbNo, ZpayDate, Zflow, ZbustransID, ReceiptID, ZallcNo (exact key set unverified).
- Fields: ZaAmt (Decimal, what this receipt paid this due), Currency, ZdocNo, ZallcDate, CreatedBy/Date/Time.
- Lifecycle: written by SAP action `allocate` only. LAS reads it.
- Missing: ABAP not in repo.

### ZFS_LAS_WEB_T014 (prepayment requests, LasPrePayTP)
- Key (`prepayment.mjs` l.177-184, `prepayKeyOf`): Zbukrs, Zcustomer, ZdisburseRfha, ZprepayType, ZrecDate, ZeffDate, ZprepaySnro (SAP-numbered).
- Fields (create, l.395-416): Zbukrs, Zcustomer, ZdisburseRfha, ZprepayType, ZrecDate, ZeffDate, ZprepaySnro, ZprepayMethod, ZnewEndate, ZexcessAmt, ZallocAmt, ZprepayAmt, ZtotalPrepayAmt, ZprepayCharges, ZgstApplied, Zcurrency ("INR"), Zstatus, ZapprRemarks, CreatedBy/Date/Time, ChangedBy/Date/Time.
- Status (`prepayment.mjs` l.173, PREPAY_STATUS): 01 pending, 02 approved, 03 rejected, 04 pushed back. Remarks length: REMARKS_MIN 10, REMARKS_MAX 200 (l.174-175).
- Missing: no ABAP doc in repo. Amount precision unverified.

### ZFS_LAS_WEB_T015 (sanction documents, LasSanctionDocument)
- Key: CompanyCode + SrNo + DocNumber (`sanction-documents.mjs` l.41-42). DocNumber without leading zeros (unpad).
- Fields (`sanction-documents.mjs` l.74-89): DocVersion (default "00"), DocCategory (C65), DocType (not a T015 field; type comes from Comments via `parseAgreementComments`, l.73), Description, FileName, MimeType, FileSize, Comments (carries type, version and SHA-256 for agreements), CreatedBy (lowercased), CreatedDate, @odata.etag (If-Match on PATCH).
- Types (config l.66): dossier D03, offered D04, signed D05. Agreement days 15 (config l.67).
- Files: DMS, base64 content (in `sanction-documents.mjs`).
- Lifecycle: written by checker Approve and by the agreement signature (`src/utils/sanctionAgreement.js`).
- Missing: T015 field lengths unverified. `docs/SAP-INTEGRATION.md` ~l.79 says "T015 / T016" for the drawdown documents, but no T016 service exists.

### ZFS_LAS_WEB_T017 (customer request documents, LasCustomerDocument)
- Key: RequestID + DocNumber (`customer-documents.mjs` l.40-46).
- Fields: DocVersion, DocCategory (C67), DocType (D01 PAN, D02 Aadhaar, D03 GST, D04 bank proof, D05 CIN, D06 other; `docs/SAP-INTEGRATION.md` ~l.83), Description (name, 40), FileName (200, case kept), MimeType, FileSize, CreatedBy/Date/Time, ChangedBy/Date/Time. Proposed by `docs/abap/ZFS_LAS_WEB-key-individuals-and-holder.md` section 3 (not yet in SAP): Holder CHAR 20 (blank, `signatory`, or `ki:<PAN>`), DocTypeId CHAR 64.
- Status: none. Mandatory types D01 and D02 (config l.370).
- Files: DMS, up to 5 MB each (`lasDms` note, config l.358). D06 may hold more than three files once the raise is done (ABAP doc, not yet confirmed).
- Missing: holder and doc_type_id are proposed. Do they exist in SAP?

### ZFS_LAS_WEB_T018 (User Defined repayment schedule)
- Key: client, company_code (BUKRS), sr_no (CHAR 8, same type as T004 sr_no), seq (NUMC 3). Source: `docs/abap/ZFS_SD_LASDRAWDOWN-repayment-schedule.md` l.86-112.
- Fields: due_date (DATS), principal_amount (CURR 23,2), out_before, out_after (CURR 23,2), currency (WAERS), local_* stamps.
- OData: LasRepaySchedule, written by maker submit (one row per instalment), replaced on resubmit, removed if the request is not saved (config l.137).
- Status: none.

### ZFS_LAS_WEB_T019 (sale request header) and T020 (lines)
- T019 key: company_code, sale_req_no (NUMC 8, ZFS_LAS13). Fields: sr_no, sanction_no (TB_RFHA 13), customer_no (BU_PARTNER), customer_name (CHAR 80), reason (ZDE_LAS_SALE_REASON), sanction_amount, max_loan_now, shortfall, os_amount (CURR 23,2), currency, status, target_demat (CHAR 16), tpi_ref (CHAR 40), receipt_sr_no, remarks (CHAR 255), created_by (CHAR 12) / created_date / created_time, approved_by / approved_date / approved_time, changed_by / changed_date / changed_time, local_last_changed_at, last_changed_at. Source: `docs/abap/ZFS_LAS_WEB_T019-sale-request.md` l.56-84.
- T020 key: company_code, sale_req_no, line_no (NUMC 4 per the ABAP doc). Fields: coll_line_no (NUMC 8 = T003 line_no), security, isin (CHAR 12), pledged_qty, proposed_qty, approved_qty, transferred_qty, sold_qty, price (DEC 23,2), ltv_pct (DEC 5,2), sale_rate (DEC 23,4), gross_amount, charges, net_amount (CURR 23,2), currency, sale_transaction (TB_RFHA), contract_note (CHAR 40), settlement_date, status, local_last_changed_at. Source l.86-108.
- Status (ZDO_LAS_SALE_STATUS, `sale-request.mjs` l.30-41): 01 Raised, 02 Approved, 03 Transfer Initiated, 04 Transferred, 05 Sold, 06 Settled, 07 Rejected, 08 Cancelled, 09 Sale Raised, 10 Sale Initiated. The ABAP doc's domain (l.499) lists only 01 to 08. Codes 09 and 10 are in code only.
- Reason (ZDO_LAS_SALE_REASON, `sale-request.mjs` l.55): 01 below LTV 3 days, 02 other.
- OData: LasSale (CompanyCode, SaleReqNo NUMC 8, ETag LastChangedAt) with _Lines LasSaleLine (LineNum NUMC 8 in code, `sale-request.mjs` `_Lines` map ~l.116-127). Conflict with the ABAP doc's NUMC 4.
- Lifecycle: one deep POST on create; checker and maker updates PATCH with ETag; cancellation and rejection set status and remarks.

### ZFS_LAS_WEB_T021 (loan closure) and T022 (security lines)
- T021 key: Zbukrs, ZclosureNo (SAP-numbered, padded, `loan-closure.mjs` l.137). Fields: Zsrno, ZsanctionNo, Zcustomer, Zstatus, ZinitRemarks, ZinitBy, ZinitOn, ZapprRemarks, ZapprBy, ZapprOn, Z<step>Status / Z<step>Note / Z<step>At for steps pledge, sale, letter, cibil (`services/closure.mjs` l.26-33), ZmailedOn, ZsaleTransaction, ZsaleStatus, CreatedBy/Date/Time, ChangedBy/Date/Time. Source: `loan-closure.mjs` l.102-120, `services/closure.mjs`.
- T021 status (`services/closure.mjs` l.18, CLOSURE_CODE): 01 pending, 02 approved (running in LAS), 03 rejected, 04 returned, 05 completed. Decision codes (l.35): Approve 02, Reject 03, Pushback 04. Step codes (l.26): 01 pending, 02 running, 03 done, 04 failed.
- T022 key: closure key + ZlineNo (NUMC 8). Fields: ZcollLinenum (NUMC 8, = T003 line), Zsecurity, Zisin, Zcurrency, Zquantity, ZpurPrice, ZsaleTransaction (SAP sale deal number, a TB_RFHA-like value, unverified).
- Lifecycle: POST on Initiate; PATCH on each decision and step.
- Missing: no ABAP doc in repo. Field lengths unverified.
- Conflict: `docs/COLLATERAL-MONITORING.md` l.107-109 proposes T020 (shortfall event), T021 (event lines), T022 (runs) for collateral monitoring. The live closure service already uses T021 and T022 (section 3).

### ZFS_LAS_WEB_T023 (key individuals, LasKeyIndividual)
- Key: request_id (CHAR 10, the T009 request) + row_no (NUMC 2, SAP returns it without the leading zero). Source: `docs/abap/ZFS_LAS_WEB-key-individuals-and-holder.md` l.64-115.
- Fields: pan (CHAR 10), person_name (CHAR 100), aadhaar (CHAR 20, masked only), mobile (CHAR 16), address_line1..3 (CHAR 100), district (CHAR 60), city (CHAR 60), state_name (CHAR 60), pin_code (CHAR 10), pan_verified (CHAR 1, X or blank, LAS-written), pan_verified_date (DATS), pan_verified_time (TIMS), created_by (CHAR 12), created_date, created_time, changed_by (CHAR 12), changed_date, changed_time, local_last_changed_at.
- Lifecycle: list is replaced by deleting rows by key and creating new ones (`sap-services` l.348; delete with If-Match tested 2026-11-24).
- Missing: none obvious. Confirm the number is free (the ABAP doc asks for it).

### ZFS_LAS_WEB_T001 sanction agreement: other stage fields (proposed)
- `sanc_stage`, `checker_appr_by`, `checker_appr_on`, `agreement_signed_on`, `pledged_on` (see T001 above). Status of activation unknown.

## 3. Numbering and key conflicts

1. **T020 to T022 double use.** `docs/COLLATERAL-MONITORING.md` l.107-109 proposes T020 (shortfall events), T021 (event lines) and T022 (runs). The live closure service uses T021 (closure) and T022 (closure lines), `config/sap-services.json` l.277 and `server/services/closure.mjs` l.29. `docs/abap/ZFS_SD_LASDRAWDOWN-repayment-schedule.md` l.82 says T020 to T022 are reserved for collateral monitoring. The sale service also uses T020 (sale lines, `docs/abap/ZFS_LAS_WEB_T019-sale-request.md`). T020 is taken, and T021 and T022 are taken by closure. The collateral-monitoring store is a JSON file (`server/workspace/collateral-monitoring-store.mjs` l.4), which breaks AGENTS.md.
2. **T019 comment is stale.** `server/integrations/sap/loan-closure.mjs` l.4 calls T019 "LasClosure". Sale request uses T019 (`config/sap-services.json` l.212).
3. **T003 key.** `docs/abap/ZFS_LAS_WEB_T003-repledge-line-item.md` (status line l.12): key is MANDT + company_code + sr_no + line_no, security not a key. `docs/SAP-INTEGRATION.md` ~l.144: key CompanyCode + SrNo + Security. `config/sap-services.json` l.43: CompanyCode + SrNo (LineNum in code). Code uses LineNum with a Security fallback (`loan-sanction.mjs` l.110). Needs one answer.
4. **T020 line number width.** ABAP doc: line_no NUMC 4 (`docs/abap/ZFS_LAS_WEB_T019-sale-request.md` l.93). Code: LineNum NUMC 8 (`sale-request.mjs` l.116-127).
5. **T010 OData key vs table key.** Consistent, but the ABAP table key includes gsart and zflow (the OData keys are ProductType and FlowType). Fine.
6. **T016 and T015 mention.** `docs/SAP-INTEGRATION.md` ~l.79 names T016 for drawdown documents. No T016 service or code exists.
7. **T006, T011 unknown.** Not referenced anywhere in the repo.
8. **T012 not exposed.** Priority data is read only through SAP. Test PRE-08 (`docs/testing/LAS-E2E-TEST-SUITE.md` l.69) is open.
9. **T023 number.** The ABAP doc asks to confirm the number is free. It is used by the OData service, so it is in use.
10. **Field-length conflicts (T009).**
   - LegalEntityType: ABAP table proposal CHAR 24 (`docs/abap/ZFS_LAS_WEB-key-individuals-and-holder.md` l.30, l.37). SAP `$metadata` MaxLength 30 (same doc, same section, and code LIMITS l.48). Code uses 30.
   - AcName: `docs/SAP-PERSISTENCE-REQUIREMENTS.md` l.37 and l.54 say 20. Code LIMITS l.46 says 200.
   - CompRegno: doc says 20. Code says 21 (`customer-requests.mjs` l.45).
   - RequestID: doc l.53 says LAS ids are CR- plus 8 characters (11). Code `newRequestId` (l.146) makes 10 characters.
11. **Drawdown status property.** `config/sap-services.json` l.113-115: description says StatusProperty is empty while SAP has none; defaults set it to "Status". `drawdown.mjs` l.2-30: status removed on 2026-10-08. Which is live is unverified.
12. **Sanction remarks and stage.** `config/sap-services.json` l.49-53 sets RemarksProperty "Remark" and StageProperty "SancStage" as defaults, but the description says blank until SAP adds them. Field existence unverified.

## 4. Gaps and unknowns (no evidence in repo)

- ABAP definitions missing for: T002, T003 (full), T005, T007, T008 (full), T013, T014, T015 (full), T021, T022, T009 base table, T004 base table.
- Lengths and types for T002 (Isin, Ltv), T005 (FlowType, Amount), T007 (Amount precision, Remark), T013, T014, T015, T021 and T022 are not in the repo.
- Volume: no sizing data in scope. Known bounds only: 50 receipts per submission (`services/receipts.mjs` l.63), 5 MB per DMS file (config l.358), 500 rows listed for customer requests (`docs/SAP-INTEGRATION.md`, queue lists up to 500).
- Retention and TTL: none defined for any SAP table in scope. Customer request rows and DMS files are not deleted (DMS has no physical delete, `docs/SAP-INTEGRATION.md`).
- Concurrency: ETag If-Match used on T001, T004 (PATCH), T007 (PATCH), T009, T017, T019, T020, T023. Retry once on 412 (`security-deal.mjs` / `loan-sanction.mjs` per SAP-INTEGRATION.md). No locking.
- Idempotency: `F110` and `PostFlows` have no idempotency key (`config/sap-services.json` l.242). A lost answer is never retried.
- Unverified: whether SAP's `RequestID` on T009 should be SAP-assigned (open question 2, `docs/SAP-PERSISTENCE-REQUIREMENTS.md` l.68).