"""The naming layer in sap_loans: the generated SAP services expose snake_case properties, the screens' code reads CamelCase (SAP, 2026-11-27)."""
import pytest

from portal.integrations import sap_client
from portal.services import sap_loans

G1 = "0a1b2c3d-1111-2222-3333-444455556666"
G2 = "ffffffff-1111-2222-3333-444455556666"


def test_expressions_become_snake_case_outside_quotes_only():
    assert sap_loans._expr("CustomerId eq 'CR1' and Status eq 'Approved'") == "customer_id eq 'CR1' and status eq 'Approved'"
    assert sap_loans._expr("CommId asc,SentAt desc") == "comm_id asc,sent_at desc"
    assert sap_loans._expr("(ClosureReqId='CL-1')") == "(closure_req_id='CL-1')"
    assert sap_loans._expr("Subject eq 'Hello World'") == "subject eq 'Hello World'"          # the value keeps its case
    assert sap_loans._expr("SentAt gt 2026-11-01T00:00:00Z") == "sent_at gt 2026-11-01T00:00:00Z"


def test_a_communication_guid_is_written_bare():
    assert sap_loans._expr(f"CommId eq '{G1}'") == f"comm_id eq {G1}"
    assert sap_loans._expr("CustomerId eq 'CR1'") == "customer_id eq 'CR1'"


def test_rows_come_back_in_the_keys_the_screens_read_and_aliases_apply():
    row = sap_loans._row_in({"@odata.etag": 'W/"1"', "closure_req_id": "CL-1", "sr_no": "00000012", "dms_doc_number": "D1",
                             "attachment_names": "a.pdf", "_lines": [{"line_no": "001"}]})
    assert row == {"@odata.etag": 'W/"1"', "ClosureReqId": "CL-1", "SrNo": "00000012", "DocNumber": "D1", "Attachment": "a.pdf",
                   "_lines": [{"LineNo": "001"}]}


def test_bodies_go_out_in_snake_case_and_composition_names_are_left_alone():
    out = sap_loans._body_out({"CompanyCode": "1000", "AsOf": "2026-11-27", "_Lines": [{"LineNo": "001", "UtrNo": "U1"}]})
    assert out == {"company_code": "1000", "as_of": "2026-11-27", "_Lines": [{"line_no": "001", "utr_no": "U1"}]}


def test_generated_services_are_converted_and_older_ones_are_not(monkeypatch):
    seen = {}

    def fake_query(service, entity, **kwargs):
        seen[service] = kwargs
        return ([{"closure_req_id": "CL-1"}] if service == "zfs_sd_lasreq" else [{"CustomerCode": "1"}]), None

    monkeypatch.setattr(sap_client, "query", fake_query)
    assert sap_loans.rows("closure_req", "CustomerId eq 'CR1'") == [{"ClosureReqId": "CL-1"}]
    assert seen["zfs_sd_lasreq"]["filter"] == "customer_id eq 'CR1'" and seen["zfs_sd_lasreq"]["binding"] == "zfs_sb_lasreq_o4"
    assert sap_loans.rows("sanction", "CustomerCode eq '1'") == [{"CustomerCode": "1"}]   # an older LAS service keeps its own names
    assert seen["zfs_sd_lassanction"]["filter"] == "CustomerCode eq '1'" and seen["zfs_sd_lassanction"]["binding"] == "zfs_sb_lassanction_o4_api"


def test_attachments_are_only_asked_for_through_the_customers_own_communications(monkeypatch):
    calls = []

    def fake_query(service, entity, **kwargs):
        calls.append((entity, kwargs["filter"]))
        if entity == "LasCommunication":
            return ([{"comm_id": G1}] if G1 in kwargs["filter"] else []), None
        return [{"comm_id": G1, "seq": "001", "file_name": "a.pdf", "dms_doc_number": "D1"}], None

    monkeypatch.setattr(sap_client, "query", fake_query)
    mine = sap_loans.comm_attachments("CR1", G1)
    assert mine[0]["DocNumber"] == "D1" and mine[0]["FileName"] == "a.pdf"
    assert calls[0] == ("LasCommunication", f"customer_id eq 'CR1' and (comm_id eq {G1})")
    calls.clear()
    assert sap_loans.comm_attachments("CR1", G2) == []              # somebody else's communication: no attachment query at all
    assert [entity for entity, _ in calls] == ["LasCommunication"]
    assert sap_loans.comm_attachments("CR1", "not-a-guid") == []   # and a malformed id never reaches SAP
