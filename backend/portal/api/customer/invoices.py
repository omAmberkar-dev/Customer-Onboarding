"""The customer's own invoices: OCR upload, return reasons, replacement (with preview) and the list.

Moved out of app.py (2026-11-17 restructure); behaviour unchanged."""
import logging
import hashlib
import uuid
from datetime import date, datetime

import requests
from flask import Blueprint, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.core import auth
from portal.core.db import error_response, get_connection
from portal.services import agreement_hold
from portal.api.customer import invoice_versions
from portal.integrations import shared_services
from portal.services.vendors import INVOICE_JSON_FIELDS, INVOICE_OCR_API_URL, LINE_ITEM_JSON_FIELDS, MAKER_VENDOR_ID, _clean_tax_id, _date_value, _datetime_value, _decimal_value, _generate_invoice_reference, _json_value, _normalized_invoice_number, _serialize_row

log = logging.getLogger(__name__)
bp = Blueprint("invoices", __name__)


def _extract_invoice_from_ocr(invoice_file, file_bytes, vendor_id):
    """Send the file to the shared OCR service and turn its answer into database values.

    Shared by POST /invoices/ocr (insert) and POST /invoices/<id>/replace (overwrite).
    Returns (parsed, None) on success, or (None, (json_body, http_status)) when OCR fails so
    the caller can return that error unchanged. `parsed` holds: file_id, invoice_values (the
    invoices columns), tax_rows and line_rows (tuples WITHOUT the leading invoice_id, see
    _insert_invoice_children), invoice_number and ocr_data.
    """
    file_id = f"invoice-{uuid.uuid4().hex}"
    file_sha256 = hashlib.sha256(file_bytes).hexdigest()

    try:
        ocr_response = requests.post(
            INVOICE_OCR_API_URL,
            files={
                "invoices": (
                    invoice_file.filename,
                    file_bytes,
                    invoice_file.mimetype or "application/octet-stream",
                )
            },
            data={"file_ids": file_id},
            timeout=180,
        )
        ocr_response.raise_for_status()
        ocr_data = ocr_response.json()
    except requests.RequestException as err:
        details = None
        if getattr(err, "response", None) is not None:
            try:
                details = err.response.json()
            except ValueError:
                details = err.response.text[:1000]
        return None, ({"error": "Invoice OCR request failed", "details": details}, 502)
    except ValueError:
        return None, ({"error": "Invoice OCR service returned invalid JSON"}, 502)

    if not isinstance(ocr_data, dict):
        return None, ({"error": "Invoice OCR service returned an invalid response"}, 502)

    results = ocr_data.get("results") or []
    result = results[0] if results and isinstance(results[0], dict) else {}
    parsed_invoices = ocr_data.get("invoices") or []
    invoice_data = result.get("invoice") or (
        parsed_invoices[0]
        if parsed_invoices and isinstance(parsed_invoices[0], dict)
        else {}
    )
    saved_files = ocr_data.get("saved_files") or []
    file_data = result.get("file") or (
        saved_files[0]
        if saved_files and isinstance(saved_files[0], dict)
        else {}
    )
    duplicate_data = (
        result.get("duplicate_check")
        or invoice_data.get("duplicate_check")
        or {}
    )
    vendor_gstin = (
        result.get("gstin_verify") or invoice_data.get("gstin_verify") or {}
    )
    customer_gstin = (
        result.get("customer_gstin_verify")
        or invoice_data.get("customer_gstin_verify")
        or {}
    )
    vendor_gstin_details = vendor_gstin.get("data") or {}
    customer_gstin_details = customer_gstin.get("data") or {}

    invoice_number = invoice_data.get("invoice_number") or invoice_data.get("invoice_id")
    blob_path = file_data.get("blob_path")
    blob_name = file_data.get("blob_name")
    invoice_values = {
        "vendor_id": vendor_id,
        "file_id": file_id,
        "original_file_name": file_data.get("original_name") or invoice_file.filename,
        "saved_file_name": blob_name,
        "saved_file_path": blob_path,
        "file_size_bytes": file_data.get("size") or len(file_bytes),
        "mime_type": file_data.get("mime_type") or invoice_file.mimetype,
        "file_sha256": file_sha256,
        "cached_at": _datetime_value(file_data.get("cached_at")),
        "invoice_number": invoice_number,
        "normalized_invoice_number": _normalized_invoice_number(invoice_number),
        "invoice_date": _date_value(invoice_data.get("invoice_date")),
        "due_date": _date_value(invoice_data.get("due_date")),
        "service_start_date": _date_value(invoice_data.get("service_start_date")),
        "service_end_date": _date_value(invoice_data.get("service_end_date")),
        "purchase_order": invoice_data.get("purchase_order"),
        "payment_term": invoice_data.get("payment_term"),
        "currency": invoice_data.get("currency"),
        "subtotal": _decimal_value(invoice_data.get("sub_total")),
        "taxable_total": _decimal_value(invoice_data.get("taxable_total")),
        "total_tax": _decimal_value(invoice_data.get("total_tax")),
        "total_amount": _decimal_value(
            invoice_data.get("total_amount") or invoice_data.get("invoice_total")
        ),
        "vendor_name": invoice_data.get("vendor_name"),
        "extracted_vendor_name": invoice_data.get("extracted_vendor_name"),
        "vendor_tax_id": _clean_tax_id(invoice_data.get("vendor_tax_id")),
        "vendor_address": invoice_data.get("vendor_address"),
        "vendor_address_recipient": invoice_data.get("vendor_address_recipient"),
        "customer_id": invoice_data.get("customer_id"),
        "customer_name": invoice_data.get("customer_name"),
        "customer_tax_id": _clean_tax_id(invoice_data.get("customer_tax_id")),
        "billing_address": invoice_data.get("billing_address"),
        "billing_address_recipient": invoice_data.get("billing_address_recipient"),
        "shipping_address": invoice_data.get("shipping_address"),
        "shipping_address_recipient": invoice_data.get("shipping_address_recipient"),
        "confidence": _decimal_value(invoice_data.get("confidence")),
        "vendor_gstin_verified": vendor_gstin.get("valid"),
        "vendor_gstin_status": vendor_gstin_details.get("status"),
        "vendor_gstin_trade_name": vendor_gstin_details.get("tradeName"),
        "vendor_gstin_legal_name": vendor_gstin_details.get("legalName"),
        "vendor_gstin_data": _json_value(vendor_gstin) if vendor_gstin else None,
        "customer_gstin_verified": customer_gstin.get("valid"),
        "customer_gstin_status": customer_gstin_details.get("status"),
        "customer_gstin_trade_name": customer_gstin_details.get("tradeName"),
        "customer_gstin_legal_name": customer_gstin_details.get("legalName"),
        "customer_gstin_data": _json_value(customer_gstin) if customer_gstin else None,
        "source_channel": duplicate_data.get("source_channel"),
        "pipeline_phase": duplicate_data.get("pipeline_phase"),
        "pipeline_version": duplicate_data.get("pipeline_version"),
        "duplicate_status": duplicate_data.get("duplicate_status"),
        "duplicate_decision": duplicate_data.get("duplicate_decision"),
        "duplicate_score": _decimal_value(duplicate_data.get("duplicate_score")),
        "duplicate_risk_level": duplicate_data.get("duplicate_risk_level"),
        "recommended_action": duplicate_data.get("recommended_action"),
        "duplicate_evaluated_at": _datetime_value(duplicate_data.get("evaluated_at")),
        "block_id": duplicate_data.get("block_id"),
        "matched_invoice_ids": _json_value(duplicate_data.get("matched_invoice_ids", [])),
        "duplicate_reasons": _json_value(duplicate_data.get("duplicate_reasons", [])),
        "score_breakdown": _json_value(duplicate_data.get("score_breakdown", [])),
        "duplicate_check_data": _json_value(duplicate_data) if duplicate_data else None,
        "raw_response": _json_value(ocr_data),
        "status": "pending",
        "blob_url": blob_path,
        "blob_name": blob_name,
    }

    tax_rows = [
        (
            tax.get("tax_type") or tax.get("tax_desc"),
            tax.get("tax_description") or tax.get("tax_desc"),
            _decimal_value(tax.get("rate")),
            _decimal_value(tax.get("amount")),
        )
        for tax in invoice_data.get("tax_details") or []
    ]

    line_rows = []
    normalized_items = invoice_data.get("line_items") or []
    source_items = invoice_data.get("items") or []
    line_items = normalized_items or source_items
    for index, line_item in enumerate(line_items, start=1):
        source_item = source_items[index - 1] if index <= len(source_items) else {}
        combined_item = {**source_item, **line_item}
        raw_tax = combined_item.get("tax")
        tax_amount = (
            _decimal_value(raw_tax.get("amount"))
            if isinstance(raw_tax, dict)
            else _decimal_value(raw_tax)
        )
        extracted_tax_text = (
            _json_value(raw_tax) if isinstance(raw_tax, (dict, list)) else raw_tax
        )
        line_rows.append(
            (
                index,
                combined_item.get("product_code"),
                combined_item.get("description"),
                _date_value(combined_item.get("date")),
                _decimal_value(combined_item.get("quantity")),
                combined_item.get("unit"),
                _decimal_value(combined_item.get("unit_price")),
                _decimal_value(
                    combined_item.get("taxable_amount") or combined_item.get("amount")
                ),
                tax_amount,
                _decimal_value(
                    combined_item.get("total_amount") or combined_item.get("amount")
                ),
                extracted_tax_text,
                _json_value(combined_item),
            )
        )

    return {
        "file_id": file_id,
        "invoice_values": invoice_values,
        "tax_rows": tax_rows,
        "line_rows": line_rows,
        "invoice_number": invoice_number,
        "ocr_data": ocr_data,
    }, None


