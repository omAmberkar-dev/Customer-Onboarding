"""T046 document change requests: the SAP names, and the one question the customer's own document list needs to ask (which files are staged
for a request, not live documents). Service zfs_sd_lasonb (verified by SAP, 2026-11-27).

A file staged for a change request is an ordinary T017 row in State D (there is no State C): the T046 row points at it with
staged_doc_number. Until the request is applied, that file is not one of the customer's documents, so the customer's lists hide it.
"""
from portal.integrations import sap_client

SERVICE = "zfs_sd_lasonb"
BINDING = "zfs_sb_lasonb_o4"
ENTITY_SET = "LasDocChangeRequest"

# portal key -> SAP property, T046 (snake_case; the table has no requested_at / requested_by_user, SAP 2026-11-27)
P_DOC_CHANGE = {
    "id": "doc_change_id", "customer_id": "customer_id", "kind": "kind", "doc_type_id": "doc_type_id", "doc_type_code": "doc_type",
    "replaces_doc_number": "replaces_doc_number", "staged_doc_number": "staged_doc_number", "original_name": "original_name",
    "mime_type": "mime_type", "size_bytes": "size_bytes", "sha256": "sha256", "customer_note": "customer_note",
    "customer_reason": "customer_reason", "status": "status",
    "requested_at": "local_last_changed_at",   # the row's last change stands in for the request time
    "applied_doc_number": "applied_doc_number", "applied_at": "applied_at",
}
APPLIED = "APPLIED"


def staged_numbers(customer_id):
    """The document numbers staged for this customer's change requests that are not applied yet: set of bare numbers. Raises sap_client.SapError."""
    P = P_DOC_CHANGE
    rows, _ = sap_client.query(
        SERVICE, ENTITY_SET, binding=BINDING, top=500, select=f"{P['staged_doc_number']},{P['status']}",
        filter=f"{P['customer_id']} eq {sap_client.odata_string(customer_id)} and {P['status']} ne {sap_client.odata_string(APPLIED)}")
    return {str(row.get(P["staged_doc_number"])).strip().lstrip("0") for row in rows if row.get(P["staged_doc_number"])}
