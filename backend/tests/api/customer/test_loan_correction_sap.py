"""A returned loan application is corrected on the portal's own loan request (T050), then the round is resubmitted (portal/api/customer/loan_applications.py)."""
import pytest

from portal.api.customer import loan_applications as la
from portal.integrations import sap_client


@pytest.fixture
def sap(monkeypatch):
    s = type("S", (), {})()
    s.query, s.patch, s.origin_rows = [], [], [{"@odata.etag": 'W/"4"', "company_code": "1000", "sr_no": "00000012"}]

    def query(service, entity, **kwargs):
        s.query.append((service, entity, kwargs))
        return s.origin_rows, None

    def request(service, method, path="", **kwargs):
        s.patch.append((service, method, path, kwargs))
        return {}, None

    monkeypatch.setattr(sap_client, "query", query)
    monkeypatch.setattr(sap_client, "request", request)
    return s


def test_the_correction_patches_t050_with_the_etag_just_read_and_never_t001(sap):
    la.write_correction("1000", "00000012", {"requestedAmount": "2500000.00", "startDate": "2026-12-15", "penalInterest": "12", "remarks": "ok"})
    service, entity, kwargs = sap.query[0]
    assert (service, entity, kwargs["binding"]) == ("zfs_sd_lasreq", "LasLoanOrigin", "zfs_sb_lasreq_o4")
    assert kwargs["filter"] == "company_code eq '1000' and sr_no eq '00000012'"
    _, method, path, call = sap.patch[0]
    assert (method, path) == ("PATCH", "LasLoanOrigin(company_code='1000',sr_no='00000012')") and call["etag"] == 'W/"4"'
    assert call["json"] == {"requested_amount": "2500000.00", "start_date_cust": "2026-12-15", "penal_interest_cust": "12", "remarks": "ok"}
    assert all(entity != "LasSanction" for _, entity, _ in sap.query)


def test_nothing_changed_means_no_call(sap):
    la.write_correction("1000", "00000012", {})
    assert sap.query == [] and sap.patch == []


def test_an_application_without_a_t050_row_is_not_found_and_nothing_is_written(sap):
    sap.origin_rows = []
    with pytest.raises(sap_client.SapError) as caught:
        la.write_correction("1000", "00000012", {"remarks": "x"})
    assert caught.value.code == "NOT_FOUND" and sap.patch == []


# ---- creation: T001 first, then T050 + T051 under the same key ------------------------------------------------------------------------

DATA = {"startDate": "2999-01-31", "sanctionAmount": "2000000", "penalInterest": "12", "remarks": "hello",
        "lines": [{"productType": "ST", "securityId": "INE001A01036", "quantity": 10}, {"productType": "MF", "securityId": "INF209K01YY7", "quantity": "2.5"}]}


@pytest.fixture
def create(monkeypatch):
    from portal.services import customer_readiness, sap_loans
    c = type("C", (), {})()
    c.posts, c.rows_by_key, c.fail_on = [], {}, None
    c.existing = []
    customer = {"vendor_id": "CR1", "business_partner": "BP1", "vendor_legal_name": "Acme", "vendor_type": "Organization"}
    monkeypatch.setattr(customer_readiness, "guard", lambda *a, **k: None)
    monkeypatch.setattr(sap_loans, "customer", lambda vendor_id: customer)
    monkeypatch.setattr(la, "_own_rows", lambda cust: c.existing)
    monkeypatch.setattr(la, "_company_code", lambda cust, existing: "1000")
    monkeypatch.setattr(la, "_audit", lambda *a, **k: None)

    def post(key, body):
        c.posts.append((key, body))
        if c.fail_on == key:
            raise sap_client.SapError("SAP_UNREACHABLE", "x", 503, "down")
        return {"CompanyCode": "1000", "SrNo": "00000042", "Status": "01"} if key == "sanction" else {}

    def rows(key, flt=None, **kwargs):
        return c.rows_by_key.get(key, [])

    monkeypatch.setattr(sap_loans, "post", post)
    monkeypatch.setattr(sap_loans, "rows", rows)
    return c


def test_a_new_application_writes_t001_then_t050_then_each_line_under_the_same_key(create):
    body, status = la.create_application("CR1", DATA)
    assert status == 201
    assert [key for key, _ in create.posts] == ["sanction", "origin", "origin_line", "origin_line"]
    _, head = create.posts[1]
    assert (head["CompanyCode"], head["SrNo"], head["CustomerId"]) == ("1000", "00000042", "CR1")
    assert head["RequestedAmount"] == "2000000.00" and head["StartDateCust"] == "2999-01-31" and head["PenalInterestCust"] == "12" and head["Remarks"] == "hello"
    assert [(b["LineNo"], b["ProductType"], b["SecurityId"], b["Quantity"], b["SrNo"]) for _, b in create.posts[2:]] == [
        ("001", "ST", "INE001A01036", "10", "00000042"), ("002", "MF", "INF209K01YY7", "2.5", "00000042")]


def test_a_failed_origin_write_keeps_t001_and_tells_the_customer_to_try_again(create):
    create.fail_on = "origin"
    body, status = la.create_application("CR1", DATA)
    assert status == 502 and "try again" in body["error"]
    assert [key for key, _ in create.posts] == ["sanction", "origin"]      # T001 is never deleted, no lines were attempted


def test_a_pending_application_without_an_origin_is_completed_from_t001_on_the_next_try(create):
    row = {"CompanyCode": "1000", "SrNo": "00000042", "Status": "01", "RequestedAmount": "2000000.00", "StartDate": "2999-01-31",
           "PenalInterest": "12", "Remark": "hello", "ProposalDate": "2026-11-27"}
    create.existing = [row]
    create.rows_by_key = {"sanction_line": [{"ProductType": "ST", "Security": "INE001A01036", "Quantity": "10"}]}
    body, status = la.create_application("CR1", DATA)
    assert status == 409                                                 # still one pending application
    assert [key for key, _ in create.posts] == ["origin", "origin_line"]  # but its origin has now been written, from T001/T003
    assert create.posts[0][1]["SrNo"] == "00000042" and create.posts[1][1]["SecurityId"] == "INE001A01036"


def test_a_pending_application_that_already_has_an_origin_is_left_alone(create):
    create.existing = [{"CompanyCode": "1000", "SrNo": "00000042", "Status": "01"}]
    create.rows_by_key = {"origin": [{"company_code": "1000"}]}
    body, status = la.create_application("CR1", DATA)
    assert status == 409 and create.posts == []
