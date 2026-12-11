"""What the portal reads from SAP for an active customer: sanctions, drawdowns, dues, receipts, LAS invoices, refunds, closures,
communications and agreements (SAP-SCHEMA-PLAN §6, appendix-las/existing-tables.md). Customer Central calls SAP OData directly
(§17.3 #8): this replaces every GET {LAS}/api/customer-portal/* call. Nothing is stored here.

PROVISIONAL: the service, binding and entity names below follow LAS's own service list (existing-tables.md §1) and the plan's new
services (§12). They were not read from live $metadata, so they sit in SERVICES / CUSTOMER_FIELD for one-place correction. The
shapes returned (camelCase keys) are the ones the portal's screens already read from LAS; the SAP property names behind them are
assumptions marked in each mapper. SAP_SERVICE_URL_<SERVICE> overrides a root, as for sap_client.
"""
import base64
from datetime import date, timedelta
import binascii
import logging
import re

from portal.integrations import sap_client
from portal.services import sap_customers, sap_dms

log = logging.getLogger(__name__)

SERVICES = {  # key -> (service, entity set)
    "sanction": ("zfs_sd_lassanction", "LasSanction"),                 # T001
    "sanction_line": ("zfs_sd_lassanction", "LasSanctionCollateral"),  # T003
    "drawdown": ("zfs_sd_lasdrawdown", "LasDrawdown"),                 # T004
    "receipt": ("zapi_fs_las_web_t007_o4", "LasWebReceipt"),           # T007
    "due": ("zapi_fs_las_web_t008_o4", "AllocationItem"),              # T008
    "invoice": ("zfs_sd_lasinvoice", "LasInvoice"),                    # T010
    "sanction_doc": ("zapi_fs_las_web_t015_o4", "LasSanctionDocument"),  # T015
    "closure_req": ("zfs_sd_lasreq", "LasClosureRequest"),             # T049
    "origin": ("zfs_sd_lasreq", "LasLoanOrigin"),                      # T050 the portal's loan request, key company_code + sr_no
    "origin_line": ("zfs_sd_lasreq", "LasLoanOriginLine"),             # T051 its collateral lines (product_type, security_id, quantity, line_no)
    "refund_req": ("zfs_sd_lasreq", "LasRefundRequest"),               # T054
    "refund_line": ("zfs_sd_lasreq", "LasRefundLine"),                 # T055 (verified)
    "comm": ("zfs_sd_lascomm", "LasCommunication"),                    # T033
    "comm_att": ("zfs_sd_lascomm", "LasCommAttachment"),               # T034
    "comm_read": ("zfs_sd_lascomm", "LasCommRead"),                    # T035
    "agr_evidence": ("zfs_sd_lasagr", "LasAgreementSigning"),          # T047 (verified)
    "agr_renewal": ("zfs_sd_lasagr", "LasAgreementRenewal"),           # T048
    "change_req": ("zfs_sd_lasonb", "LasChangeRequest"),               # T044 (verified)
    "closure": ("zfs_sd_lasclosure", "LasClosure"),                    # T021 (the maker's / checker's closure, linked by CustReqId)
    "return": ("zfs_sd_lasreturn", "LasReturn"),                     # T024 (plan §5.2, service ZFS_SD_LASRETURN)
    "return_item": ("zfs_sd_lasreturn", "LasReturnItem"),              # T025
    "security": ("zfs_sd_trmsecclass", "Stock"),                       # T002 collateral master (LTV, ISIN)
    "collateral_type": ("zfs_sd_lassanction", "LasCollateralType"),    # the collateral types of the New loan application form
}
# The field that holds the customer in each entity (T001 CustomerCode ... the business partner; the portal's own links use CustomerId).
CUSTOMER_FIELD = {
    "sanction": "CustomerCode", "drawdown": "BusinessPartner", "receipt": "CustomerNo", "due": "Zcustomer", "invoice": "Customer",
    "closure_req": "CustomerId", "refund_req": "CustomerId", "comm": "CustomerId", "comm_read": "CustomerId", "agr_evidence": "CustomerId",
    "change_req": "CustomerId",
}
STATUS_TEXT = {"01": "Pending", "02": "Approved", "03": "Rejected", "04": "Returned for Correction"}

# PROVISIONAL (not read from live $metadata): property names of the communications entities, one place to correct them.
# T033 communication (LAS e-mails and notices pushed to the customer, written by LAS), T034 its attachment PDFs (the bytes are
# in SAP DMS: DocNumber / DocVersion, read through GetContent), T035 the customer's read marks (ItemId = "comm-<id>" or "agr-...").
P_COMM = {"id": "CommId", "customer": "CustomerId", "type": "CommType", "subject": "Subject", "summary": "Summary", "sent_to": "SentTo",
          "application_ref": "ApplicationRef", "sanction_no": "SanctionNo", "drawdown_no": "DrawdownNo", "doc_kind": "DocKind",
          "doc_id": "DocId", "attachment": "AttachmentNames", "sent_at": "SentAt", "source_key": "SourceKey", "body_format": "BodyFormat",
          "body": "Body", "mail_status": "MailStatus"}