def _insert_invoice_children(cursor, invoice_id, tax_rows, line_rows):
    for tax_row in tax_rows:
        cursor.execute(
            "INSERT INTO invoice_tax_details "
            "(invoice_id, tax_type, tax_description, tax_rate, tax_amount) "
            "VALUES (%s, %s, %s, %s, %s)",
            (invoice_id, *tax_row),
        )
    for line_row in line_rows:
        cursor.execute(
            "INSERT INTO invoice_line_items "
            "(invoice_id, line_number, product_code, description, item_date, "
            "quantity, unit, unit_price, taxable_amount, tax_amount, "
            "total_amount, extracted_tax_text, raw_item_data) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (invoice_id, *line_row),
        )


@bp.post("/invoices/ocr")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def upload_invoice_for_ocr():
    vendor_id = request.form.get("vendor_id", "").strip()
    invoice_file = request.files.get("invoices")

    if not vendor_id:
        return jsonify({"error": "vendor_id is required"}), 400
    if invoice_file is None or not invoice_file.filename:
        return jsonify({"error": "invoices file is required"}), 400

    # Reject an invalid vendor before uploading the file to the OCR service.
    validation_conn = None
    validation_cursor = None
    try:
        validation_conn = get_connection()
        validation_cursor = validation_conn.cursor(dictionary=True)
        validation_cursor.execute(
            "SELECT vendor_id, email, vendor_legal_name, msme_status, udyam_number FROM vendor "
            "WHERE vendor_id = %s LIMIT 1",
            (vendor_id,),
        )
        vendor_row = validation_cursor.fetchone()
        if vendor_row is None:
            return jsonify({"error": "Customer not found"}), 404
    except MySQLError as err:
        return error_response(err)
    finally:
        if validation_cursor is not None:
            validation_cursor.close()
        if validation_conn is not None:
            validation_conn.close()

    file_bytes = invoice_file.read()
    if not file_bytes:
        return jsonify({"error": "invoices file must not be empty"}), 400

    parsed, ocr_error = _extract_invoice_from_ocr(invoice_file, file_bytes, vendor_id)
    if ocr_error is not None:
        return jsonify(ocr_error[0]), ocr_error[1]
    file_id = parsed["file_id"]
    invoice_values = parsed["invoice_values"]
    invoice_number = parsed["invoice_number"]
    ocr_data = parsed["ocr_data"]

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()

        columns = ", ".join(invoice_values)
        placeholders = ", ".join(["%s"] * len(invoice_values))
        cursor.execute(
            f"INSERT INTO invoices ({columns}) VALUES ({placeholders})",
            list(invoice_values.values()),
        )
        database_invoice_id = cursor.lastrowid
        # System-generated reference, same format the enterprise app uses: INV<YYMMDD><7-digit invoice id>.
        cursor.execute(
            "UPDATE invoices SET inv_ref_gen = %s WHERE id = %s",
            (_generate_invoice_reference(database_invoice_id), database_invoice_id),
        )
        _insert_invoice_children(
            cursor, database_invoice_id, parsed["tax_rows"], parsed["line_rows"]
        )
        conn.commit()
    except (MySQLError, TypeError, ValueError) as err:
        if conn is not None:
            conn.rollback()
        return jsonify({"error": f"Unable to save OCR response: {err}"}), 500
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    if vendor_row.get("email"):
        shared_services._send_invoice_emails(
            vendor_row.get("vendor_legal_name"),
            vendor_row["email"],
            invoice_number or invoice_file.filename,
            invoice_values["total_amount"],
            invoice_values["currency"],
            vendor=vendor_row,
            invoice_date=invoice_values.get("invoice_date"),
        )

    return jsonify(
        {
            "message": "Invoice processed and saved successfully",
            "invoice_id": database_invoice_id,
            "file_id": file_id,
            "ocr_response": ocr_data,
        }
    ), 201


