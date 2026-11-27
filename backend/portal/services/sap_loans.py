"""What the portal reads from SAP for an active customer: sanctions, drawdowns, dues, receipts, LAS invoices, refunds, closures,
communications and agreements (SAP-SCHEMA-PLAN §6, appendix-las/existing-tables.md). Customer Central calls SAP OData directly
(§17.3 #8): this replaces every GET {LAS}/api/customer-portal/* call. Nothing is stored here.

PROVISIONAL: the service, binding and entity names below follow LAS's own service list (existing-tables.md §1) and the plan's new
services (§12). They were not read from live $metadata, so they sit in SERVICES / CUSTOMER_FIELD for one-place correction. The
shapes returned (camelCase keys) are the ones the portal's screens already read from LAS; the SAP property names behind them are
assumptions marked in each mapper. SAP_SERVICE_URL_<SERVICE> overrides a root, as for sap_client.
"""
import base64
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
          "doc_id": "DocId", "attachment": "Attachment", "sent_at": "SentAt", "source_key": "SourceKey", "body_format": "BodyFormat",
          "body": "Body"}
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
    """The customer's SAP record (vendor-shaped), or None."""
    return sap_customers.get(vendor_id)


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
    return rows("comm", clause, top=top, orderby=orderby)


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

def sanction_item(row):
    status = _pad(row.get("Status"))
    return {
        "id": f"{row.get('CompanyCode')}-{row.get('SrNo')}", "companyCode": row.get("CompanyCode"), "srNo": row.get("SrNo"),
        "sanctionNo": row.get("SanctionNo") or None, "status": status, "statusText": STATUS_TEXT.get(status, ""),
        "stage": row.get("SancStage") or None, "customerName": row.get("CustomerName"), "requestedAmount": _num(row.get("RequestedAmount")),
        "maxLoanAmount": _num(row.get("MaxLoanAmount")), "currency": row.get("Currency") or "INR", "proposalDate": row.get("ProposalDate"),
        "startDate": row.get("StartDate"), "endDate": row.get("EndDate"), "penalInterest": row.get("PenalInterest"),
        "decisionRemark": row.get("Remark") or None, "etag": row.get("@odata.etag"),
    }