# T034 has NO customer column (SAP, 2026-11-27): ownership is checked through the communication (comm_attachments below).
P_COMM_ATT = {"comm": "CommId", "seq": "Seq", "file_name": "FileName", "content_type": "ContentType", "size": "SizeBytes",
              "doc_number": "DocNumber", "doc_version": "DocVersion"}
P_COMM_READ = {"customer": "CustomerId", "item": "ItemId", "read_at": "ReadAt"}
# PROVISIONAL: the T044 change request fields the bell and Home read (the status codes are LAS's; see CHANGE_REQUEST_STATUS).
P_CHANGE_REQ = {"id": "ChangeReqId", "customer": "CustomerId", "status": "Status", "requested_at": "RequestedAt",
                "maker_at": "MakerAt", "checker_at": "CheckerAt", "applied_at": "AppliedAt"}
# PROVISIONAL: the T044 status code -> the word the bell's rules use ("update requested", "sent for approval", ...).
CHANGE_REQUEST_STATUS = {"REQUESTED": "update requested", "FORWARDED": "sent for approval", "APPLIED": "approved", "REJECTED": "rejected"}


# Generated services (this migration) are bound as zfs_sb_<name>_o4; the older LAS services as zfs_sb_<name>_o4_api (SAP, 2026-11-27).
GENERATED = {"zfs_sd_lascore", "zfs_sd_lascomm", "zfs_sd_lasreturn", "zfs_sd_lasonb", "zfs_sd_lasagr", "zfs_sd_lasreq"}


def _binding(service):
    """zfs_sd_lasxyz -> its binding name; other services (zfs_sd_trmsecclass ...) are not known yet and use their own name."""
    if not service.startswith("zfs_sd_"):
        return None
    suffix = "_o4" if service in GENERATED else "_o4_api"
    return f"zfs_sb_{service[len('zfs_sd_'):]}{suffix}"


# ---- names -------------------------------------------------------------------------------------------------------------------------
# The services this migration generated (GENERATED) expose snake_case properties (SAP, 2026-11-27); the screens' code in this package reads
# CamelCase keys. Everything that goes through rows() / post() / patch() is converted here, once: filters, ordering, bodies and rows.
# Differences that are not just case are in ALIAS_IN (SAP name -> the key the screens read).
ALIAS_IN = {"DmsDocNumber": "DocNumber", "DmsDocVersion": "DocVersion", "AttachmentNames": "Attachment", "SentByUser": "SentBy"}
_ALIAS_OUT = {v: k for k, v in ALIAS_IN.items()}
_KEYWORDS = {"eq", "ne", "gt", "ge", "lt", "le", "and", "or", "not", "asc", "desc", "true", "false", "null", "in", "has"}
_GUID = re.compile(r"^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}$")