# MySQL errors meaning "the new return/replace tables or columns are not there yet".
_MISSING_SCHEMA_ERRNOS = (1146, 1054)  # ER_NO_SUCH_TABLE, ER_BAD_FIELD_ERROR


def _owned_invoice_id(cursor, invoice_id):
    """The invoice row id if this vendor uploaded it (invoices.vendor_id is the numeric id stored as text)."""
    cursor.execute(
        "SELECT id FROM invoices WHERE id = %s AND vendor_id = %s LIMIT 1",
        (invoice_id, str(g.vendor["vendor_id"])),
    )
    return cursor.fetchone()


def _vendor_return_payload(cursor, invoice_id):
    """Latest open return-to-vendor, else latest rejection, else None, shaped for the vendor.

    Internal wording (items with internal_only = 1) and who returned it never leave this function.
    """
    columns = "return_id, outcome, returned_at, overall_remark"
    cursor.execute(
        f"SELECT {columns} FROM invoice_return WHERE invoice_id = %s AND outcome = 'returned' "
        "AND returned_to = 'vendor' AND resolved_at IS NULL "
        "ORDER BY returned_at DESC, return_id DESC LIMIT 1",
        (invoice_id,),
    )
    header = cursor.fetchone()
    if header is None:
        cursor.execute(
            f"SELECT {columns} FROM invoice_return WHERE invoice_id = %s AND outcome = 'rejected' "
            "ORDER BY returned_at DESC, return_id DESC LIMIT 1",
            (invoice_id,),
        )
        header = cursor.fetchone()
    if header is None:
        return None

    cursor.execute(
        "SELECT item_id, field_key, field_label, reason_label, internal_only, remark, fixed_at "
        "FROM invoice_return_item WHERE return_id = %s ORDER BY item_id",
        (header["return_id"],),
    )
    all_items = cursor.fetchall()
    items = [
        {
            "item_id": row["item_id"],
            "field_key": row["field_key"],
            "field_label": row["field_label"],
            "reason_label": row["reason_label"],
            "remark": row["remark"],
            "fixed": row["fixed_at"] is not None,
        }
        for row in all_items
        if not row["internal_only"]
    ]
    if all_items and not items:
        items = [
            {
                "item_id": 0,
                "field_key": "file",
                "field_label": "Invoice",
                "reason_label": "Our team needs a corrected invoice",
                "remark": None,
                "fixed": False,
            }
        ]
    returned_at = header["returned_at"]
    return {
        "return_id": header["return_id"],
        "outcome": header["outcome"],
        "returned_at": returned_at.isoformat() if isinstance(returned_at, (datetime, date)) else returned_at,
        "overall_remark": header["overall_remark"],
        "items": items,
    }