def drawdown_item(row):
    status = _pad(row.get("Status") or "01")
    return {
        "id": f"{row.get('CompanyCode')}-{row.get('SrNo')}", "companyCode": row.get("CompanyCode"), "srNo": row.get("SrNo"),
        "transactionNo": row.get("TransactionNo") or None, "sanctionNo": row.get("SanctionNo"), "status": status,
        "statusText": STATUS_TEXT.get(status, ""), "stage": row.get("PortalStage") or None, "round": row.get("PortalRound"),
        "amount": _num(row.get("DrawdownAmount")), "currency": row.get("Currency") or "INR", "startDate": row.get("StartDate"),
        "endDate": row.get("EndDate"), "interestRate": row.get("InterestRate"), "returnRemark": row.get("Remark") or None,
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

def journey(vendor_id, stage):
    """{customerNo, customerName, onboarded, stage, steps, sanctions, drawdowns, invoices, invoicesAvailable} for My loans."""
    base = {"onboarded": True, "stage": stage, "steps": [], "sanctions": [], "drawdowns": [], "invoices": [], "invoicesAvailable": True}
    me = customer(vendor_id) or {}
    if not me.get("business_partner"):
        return {**base, "customerNo": None, "customerName": me.get("vendor_legal_name")}
    out = {**base, "customerNo": me["business_partner"], "customerName": me.get("vendor_legal_name")}
    out["sanctions"] = [sanction_item(r) for r in rows("sanction", customer_filter("sanction", me), orderby="ProposalDate desc")]
    out["drawdowns"] = [drawdown_item(r) for r in rows("drawdown", customer_filter("drawdown", me), orderby="StartDate desc")]
    try:
        out["invoices"] = [invoice_item(r) for r in rows("invoice", customer_filter("invoice", me), orderby="DueDate desc")]
    except sap_client.SapError as err:
        if err.code in ("SAP_AUTH", "SAP_NOT_CONFIGURED"):
            raise
        log.warning("LOAN_INVOICES_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        out["invoicesAvailable"] = False
    return out


def finance(vendor_id):
    """{customerNo, customerName, transactions, schedule, payments} as the Finance screens and statements read them."""
    me = customer(vendor_id) or {}
    body = {"customerNo": me.get("business_partner"), "customerName": me.get("vendor_legal_name"), "transactions": [], "schedule": [], "payments": []}
    if not me.get("business_partner"):
        return body
    draws = [drawdown_item(r) for r in rows("drawdown", customer_filter("drawdown", me) + " and TransactionNo ne ''")]
    payments = [receipt_item(r) for r in rows("receipt", customer_filter("receipt", me), orderby="ZrecDate desc")]
    body["payments"] = payments
    body["schedule"] = [due_item(r) for r in rows("due", customer_filter("due", me), orderby="ZdueDate asc", top=500)]
    body["transactions"] = sorted(
        [{"date": d["startDate"], "reference": d["transactionNo"], "sanctionNo": d["sanctionNo"], "disbursementNo": d["transactionNo"],
          "type": "disbursement", "description": "Loan disbursement", "inflow": d["amount"], "outflow": 0, "charged": 0,
          "currency": d["currency"], "status": "posted", "paymentReference": ""} for d in draws]
        + [{"date": p["paymentDate"], "reference": p["receiptNo"], "sanctionNo": p["sanctionNo"], "disbursementNo": p["disbursementNo"],
            "type": "payment", "description": "Payment", "inflow": 0, "outflow": p["amount"], "charged": 0, "currency": p["currency"],
            "status": p["status"], "paymentReference": p["reference"]} for p in payments],
        key=lambda t: str(t["date"] or ""), reverse=True)
    return body


# ---- documents in SAP DMS (the contract: function GetContent(DocNumber) -> ContentBase64, MimeType, FileName) ----------------------

def decode_content(text):
    """base64 or base64url (padded or not) from SAP -> bytes; raises SapError when it is not base64."""
    raw = str(text or "").strip().replace("-", "+").replace("_", "/")
    try:
        return base64.b64decode(raw + "=" * (-len(raw) % 4), validate=True)
    except (binascii.Error, ValueError) as err:
        raise sap_client.SapError("SAP_BAD_RESPONSE", sap_client.UNAVAILABLE_MESSAGE, 502, "document content is not base64") from err


def dms_content(key, doc_number, doc_version="00"):
    """(bytes, mime type, file name) of one DMS document, read straight from DMS (services/sap_dms.py, GetOriginal). `key` is only the entity the
    caller found the number on (kept for the callers' signature): DMS does not depend on it. Raises sap_client.SapError."""
    content, mime, name = sap_dms.get_original(doc_number, doc_version or "00")
    return content, mime if mime != "application/octet-stream" else "application/pdf", name or f"{doc_number}.pdf"


def sanction_documents(vendor_id):
    """The customer's T015 documents (Sanction / Drawdown memos and agreements) as rows, newest first."""
    me = customer(vendor_id) or {}
    sanctions = rows("sanction", customer_filter("sanction", me), select="CompanyCode,SrNo,SanctionNo") if me.get("business_partner") else []
    found = []
    for s in sanctions:
        found += rows("sanction_doc", f"CompanyCode eq {q(s['CompanyCode'])} and SrNo eq {q(s['SrNo'])}", orderby="CreatedDate desc")
    return found


# ---- answering a refused write ------------------------------------------------------------------------------------------------------

def refusal(err, fallback):
    """(body, status) for a SapError on a customer's write: SAP's own words for a refusal (4xx) the customer may read, the plain
    `fallback` and 503 for anything that is not the customer's to fix (SAP down, the technical user refused, a bad answer)."""
    if 400 <= err.status < 500 and err.code not in ("SAP_AUTH", "SAP_NOT_CONFIGURED"):
        return {"error": err.message or fallback, "code": err.code}, err.status
    return {"error": fallback}, 503


def key_of(item_id):
    """('1000', '00000012') from a '1000-00000012' id the screens use (company code, serial), or (None, None)."""
    company, _, serial = str(item_id or "").partition("-")
    return (company, serial) if company and serial else (None, None)
