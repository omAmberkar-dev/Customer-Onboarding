"""The customer's agreements, for every reader in the portal (home, notifications, the hold, the Agreements page).

LAS Central no longer answers for them over HTTP (§17.3 #8): the portal reads SAP itself and the agreement stays authoritative in SAP.
An agreement is a sanction's agreement documents in T015 (offered D04, signed D05; the type, version and SHA-256 travel in the
document's Comments), the sanction's dates in T001, the renewal request in T048 and the signing evidence in T047. Nothing is stored
here; one page load is kept from reading SAP once per widget by the SAP cache table T088 (scope AGREEMENT, CACHE_SECONDS).

PROVISIONAL (not yet read from live SAP): the Comments layout (`type=D04;version=2;sha256=<hex>` or JSON), the T001 stage that means "agreement
issued" (SancStage 10), the signatory (the customer's contact; designation SIGNATORY_DESIGNATION) and the T047/T048 property names.
Readers that only decorate a page (home, notification feed) get [] / None when SAP is unreachable, never an error.
"""
import json
import logging
import re
from datetime import date, datetime, timezone

from portal.integrations import sap_client
from portal.services import sap_core, sap_loans

log = logging.getLogger(__name__)

CACHE_SECONDS = 30
AGREEMENT_STAGE = "10"            # T001 SancStage while the agreement awaits signature (appendix-las/agreements.md §3)
TYPE_OFFERED, TYPE_SIGNED = "D04", "D05"
SIGNATORY_DESIGNATION = "Authorised Signatory"


def _key(vendor_id):
    return f"AGR:{vendor_id}"


def parse_comments(text):
    """{type, version, sha256} from a T015 Comments value: JSON, or key=value pairs separated by ; , or spaces."""
    text = str(text or "").strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}
    meta = {k.lower(): v for k, v in re.findall(r"(\w+)=([^;,\s]+)", text)}
    # LAS writes the version as a bare token ("type=D04 v2 sha256=..."), not version=2 (checked live in SAP 2026-12-01).
    if "version" not in meta:
        bare = re.search(r"(?:^|[\s;,])v(\d+)(?=$|[\s;,])", text)
        if bare:
            meta["version"] = bare.group(1)
    # The customer's signature area: "sig=<page>,<x>,<y>,<width>,<height>" (page 1-based, PDF points from the bottom-left). Its commas are why
    # the generic pattern above would read only the page.
    area = re.search(r"(?:^|[\s;])sig=(\d+),(\d+(?:\.\d+)?),(\d+(?:\.\d+)?),(\d+(?:\.\d+)?),(\d+(?:\.\d+)?)(?=$|[\s;])", text)
    if area:
        meta["sig"] = area.group(0).strip(" ;")[4:]
    return meta


def signature_blocks(meta):
    """{"customer": {page, x, y, width, height}} from the offered copy's Comments (parse_comments), or None when it names no area: the signature
    then goes on the certificate page only."""
    sig = (meta or {}).get("sig")
    if not sig:
        return None
    page, x, y, width, height = sig.split(",")
    return {"customer": {"page": int(page), "x": float(x), "y": float(y), "width": float(width), "height": float(height)}}


def _stamp(row):
    """When a T015 document was created, as an ISO moment in IST: its CreatedDate with its CreatedTime (SAP keeps the time on the row,
    2026-12-03 check: 2026-12-01 12:03:52). A bare date becomes midnight IST, which the bell showed as 05:30 am (midnight UTC)."""
    day = _day(row.get("CreatedDate"))
    if not day:
        return None
    clock = re.match(r"^(\d{2}:\d{2}(?::\d{2})?)", str(row.get("CreatedTime") or ""))
    return f"{day}T{clock.group(1) if clock else '00:00:00'}+05:30"


def _day(value):
    text = str(value or "")[:10]
    return text if re.match(r"^\d{4}-\d{2}-\d{2}$", text) else None


def _renewal(row):
    if not row or str(row.get("State") or "").lower() != "requested":
        return {"state": "none"}
    return {"state": "requested", "requested_at": row.get("RequestedAt"), "note": row.get("Note") or None}



def _renewal_row(agreement_id):
    """The renewal request for one agreement (T048 has no customer column, so it is read by its agreement id)."""
    found = sap_loans.rows("agr_renewal", f"AgreementId eq {sap_loans.q(agreement_id)}", top=1)
    return found[0] if found else None