@bp.get("/invoices/<int:invoice_id>/return-reasons")
@auth.vendor_required(auth.STAGE_ACTIVE)
def get_invoice_return_reasons(invoice_id):
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        if _owned_invoice_id(cursor, invoice_id) is None:
            return jsonify({"error": "Invoice not found"}), 404
        try:
            payload = _vendor_return_payload(cursor, invoice_id)
        except MySQLError as err:
            # The invoice_return tables are created separately by the DBA; until then there is nothing to show.
            if getattr(err, "errno", None) not in _MISSING_SCHEMA_ERRNOS:
                raise
            payload = None
    except MySQLError as err:
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()
    return jsonify(payload), 200


@bp.post("/invoices/<int:invoice_id>/replace")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def replace_invoice(invoice_id):
    invoice_file = request.files.get("invoices")
    if invoice_file is None or not invoice_file.filename:
        return jsonify({"error": "invoices file is required"}), 400
    file_bytes = invoice_file.read()
    if not file_bytes:
        return jsonify({"error": "invoices file must not be empty"}), 400

    vendor_id = str(g.vendor["vendor_id"])
    vendor_email = g.vendor.get("email")

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        if _owned_invoice_id(cursor, invoice_id) is None:
            return jsonify({"error": "Invoice not found"}), 404
        cursor.execute("SELECT status FROM invoices WHERE id = %s", (invoice_id,))
        current = cursor.fetchone() or {}
        if current.get("status") != "Returned to Vendor":
            return jsonify(
                {"error": "This invoice has not been returned to you, so it cannot be replaced."}
            ), 409
        cursor.execute(
            "SELECT vendor_legal_name, msme_status, udyam_number FROM vendor WHERE vendor_id = %s LIMIT 1", (vendor_id,)
        )
        vendor_row = cursor.fetchone() or {}
        vendor_name = vendor_row.get("vendor_legal_name")
    except MySQLError as err:
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    parsed, ocr_error = _extract_invoice_from_ocr(invoice_file, file_bytes, vendor_id)
    if ocr_error is not None:
        return jsonify(ocr_error[0]), ocr_error[1]
    invoice_values = parsed["invoice_values"]

    # id, vendor_id, inv_ref_gen and created_at are never written; the row keeps its identity.
    updates = {k: v for k, v in invoice_values.items() if k not in ("vendor_id", "status")}
    set_clause = ", ".join(f"{column} = %s" for column in updates)

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        # The invoice as it is now is kept as an earlier version first, in this same transaction: an invoice is never replaced
        # without its history. Nothing here (or anywhere) deletes the old file from storage.
        try:
            invoice_versions.snapshot_before_replace(cursor, invoice_id, vendor_email, "vendor")
        except Exception:  # noqa: BLE001 - any failure must stop the replace
            conn.rollback()
            log.exception("Could not save the history of invoice %s before replacing it", invoice_id)
            return jsonify({"error": "Unable to save the invoice history, so the invoice was not replaced."}), 500
        # Back to the start of the approval chain (the maker's queue) whoever returned it, with the G/L account and tax code
        # cleared for the maker to assign again; it then goes to the checker and, if needed, the authorizer as usual.
        cursor.execute(
            f"UPDATE invoices SET {set_clause}, gl_account = NULL, tax_code = NULL, "
            "status = 'Pending Approval', replaced_at = NOW(), "
            "submission_round = submission_round + 1 "
            "WHERE id = %s AND vendor_id = %s AND status = 'Returned to Vendor'",
            [*updates.values(), invoice_id, vendor_id],
        )
        if cursor.rowcount == 0:
            # The invoice changed state while the OCR ran.
            conn.rollback()
            return jsonify(
                {"error": "This invoice has not been returned to you, so it cannot be replaced."}
            ), 409
        cursor.execute("DELETE FROM invoice_tax_details WHERE invoice_id = %s", (invoice_id,))
        cursor.execute("DELETE FROM invoice_line_items WHERE invoice_id = %s", (invoice_id,))
        _insert_invoice_children(cursor, invoice_id, parsed["tax_rows"], parsed["line_rows"])
        cursor.execute(
            "UPDATE invoice_return_item i JOIN invoice_return r ON r.return_id = i.return_id "
            "SET i.fixed_at = NOW() "
            "WHERE r.invoice_id = %s AND r.returned_to = 'vendor' AND r.resolved_at IS NULL "
            "AND i.fixed_at IS NULL",
            (invoice_id,),
        )
        cursor.execute(
            "UPDATE invoice_return SET resolved_at = NOW() "
            "WHERE invoice_id = %s AND returned_to = 'vendor' AND resolved_at IS NULL",
            (invoice_id,),
        )
        conn.commit()
    except (MySQLError, TypeError, ValueError) as err:
        if conn is not None:
            conn.rollback()
        return jsonify({"error": f"Unable to save OCR response: {err}"}), 500
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    if vendor_email:
        shared_services._send_invoice_emails(
            vendor_name,
            vendor_email,
            parsed["invoice_number"] or invoice_file.filename,
            invoice_values["total_amount"],
            invoice_values["currency"],
            vendor=vendor_row,
            invoice_date=invoice_values.get("invoice_date"),
        )

    return jsonify(
        {
            "message": "Invoice replaced and sent for review again",
            "invoice_id": invoice_id,
            "file_id": parsed["file_id"],
            "ocr_response": parsed["ocr_data"],
        }
    ), 200