def _snake(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", _ALIAS_OUT.get(name, name)).lower()


def _camel(name):
    camel = "".join(part.capitalize() for part in name.split("_"))
    return ALIAS_IN.get(camel, camel)


def _expr(text):
    """A $filter / $orderby / $select / key predicate with property names (outside quotes) converted to snake_case. A quoted GUID given to
    comm_id is written as the bare Edm.Guid literal OData wants."""
    if not text:
        return text
    parts = re.split(r"('(?:[^']|'')*')", text)
    out = []
    for i, part in enumerate(parts):
        if i % 2:
            out.append(part)
        else:
            out.append(re.sub(r"\b[A-Z][A-Za-z0-9]*\b", lambda m: m.group(0) if m.group(0).lower() in _KEYWORDS else _snake(m.group(0)), part))
    joined = "".join(out)
    return re.sub(r"(comm_id\s*(?:eq|ne)\s*|comm_id=)'([0-9a-fA-F-]{32,36})'", lambda m: m.group(1) + m.group(2), joined)


def _row_in(row):
    if isinstance(row, list):
        return [_row_in(item) for item in row]
    if not isinstance(row, dict):
        return row
    return {(k if k.startswith(("@", "_")) else _camel(k)): _row_in(v) if isinstance(v, (dict, list)) else v for k, v in row.items()}


def _body_out(value):
    if isinstance(value, dict):
        return {(k if k.startswith(("@", "_")) else _snake(k)): _body_out(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_body_out(v) for v in value]
    return value


def _generated(service):
    return service in GENERATED


def q(value):
    return sap_client.odata_string(value)


def rows(key, flt=None, *, top=200, orderby=None, select=None, expand=None):
    service, entity = SERVICES[key]
    if _generated(service):
        flt, orderby, select = _expr(flt), _expr(orderby), _expr(select)
    found, _ = sap_client.query(service, entity, binding=_binding(service), filter=flt, top=top, orderby=orderby, select=select, expand=expand)
    return [_row_in(row) for row in found] if _generated(service) else found


def post(key, body):
    service, entity = SERVICES[key]
    generated = _generated(service)
    result = sap_client.request(service, "POST", entity, json=_body_out(body) if generated else body, binding=_binding(service))[0]
    return _row_in(result) if generated else result


def key_of(record_id):
    """(company code, serial) of an id the screens use for a SAP row ("9990-10000298", as sanction_item / drawdown_item / receipt_item build
    them), or ("", "") when it is not one. The serial may itself hold a dash, so only the first one splits."""
    company, _, serial = str(record_id or "").strip().partition("-")
    return (company, serial) if company and serial else ("", "")


def sanction_documents(vendor_id):
    """Every T015 document row of this customer's sanctions (memos, dossier, agreement as offered / signed), newest first. The rows carry
    DocNumber and DocVersion, so a document is only ever opened through its owner's own list. Raises sap_client.SapError."""
    me = customer(vendor_id) or {}
    if not me.get("business_partner"):
        return []
    found = []
    for sanction in rows("sanction", customer_filter("sanction", me), top=500):
        where = f"CompanyCode eq {q(sanction['CompanyCode'])} and SrNo eq {q(sanction['SrNo'])}"
        found.extend(rows("sanction_doc", where, top=200))
    found.sort(key=lambda d: (str(d.get("CreatedDate") or ""), str(d.get("CreatedTime") or "")), reverse=True)
    return found


def dms_content(key, doc_number, version="00"):
    """(bytes, mime_type, file_name) of one document filed in SAP DMS: the sanction documents (T015: memos, dossier, agreements) and the
    communication attachments (T034). `key` only names which table the number came from (the bytes are in DMS either way, read through
    GetContent with the document number zero-padded). Raises sap_client.SapError (NOT_FOUND when there is no such document).

    Five routes call this (agreement PDFs, loan documents, refund PDFs, notification attachments) and it was not defined, so none of those
    PDFs could be opened: the page only said "Unable to load"."""
    if not str(doc_number or "").strip():
        raise sap_client.SapError("NOT_FOUND", "Not found.", 404, f"{key} row without a document number")
    return sap_dms.get_original(doc_number, version or "00")


def refusal(err, fallback):
    """(body, status) for a SapError a customer route could not recover from. SAP's own refusal of what the customer sent (a 4xx with
    a message: a rule, a missing value) is passed on in its words and status; anything else (SAP unreachable, a 5xx, the technical user
    refused) says `fallback` with 503. The cause is always in the log (detail), never in the answer.

    Six routes (applications, drawdowns, refunds, closure) call this, and it was not defined: every SAP failure on them ended in an
    AttributeError, a 500 with no JSON, which the page can only show as its generic "could not be sent"."""
    log.warning("SAP_REFUSAL %s status=%s detail=%s", getattr(err, "code", ""), getattr(err, "status", ""), getattr(err, "detail", ""))
    status = getattr(err, "status", 502)
    message = getattr(err, "message", "")
    if 400 <= status < 500 and status not in (401, 403) and message and message != sap_client.UNAVAILABLE_MESSAGE:
        return {"error": message, "code": getattr(err, "code", "")}, status
    return {"error": fallback, "code": getattr(err, "code", "")}, 503


def patch(key, path, body, etag):
    service, entity = SERVICES[key]
    generated = _generated(service)
    result = sap_client.request(service, "PATCH", f"{entity}{_expr(path) if generated else path}", json=_body_out(body) if generated else body,
                                etag=etag, binding=_binding(service))[0]
    return _row_in(result) if generated else result


def delete(key, path, etag):
    """DELETE one row of an entity (path = the key predicate, e.g. "(RefundReqId='RF-1')"); used to withdraw a header whose child rows failed."""
    service, entity = SERVICES[key]
    generated = _generated(service)
    sap_client.request(service, "DELETE", f"{entity}{_expr(path) if generated else path}", etag=etag or "*", binding=_binding(service))


def customer_filter(key, customer):
    """$filter limiting an entity to this customer: the business partner when SAP has one, else the portal customer link."""
    field = CUSTOMER_FIELD[key]
    partner = customer.get("business_partner")
    return f"{field} eq {q(partner if (partner and field != 'CustomerId') else customer['vendor_id'])}"


def customer(vendor_id):
    """The customer's SAP record (vendor-shaped), or None. Without a business partner on the row, the one LAS holds for the same e-mail on
    another row is used (sap_customers.partner_by_email), so a migrated customer sees the loans LAS made for them."""
    me = sap_customers.get(vendor_id)
    if me and not me.get("business_partner") and me.get("email"):
        partner = sap_customers.partner_by_email(me["email"])
        if partner:
            me = {**me, "business_partner": partner}
    return me


def _flag(value):
    return value is True or str(value).strip().upper() in ("X", "TRUE", "1")


def _pad(value):
    text = str(value or "").strip()
    return text.zfill(2) if text.isdigit() else text


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


# ---- communications (T033-T035) ---------------------------------------------------------------------------------------------------

def comm_rows(customer_id, flt=None, *, top=200, orderby=None):
    """This customer's communications (T033), newest first when `orderby` says so. Only ever this customer's own rows."""
    clause = f"{P_COMM['customer']} eq {q(customer_id)}" + (f" and ({flt})" if flt else "")
    found = rows("comm", clause, top=top, orderby=orderby)
    # A notice whose mail failed (MailStatus "failed", 2026-12-07) is not shown to the customer: not in the list, the bell, its
    # PDFs, or as a read mark. Filtered here so every read of T033 has the same rule.
    return [r for r in found if str(r.get(P_COMM["mail_status"]) or "").strip().lower() != "failed"]


def _guid(value):
    text = str(value or "").strip()
    return text.lower() if _GUID.match(text) else None


def comm_attachments(customer_id, comm_id=None):
    """The attachment rows (T034) of this customer's communications, or only those of one communication. T034 has no customer column, so
    ownership comes from T033: only communications that are this customer's own rows are ever asked for."""
    if comm_id is not None:
        guid = _guid(comm_id)
        if guid is None or not comm_rows(customer_id, f"{P_COMM['id']} eq {q(guid)}", top=1, orderby=None):
            return []  # not a communication of this customer: nothing to show
        ids = [guid]
    else:
        ids = [g for g in (_guid(r.get(P_COMM["id"])) for r in comm_rows(customer_id, top=200, orderby=f"{P_COMM['sent_at']} desc")) if g]
    found = []
    for start in range(0, len(ids), 20):
        chunk = ids[start:start + 20]
        clause = " or ".join(f"{P_COMM_ATT['comm']} eq {q(guid)}" for guid in chunk)
        found += rows("comm_att", clause, top=500, orderby=f"{P_COMM_ATT['comm']} asc,{P_COMM_ATT['seq']} asc")
    return found


def read_marks(customer_id):
    """The set of item ids this customer has read (T035). Raises sap_client.SapError."""
    return {r.get(P_COMM_READ["item"]) for r in rows("comm_read", f"{P_COMM_READ['customer']} eq {q(customer_id)}", top=2000)}


def mark_read(customer_id, item_ids, read_at):
    """Records read marks (one T035 row each). A mark that already exists (DUPLICATE_KEY) is fine."""
    for item_id in item_ids:
        try:
            post("comm_read", {P_COMM_READ["customer"]: customer_id, P_COMM_READ["item"]: item_id, P_COMM_READ["read_at"]: read_at})
        except sap_client.SapError as err:
            if err.code != "DUPLICATE_KEY":
                raise


# ---- mappers (SAP property -> the key the screens read) -----------------------------------------------------------------------------

def _pledge_of(row):
    """Where the security pledge stands, from the sanction's own T001 fields (the tracker's `pledge` block): AgreementSignedOn is when the securities
    went to TPI (they are sent once the customer signs), PledgedOn / TpiStatus 02 is TPI's confirmation. TpiStatus alone is not relied on: SAP leaves
    it blank on sanctions that were pledged."""
    sent, pledged = row.get("AgreementSignedOn") or None, row.get("PledgedOn") or None
    tpi = _pad(row.get("TpiStatus"))
    state = "pledged" if pledged or tpi == "02" else "initiated" if sent or tpi == "01" else "not_started"
    return {"state": state, "initiatedOn": sent or "", "pledgedOn": pledged or "", "lines": []}


def sanction_item(row):
    status = _pad(row.get("Status"))
    return {
        "checkerApprovedOn": row.get("CheckerApprovedOn") or None, "agreementSignedOn": row.get("AgreementSignedOn") or None,
        "pledgedOn": row.get("PledgedOn") or None, "pledge": _pledge_of(row),
        "id": f"{row.get('CompanyCode')}-{row.get('SrNo')}", "companyCode": row.get("CompanyCode"), "srNo": row.get("SrNo"),
        "sanctionNo": row.get("SanctionNo") or None, "status": status, "statusText": STATUS_TEXT.get(status, ""),
        "stage": row.get("SancStage") or None, "customerName": row.get("CustomerName"), "requestedAmount": _num(row.get("RequestedAmount")),
        "maxLoanAmount": _num(row.get("MaxLoanAmount")), "currency": row.get("Currency") or "INR", "proposalDate": row.get("ProposalDate"),
        "startDate": row.get("StartDate"), "endDate": row.get("EndDate"), "penalInterest": row.get("PenalInterest"),
        "decisionRemark": row.get("Remark") or None, "etag": row.get("@odata.etag"),
        # The names the Dashboard's Applications table and loans summary read (LAS's journey shape).
        "requestNo": row.get("SrNo"), "appliedOn": row.get("ProposalDate"),
        # What the customer sees as the amount: for an application still with LAS, what was applied for (not the max loan the collateral
        # allows, which is higher); once approved, the sanctioned limit.
        "limit": _num(row.get("RequestedAmount")) if status != "02" and _num(row.get("RequestedAmount")) else _num(row.get("MaxLoanAmount")),
    }


def drawdown_item(row):
    status = _pad(row.get("Status") or "01")
    return {
        "id": f"{row.get('CompanyCode')}-{row.get('SrNo')}", "companyCode": row.get("CompanyCode"), "srNo": row.get("SrNo"),
        "transactionNo": row.get("TransactionNo") or None, "sanctionNo": row.get("SanctionNo"), "status": status,
        "statusText": STATUS_TEXT.get(status, ""), "stage": row.get("PortalStage") or None, "round": row.get("PortalRound"),
        "amount": _num(row.get("DrawdownAmount")), "currency": row.get("Currency") or "INR", "startDate": row.get("StartDate"),
        "endDate": row.get("EndDate"), "interestRate": row.get("InterestRate"), "returnRemark": row.get("Remark") or None,
        # SAP's drawdown product type (23A Term Loan, 23E Credit Line, 23F Tranche): the one the customer chose on the request.
        "productType": row.get("ProductType") or None,
        "etag": row.get("@odata.etag"),
    }


def invoice_item(row):
    return {
        "id": row.get("InvoiceNo") or f"{row.get('SanctionNo')}-{row.get('DueDate')}-{row.get('FlowType')}", "invoiceNo": row.get("InvoiceNo"),
        "sanctionNo": row.get("SanctionNo"), "disbursementNo": row.get("DisbursementNo"), "dueDate": row.get("DueDate"),
        "invoiceDate": row.get("InvoiceDate"), "description": row.get("FlowDescription") or row.get("FlowType"),
        "amount": _num(row.get("InvoiceAmount")), "currency": row.get("Currency") or "INR",
        "status": "posted" if _pad(row.get("PostStatus")) == "02" else "pending",
    }


def due_item(row):
    amount, paid = _num(row.get("Zamt")), _num(row.get("ZaAmt"))
    outstanding = max(amount - paid, 0.0)
    status = "paid" if _flag(row.get("ZaFull")) or outstanding == 0 else ("partially_paid" if paid else "due")
    return {
        "sanctionNo": row.get("ZsanctionNo"), "disbursementNo": row.get("ZdisburseRfha"), "instalment": row.get("Zsno"),
        "dueDate": row.get("ZdueDate") or row.get("ZpayDate"), "kind": row.get("Zflow"), "description": row.get("ZflowText") or row.get("Zflow"),
        "amount": amount, "paid": paid, "outstanding": outstanding, "currency": row.get("Zcurr") or "INR", "status": status,
    }


def receipt_item(row):
    status = {"01": "pending", "02": "confirmed", "03": "rejected", "04": "cancelled"}.get(_pad(row.get("Zstatus")), "pending")
    amount, applied = _num(row.get("Amount")), _num(row.get("ZbAmt"))
    allocation = ("pending_approval" if status == "pending" else "rejected" if status == "rejected" else "cancelled" if status == "cancelled"
                  else "allocated" if applied >= amount > 0 else "partially_allocated" if applied > 0 else "unallocated")
    return {
        "receiptId": f"{row.get('CompanyCode')}-{row.get('SrNo')}", "receiptNo": row.get("SrNo"), "paymentDate": row.get("ZrecDate"),
        "reference": row.get("UtrNo"), "referenceType": row.get("UtrType"), "sanctionNo": row.get("SanctionNo"),
        "disbursementNo": row.get("DisbursementNo"), "amount": amount, "applied": applied, "unapplied": max(amount - applied, 0.0),
        "currency": row.get("Currency") or "INR", "status": status, "allocationStatus": allocation,
    }


# ---- journey and finance ----------------------------------------------------------------------------------------------------------

def drawdown_word(item, settled=frozenset()):
    """A drawdown's status as the screens read it. SAP: 01 pending (requested), 02 approved and, once it has a disbursement number, paid out
    (disbursed; settled when every principal due of it is paid), 03 rejected (not_approved)."""
    code = item["status"]
    if code == "03":
        return "not_approved"
    if code == "01":
        return "requested"
    if code == "02":
        if not item.get("transactionNo"):
            return "approved"
        return "settled" if item["transactionNo"] in settled else "disbursed"
    return code


def _settled_disbursements(me, vendor_id):
    """The disbursement numbers whose principal dues are all paid (there are some, and none is outstanding). Empty when the dues cannot be read."""
    try:
        principal = {}
        for r in rows("due", customer_filter("due", me), top=500):
            line = due_item(r)
            if flow_kind(line["kind"]) == "principal":
                principal[line["disbursementNo"]] = principal.get(line["disbursementNo"], 0.0) + line["outstanding"]
    except sap_client.SapError as err:
        log.warning("LOAN_DUES_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return frozenset()
    return frozenset(no for no, outstanding in principal.items() if no and outstanding == 0)


def journey(vendor_id, stage):
    """{customerNo, customerName, onboarded, stage, steps, sanctions, drawdowns, invoices, invoicesAvailable} for My loans."""
    base = {"onboarded": True, "stage": stage, "steps": [], "sanctions": [], "drawdowns": [], "invoices": [], "invoicesAvailable": True}
    me = customer(vendor_id) or {}
    if not me.get("business_partner"):
        return {**base, "customerNo": None, "customerName": me.get("vendor_legal_name")}
    out = {**base, "customerNo": me["business_partner"], "customerName": me.get("vendor_legal_name")}
    out["sanctions"] = [sanction_item(r) for r in rows("sanction", customer_filter("sanction", me), orderby="ProposalDate desc")]
    for s in out["sanctions"]:
        # Approved by the checker but T001 has no signed date yet: the signed copy in T015 (type D05) is what the Agreements page reads as signed,
        # so the tracker says the same instead of still asking for a signature. The pledge state is left to SAP's own fields.
        if s["checkerApprovedOn"] and not s["agreementSignedOn"]:
            try:
                docs = rows("sanction_doc", f"CompanyCode eq {q(s['companyCode'])} and SrNo eq {q(s['srNo'])}", top=50)
            except sap_client.SapError as err:
                log.warning("LOAN_SIGNED_COPY_UNREAD vendor=%s id=%s: %s", vendor_id, s["id"], err.code)
                continue
            signed = [d for d in docs if "type=D05" in str(d.get("Comments") or "")]
            if signed:
                s["agreementSignedOn"] = str(signed[0].get("DocDate") or signed[0].get("CreatedDate") or "")[:10] or None
    out["drawdowns"] = [drawdown_item(r) for r in rows("drawdown", customer_filter("drawdown", me), orderby="StartDate desc")]
    settled = _settled_disbursements(me, vendor_id)
    for d in out["drawdowns"]:
        # The screens read LAS's words for a drawdown (requested, approved, disbursed, settled, not_approved), not SAP's 01/02/03.
        d["statusCode"], d["status"] = d["status"], drawdown_word(d, settled)
    try:
        out["invoices"] = [invoice_item(r) for r in rows("invoice", customer_filter("invoice", me), orderby="DueDate desc")]
    except sap_client.SapError as err:
        if err.code in ("SAP_AUTH", "SAP_NOT_CONFIGURED"):
            raise
        log.warning("LOAN_INVOICES_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        out["invoicesAvailable"] = False
    return out


# What a TRM flow type is in the money (LAS customer-finance.mjs kindOf / DUES_FLOWS): 1200 is interest, 1110/1130/1140/1120 principal,
# every other flow a fee (GST types are not told apart here).
INTEREST_FLOW = "1200"
PRINCIPAL_FLOWS = ("1110", "1130", "1140", "1120")
# A prepayment (SAP flow 1108) is money the customer has paid in, not a due or a charge: LAS shows it as Prepayment (2026-12-04).
PREPAYMENT_FLOWS = ("1108",)
DISBURSEMENT_FLOWS = ("1100", "1106")  # flow category 10: money paid out, never a due (LAS allocation.mjs PAID_OUT_CATEGORY)
DUE_WINDOW_DAYS = 7  # a due falling within this many days is "due", else "upcoming"


def flow_kind(flow):
    flow = str(flow or "").strip()
    return "interest" if flow == INTEREST_FLOW else "principal" if flow in PRINCIPAL_FLOWS else "fee"


def _paise(value):
    return round((float(value or 0)) * 100)


def _total(rows, pick):
    return sum(_paise(pick(r)) for r in rows) / 100


def due_status(line, today):
    """paid | overdue | due | partially_paid | upcoming, as LAS words a due's status (customer-finance.mjs dueStatus)."""
    if _paise(line.get("outstanding")) <= 0:
        return "paid"
    due = str(line.get("dueDate") or "")[:10]
    if due and due < today:
        return "overdue"
    if due and due <= (date.fromisoformat(today) + timedelta(days=DUE_WINDOW_DAYS)).isoformat():
        return "due"
    return "partially_paid" if _paise(line.get("paid")) > 0 else "upcoming"


def _drawdown_line(d):
    """A drawdown as the money screens read it (LAS financeOf): status disbursed | approved | pending_approval | rejected."""
    disbursed = bool(d.get("transactionNo"))
    status = {"03": "rejected", "02": "disbursed" if disbursed else "approved", "01": "pending_approval"}.get(d["status"], "submitted")
    approval = {"03": "rejected", "02": "approved", "01": "checker"}.get(d["status"], "")
    return {
        "id": d["id"], "applicationNo": d.get("srNo"), "disbursementNo": d.get("transactionNo") or "", "sanctionNo": d.get("sanctionNo") or "",
        "currency": d.get("currency") or "INR", "requestedAmount": d.get("amount"),
        "approvedAmount": d.get("amount") if d["status"] == "02" else None, "disbursedAmount": d.get("amount") if disbursed else None,
        "appliedOn": d.get("startDate") or "", "approvedOn": "", "disbursedOn": (d.get("startDate") or "") if disbursed else "",
        "rate": d.get("interestRate"), "maturityDate": d.get("endDate") or "", "status": status, "approval": approval,
        "stage": {"disbursed": "disbursed", "approved": "approved", "pending_approval": "with_checker", "rejected": "not_approved"}.get(status, ""),
        "stageLabel": d.get("statusText") or "", "documentId": d["id"] if d["status"] == "02" else "", "stageHistory": [],
    }


def closed_sanction_numbers(customer):
    """SanctionNos whose loan closure LAS approved: the customer's closure requests that reached LAS (INITIATED) and whose closure row is
    approved (Zstatus 02 or 05, as customer_loan_closure.CLOSURE_TEXT reads them). A repaid loan is kept in the facilities this way."""
    closed = set()
    for req in rows("closure_req", customer_filter("closure_req", customer), top=200):
        if str(req.get("Status") or "").upper() != "INITIATED" or not req.get("SanctionNo"):
            continue
        found = rows("closure", f"CustReqId eq {q(req.get('ClosureReqId'))}", top=1)
        if found and str(found[0].get("Zstatus") or "").zfill(2) in ("02", "05"):
            closed.add(req["SanctionNo"])
    return closed


def finance_figures(sanctions, drawdowns, schedule, payments, transactions, today, closed=frozenset()):
    """facilities, drawdowns and the headline summary from rows already read (LAS customer-finance.mjs financeOf / summaryOf), each figure
    from one source. Utilised is the disbursed drawdowns' total; Available is the sanctioned limit net of what is utilised and of pending
    drawdowns (LAS uses the collateral's drawing power: not read here, so the limit stands in for it). A sanction in `closed` (its loan was
    repaid and closed) is a facility too, status "repaid", with nothing available."""
    lines = [_drawdown_line(d) for d in drawdowns]
    facilities = []
    for sanction in (s for s in sanctions if s["status"] == "02" or (s.get("sanctionNo") and s["sanctionNo"] in closed)):
        no = sanction.get("sanctionNo") or ""
        mine = [d for d in lines if d["sanctionNo"] == no]
        utilised = _total([d for d in mine if d["status"] == "disbursed"], lambda d: d["disbursedAmount"])
        pending = _total([d for d in mine if d["status"] == "pending_approval"], lambda d: d["requestedAmount"])
        own = [line for line in schedule if line["sanctionNo"] == no]
        unscheduled = any(
            d["status"] == "disbursed" and not any(line["kind"] == "principal" and line["disbursementNo"] == d["disbursementNo"] for line in own) for d in mine)
        limit = sanction.get("maxLoanAmount") or 0
        repaid = no in closed
        facilities.append({
            "id": sanction["id"], "sanctionNo": no, "applicationNo": sanction.get("srNo"), "product": "LAS", "currency": sanction.get("currency") or "INR",
            "sanctionedAmount": limit, "sanctionDate": sanction.get("proposalDate") or "", "validFrom": sanction.get("startDate"),
            "validUntil": sanction.get("endDate"), "utilised": utilised, "available": 0.0 if repaid else max(0.0, limit - utilised - pending),
            "outstandingPrincipal": None if unscheduled else _total([line for line in own if line["kind"] == "principal"], lambda line: line["outstanding"]),
            "status": "repaid" if repaid else "expired" if sanction.get("endDate") and str(sanction["endDate"])[:10] < today else "active",
            "drawdowns": len(mine),
        })
    facilities.sort(key=lambda f: f["sanctionDate"], reverse=True)

    actual = [t for t in transactions if t["status"] == "posted"]
    open_lines = [line for line in schedule if _paise(line["outstanding"]) > 0]
    upcoming = [line for line in open_lines if str(line["dueDate"] or "") >= today]
    next_date = min((line["dueDate"] for line in upcoming), default="")

    def of_kind(rows, kinds):
        return _total([line for line in rows if line["kind"] in kinds], lambda line: line["outstanding"])

    principal = of_kind(open_lines, ("principal",))
    due_now = [line for line in open_lines if str(line["dueDate"] or "") <= today]
    monthly = {}
    for t in actual:
        month = str(t["date"] or "")[:7]
        row = monthly.setdefault(month, {"month": month, "inflow": 0, "outflow": 0})
        row["inflow"] += _paise(t["inflow"])
        row["outflow"] += _paise(t["outflow"])
    on_next = [line for line in upcoming if line["dueDate"] == next_date]
    summary = {
        "asOf": today, "sanctioned": _total(facilities, lambda f: f["sanctionedAmount"]), "utilised": _total(facilities, lambda f: f["utilised"]),
        "available": _total(facilities, lambda f: f["available"]),
        "disbursed": _total([t for t in actual if t["type"] == "disbursement"], lambda t: t["inflow"]),
        "inflows": _total(actual, lambda t: t["inflow"]), "outflows": _total(actual, lambda t: t["outflow"]),
        "net": sum(_paise(t["inflow"]) - _paise(t["outflow"]) for t in actual) / 100,
        "pendingPayments": _total([p for p in payments if p["status"] == "pending"], lambda p: p["amount"]),
        "principalRepaid": _total([line for line in schedule if line["kind"] == "principal"], lambda line: line["paid"]),
        "interestPaid": _total([line for line in schedule if line["kind"] == "interest"], lambda line: line["paid"]),
        "feesPaid": _total([line for line in schedule if line["kind"] == "fee"], lambda line: line["paid"]),
        # Billed so far: the dues whose date has come (LAS reads SAP's posted flows; the schedule is what is read here).
        "interestCharged": _total([line for line in schedule if line["kind"] == "interest" and str(line["dueDate"] or "") <= today], lambda line: line["amount"]),
        "feesCharged": _total([line for line in schedule if line["kind"] == "fee" and str(line["dueDate"] or "") <= today], lambda line: line["amount"]),
        # Principal counts in full; interest and fees once they fall due (LAS exposureOf).
        "outstandingPrincipal": principal,
        "outstanding": (_paise(principal) + _paise(of_kind(due_now, ("interest", "fee")))) / 100,
        "overdue": _total([line for line in open_lines if str(line["dueDate"] or "") < today], lambda line: line["outstanding"]),
        "nextDue": ({"date": next_date, "principal": of_kind(on_next, ("principal",)), "interest": of_kind(on_next, ("interest",)),
                     "charges": of_kind(on_next, ("fee",)), "total": _total(on_next, lambda line: line["outstanding"])} if next_date else None),
        "monthly": [{"month": m["month"], "inflow": m["inflow"] / 100, "outflow": m["outflow"] / 100, "net": (m["inflow"] - m["outflow"]) / 100}
                    for m in sorted(monthly.values(), key=lambda m: m["month"])],
    }
    return {"facilities": facilities, "drawdowns": lines, "summary": summary}


def finance(vendor_id):
    """{customerNo, customerName, facilities, drawdowns, schedule, payments, transactions, summary, available} as the Finance screens and
    statements read them (LAS's own customer-finance answer, worked out here from SAP's rows)."""
    me = customer(vendor_id) or {}
    body = {"customerNo": me.get("business_partner"), "customerName": me.get("vendor_legal_name"), "facilities": [], "drawdowns": [],
            "transactions": [], "schedule": [], "payments": []}
    if not me.get("business_partner"):
        return body
    today = date.today().isoformat()
    sanctions = [sanction_item(r) for r in rows("sanction", customer_filter("sanction", me), orderby="ProposalDate desc")]
    drawdowns = [drawdown_item(r) for r in rows("drawdown", customer_filter("drawdown", me))]
    disbursed = [d for d in drawdowns if d["transactionNo"]]
    # The per-due allocation lines (T013 history) are not read yet: null says so (the page then shows "can't be shown", not "not applied").
    payments = [{**receipt_item(r), "allocations": None} for r in rows("receipt", customer_filter("receipt", me), orderby="ZrecDate desc")]
    schedule = []
    for r in rows("due", customer_filter("due", me), orderby="ZdueDate asc", top=500):
        if str(r.get("Zflow") or "").strip() in DISBURSEMENT_FLOWS or str(r.get("Zflow") or "").strip() in PREPAYMENT_FLOWS:
            continue
        line = due_item(r)
        line = {**line, "kind": flow_kind(line["kind"]), "advance": 0.0, "id": f"{line['disbursementNo']}/{line['dueDate']}/{r.get('Zflow')}/{r.get('Zsno')}"}
        schedule.append({**line, "status": due_status(line, today)})
    transactions = sorted(
        [{"id": f"disb-{d['transactionNo']}", "date": d["startDate"], "reference": d["transactionNo"], "sanctionNo": d["sanctionNo"],
          "disbursementNo": d["transactionNo"], "type": "disbursement", "description": "Loan amount paid out to you", "inflow": d["amount"],
          "outflow": 0, "charged": 0, "currency": d["currency"], "status": "posted", "paymentReference": ""} for d in disbursed]
        + [{"id": f"pay-{p['receiptId']}", "date": p["paymentDate"], "reference": p["receiptNo"], "sanctionNo": p["sanctionNo"],
            "disbursementNo": p["disbursementNo"], "type": "reversal" if p["status"] in ("cancelled", "rejected") else "payment",
            "description": {"pending": "Payment being verified", "rejected": "Payment not accepted", "cancelled": "Payment cancelled"}.get(p["status"], "Payment received"),
            "inflow": 0, "outflow": p["amount"], "charged": 0, "currency": p["currency"], "status": "posted" if p["status"] == "confirmed" else p["status"],
            "paymentReference": p["reference"]} for p in payments],
        key=lambda t: str(t["date"] or ""), reverse=True)
    body.update(finance_figures(sanctions, drawdowns, schedule, payments, transactions, today, closed=closed_sanction_numbers(me)))
    body.update({"payments": payments, "schedule": schedule, "transactions": transactions,
                 "available": {"flows": True, "schedule": True, "payments": True, "allocations": True}})
    return body