def _build(vendor_id):
    """{items: [...]} newest first, built from SAP (raises SapError)."""
    me = sap_loans.customer(vendor_id) or {}
    if not me.get("business_partner"):
        return {"items": []}
    mobile = (me.get("contact_no") or "").strip()
    signatory = {"name": me.get("name") or me.get("vendor_legal_name") or "", "designation": SIGNATORY_DESIGNATION, "mobile": mobile}
    items = []
    # T048 has no customer column and no property named CustomerId (SAP answered "Invalid token 'customer_id'", which made EVERY agreement
    # read fail: no Agreements page, no agreement notification). Its rows are read whole once and picked by AgreementId below.
    renewals = {r.get("AgreementId"): r for r in sap_loans.rows("agr_renewal", None, top=1000)}
    for sanction in sap_loans.rows("sanction", sap_loans.customer_filter("sanction", me)):
        where = f"CompanyCode eq {sap_loans.q(sanction['CompanyCode'])} and SrNo eq {sap_loans.q(sanction['SrNo'])}"
        by_version = {}
        for doc in sap_loans.rows("sanction_doc", where, orderby="CreatedDate asc"):
            meta = parse_comments(doc.get("Comments"))
            version = int(meta.get("version") or 1)
            slot = by_version.setdefault(version, {})
            kind = meta.get("type")
            if kind == TYPE_OFFERED:
                slot["offered"], slot["offered_meta"] = doc, meta
            elif kind == TYPE_SIGNED:
                slot["signed"], slot["signed_meta"] = doc, meta
        if not by_version:
            continue
        newest = max(by_version)
        for version, slot in by_version.items():
            offered = slot.get("offered")
            if offered is None and "signed" not in slot:
                continue
            agreement_id = f"{sanction['CompanyCode']}-{sanction['SrNo']}-{version}"
            signed = slot.get("signed")
            current = version == newest and str(sanction.get("SancStage") or "") == AGREEMENT_STAGE
            status = "signed" if signed else ("sent" if current else "superseded")
            meta = slot.get("offered_meta") or {}
            items.append({
                "agreement_id": agreement_id, "reference": sanction.get("SanctionNo") or agreement_id, "version": version, "status": status,
                "tenure": None, "issued_at": _stamp(offered or signed), "effective_date": _day(sanction.get("StartDate")),
                "end_date": _day(sanction.get("EndDate")), "issued_sha256": meta.get("sha256"), "signatory": signatory,
                "document": {"filename": (offered or {}).get("FileName"), "byte_size": (offered or {}).get("FileSize"),
                             "doc_number": (offered or {}).get("DocNumber"), "doc_version": (offered or {}).get("DocVersion") or "00"},
                "signed": None if not signed else {
                    "signed_at": _stamp(signed), "signed_sha256": (slot.get("signed_meta") or {}).get("sha256"),
                    "filename": signed.get("FileName"), "byte_size": signed.get("FileSize"), "doc_number": signed.get("DocNumber"),
                    "doc_version": signed.get("DocVersion") or "00"},
                "signature_blocks": signature_blocks(meta), "renewal": _renewal(_renewal_row(agreement_id)),
            })
    items.sort(key=lambda item: str(item.get("issued_at") or ""), reverse=True)
    return {"items": items, "hold_released_until": None}


def listing(vendor_id, fresh=False):
    """{items, hold_released_until} for this customer (raises sap_client.SapError)."""
    if not fresh:
        hit = sap_core.cache_get(_key(vendor_id))
        if isinstance(hit, dict) and isinstance(hit.get("items"), list):
            return hit
    body = _build(vendor_id)
    sap_core.cache_put(_key(vendor_id), "AGREEMENT", body, CACHE_SECONDS)
    return body


def forget(vendor_id):
    """Drop the customer's cached listing (signing, an event)."""
    sap_core.cache_drop(_key(vendor_id))


def items(vendor_id, fresh=False):
    return [item for item in listing(vendor_id, fresh).get("items", []) if isinstance(item, dict)]


def items_or_none(vendor_id):
    """items() for decorative readers: None when SAP cannot be read (logged)."""
    try:
        return items(vendor_id)
    except sap_client.SapError as err:
        log.warning("Agreements unavailable for customer %s: %s", vendor_id, err.code)
        return None


def when(value):
    """An ISO timestamp / date as an aware datetime (UTC), or None."""
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    # SAP's long timestamp (DEC 21 in T033/T034: YYYYMMDDhhmmss plus fractions, UTC), e.g. 20261207084603.4200000.
    if re.fullmatch(r"\d{14}(\.\d+)?", text):
        try:
            return datetime.strptime(text[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        try:
            moment = datetime.combine(date.fromisoformat(text[:10]), datetime.min.time())
        except ValueError:
            return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def local(moment):
    """An aware moment as naive UTC, the way the portal's own rows are stored and sent (no zone marker). The frontend reads
    zoneless times as UTC and shows them in IST (utils/serverTime.js), so converting to IST here would shift them twice."""
    return moment.astimezone(timezone.utc).replace(tzinfo=None) if moment else None


def events(vendor_id):
    """Timeline rows {event_id, event_type: issued|signed, created_at, agreement_no, version, status, live}. [] when SAP is unreachable."""
    rows = []
    for item in items_or_none(vendor_id) or []:
        ref, version, status = item.get("reference") or item.get("agreement_id"), item.get("version"), item.get("status")
        issued_at = when(item.get("issued_at"))
        if issued_at:
            rows.append({"event_id": f"{item.get('agreement_id')}-v{version}-issued", "event_type": "issued", "created_at": issued_at,
                         "agreement_no": ref, "version": version, "status": status, "live": status == "sent"})
        signed_at = when((item.get("signed") or {}).get("signed_at"))
        if signed_at:
            rows.append({"event_id": f"{item.get('agreement_id')}-v{version}-signed", "event_type": "signed", "created_at": signed_at,
                         "agreement_no": ref, "version": version, "status": status, "live": False})
    return rows


def pending(vendor_id):
    """The newest agreement awaiting signature, or None."""
    for item in items_or_none(vendor_id) or []:
        if item.get("status") == "sent":
            return item
    return None