# The columns of an invoice the details view shows. The preview of a new file returns just these, in the shape GET /invoices uses.
_PREVIEW_INVOICE_COLUMNS = (
    "invoice_number", "invoice_date", "due_date", "payment_term", "purchase_order", "currency",
    "subtotal", "taxable_total", "total_tax", "total_amount",
    "vendor_name", "extracted_vendor_name", "vendor_tax_id", "vendor_address",
    "customer_name", "customer_tax_id", "billing_address", "shipping_address",
    "vendor_gstin_verified", "customer_gstin_verified",
)
_PREVIEW_TAX_COLUMNS = ("tax_type", "tax_description", "tax_rate", "tax_amount")
_PREVIEW_LINE_COLUMNS = (
    "line_number", "product_code", "description", "item_date", "quantity", "unit", "unit_price",
    "taxable_amount", "tax_amount", "total_amount",
)


@bp.post("/invoices/<int:invoice_id>/replace-preview")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def preview_replacement_invoice(invoice_id):
    """Read a new file with the OCR service and return its details, so the vendor can compare them with the invoice
    being replaced before overwriting it. Nothing is saved: the invoice and its rows are untouched."""
    invoice_file = request.files.get("invoices")
    if invoice_file is None or not invoice_file.filename:
        return jsonify({"error": "invoices file is required"}), 400
    file_bytes = invoice_file.read()
    if not file_bytes:
        return jsonify({"error": "invoices file must not be empty"}), 400

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        if _owned_invoice_id(cursor, invoice_id) is None:
            return jsonify({"error": "Invoice not found"}), 404
        cursor.execute("SELECT status FROM invoices WHERE id = %s", (invoice_id,))
        if (cursor.fetchone() or {}).get("status") != "Returned to Vendor":
            return jsonify({"error": "This invoice has not been returned to you, so it cannot be replaced."}), 409
    except MySQLError as err:
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    parsed, ocr_error = _extract_invoice_from_ocr(invoice_file, file_bytes, str(g.vendor["vendor_id"]))
    if ocr_error is not None:
        return jsonify(ocr_error[0]), ocr_error[1]

    invoice = _serialize_row({column: parsed["invoice_values"].get(column) for column in _PREVIEW_INVOICE_COLUMNS})
    invoice["tax_details"] = [_serialize_row(dict(zip(_PREVIEW_TAX_COLUMNS, row))) for row in parsed["tax_rows"]]
    invoice["line_items"] = [_serialize_row(dict(zip(_PREVIEW_LINE_COLUMNS, row))) for row in parsed["line_rows"]]
    return jsonify({"invoice": invoice}), 200


def _vendor_invoice_ids(cursor, vendor_id):
    """The ids of the vendor's invoices, ascending: those it uploaded itself, plus those its Relationship Manager
    uploaded for it. `cursor` is a dictionary cursor.

    A Relationship Manager's upload is stored with vendor_id = 'maker' and no customer of its own: the invoice's GSTIN
    (vendor_tax_id) is the only link. It belongs to this vendor only when that GSTIN is this vendor's and no other active
    account has it too; when several do, whose invoice it is cannot be told, so none of them sees it (rather than all).
    """
    cursor.execute(
        "SELECT gstin FROM vendor WHERE vendor_id = %s LIMIT 1",
        (vendor_id,),
    )
    vendor_row = cursor.fetchone()
    vendor_gstin = ((vendor_row or {}).get("gstin") or "").strip().upper()
    shared = False
    if vendor_gstin:
        cursor.execute(
            "SELECT COUNT(*) AS n FROM vendor WHERE UPPER(TRIM(gstin)) = %s AND vendor_id <> %s "
            "AND LOWER(TRIM(status)) = 'active'",
            (vendor_gstin, vendor_id),
        )
        shared = int((cursor.fetchone() or {}).get("n") or 0) > 0
        if shared:
            log.info("INVOICE_RM_UPLOADS_WITHHELD vendor=%s: its GSTIN is shared with another active account", vendor_id)
    if vendor_gstin and not shared:
        cursor.execute(
            "SELECT id FROM invoices WHERE vendor_id = %s "
            "OR (vendor_id = %s AND UPPER(TRIM(vendor_tax_id)) = %s)",
            (vendor_id, MAKER_VENDOR_ID, vendor_gstin),
        )
    else:
        cursor.execute("SELECT id FROM invoices WHERE vendor_id = %s", (vendor_id,))
    # Only the ids are filtered and sorted in SQL: sorting whole rows (they carry the large OCR
    # response) made MySQL fail with "Out of sort memory". The rows are fetched by primary key.
    return sorted(row["id"] for row in cursor.fetchall())


@bp.get("/invoices")
@auth.vendor_required(auth.STAGE_ACTIVE)
def get_invoices():
    vendor_id = request.args.get("vendor_id")
    if not vendor_id:
        return jsonify({"error": "vendor_id is required"}), 400

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        matching_ids = _vendor_invoice_ids(cursor, vendor_id)
        invoices = []
        for start in range(0, len(matching_ids), 200):
            chunk = matching_ids[start:start + 200]
            cursor.execute(
                f"SELECT * FROM invoices WHERE id IN ({', '.join(['%s'] * len(chunk))})",
                chunk,
            )
            invoices.extend(cursor.fetchall())
        invoices.sort(key=lambda invoice: invoice["id"])

        if not invoices:
            return jsonify([]), 200

        invoice_ids = [invoice["id"] for invoice in invoices]
        placeholders = ", ".join(["%s"] * len(invoice_ids))

        cursor.execute(
            f"SELECT * FROM invoice_tax_details WHERE invoice_id IN ({placeholders}) "
            "ORDER BY id",
            invoice_ids,
        )
        tax_details_by_invoice = {}
        for row in cursor.fetchall():
            tax_details_by_invoice.setdefault(row["invoice_id"], []).append(
                _serialize_row(row, INVOICE_JSON_FIELDS)
            )

        cursor.execute(
            f"SELECT * FROM invoice_line_items WHERE invoice_id IN ({placeholders}) "
            "ORDER BY invoice_id, line_number",
            invoice_ids,
        )
        line_items_by_invoice = {}
        for row in cursor.fetchall():
            line_items_by_invoice.setdefault(row["invoice_id"], []).append(
                _serialize_row(row, LINE_ITEM_JSON_FIELDS)
            )

        result = []
        for invoice in invoices:
            serialized_invoice = _serialize_row(invoice, INVOICE_JSON_FIELDS)
            serialized_invoice["uploaded_by_type"] = (
                "maker" if invoice["vendor_id"] == MAKER_VENDOR_ID else "vendor"
            )
            # 0 until the submission_round column exists (invoice table change for return/replace).
            serialized_invoice["submission_round"] = int(serialized_invoice.get("submission_round") or 0)
            serialized_invoice["tax_details"] = tax_details_by_invoice.get(invoice["id"], [])
            serialized_invoice["line_items"] = line_items_by_invoice.get(invoice["id"], [])
            result.append(serialized_invoice)
    except MySQLError as err:
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    return jsonify(result), 200
