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
    # Decimals are JSON numbers: SAP refuses them as strings (CX_SXML_PARSE_ERROR, 2026-12-01).
    assert head["RequestedAmount"] == 2000000.0 and head["StartDateCust"] == "2999-01-31" and head["PenalInterestCust"] == 12.0 and head["Remarks"] == "hello"
    assert [(b["LineNo"], b["ProductType"], b["SecurityId"], b["Quantity"], b["SrNo"]) for _, b in create.posts[2:]] == [
        ("001", "ST", "INE001A01036", 10.0, "00000042"), ("002", "MF", "INF209K01YY7", 2.5, "00000042")]
    sanction = create.posts[0][1]
    assert sanction["RequestedAmount"] == 2000000.0 and all(isinstance(l["Quantity"], float) for l in sanction["_Collateral"])


def test_a_failed_origin_write_keeps_t001_and_tells_the_customer_to_try_again(create):
    create.fail_on = "origin"
    body, status = la.create_application("CR1", DATA)
    assert status == 502 and "try again" in body["error"]
    assert [key for key, _ in create.posts] == ["sanction", "origin"]      # T001 is never deleted, no lines were attempted


def test_a_pending_application_without_an_origin_is_completed_from_t001_on_the_next_try(create):
    row = {"CompanyCode": "1000", "SrNo": "00000007", "Status": "01", "RequestedAmount": "2000000.00", "StartDate": "2999-01-31",
           "PenalInterest": "12", "Remark": "hello", "ProposalDate": "2026-11-27"}
    create.existing = [row]
    create.rows_by_key = {"sanction_line": [{"ProductType": "ST", "Security": "INE001A01036", "Quantity": "10"}]}
    body, status = la.create_application("CR1", DATA)
    assert status == 201                                                 # a pending application does not stop a new one
    # the pending one's origin is completed from T001/T003 first, then the new application is written
    assert [key for key, _ in create.posts] == ["origin", "origin_line", "sanction", "origin", "origin_line", "origin_line"]
    assert create.posts[0][1]["SrNo"] == "00000007" and create.posts[1][1]["SecurityId"] == "INE001A01036"
    assert create.posts[3][1]["SrNo"] == "00000042"


def test_a_pending_application_that_already_has_an_origin_is_left_alone_and_a_new_one_is_written(create):
    create.existing = [{"CompanyCode": "1000", "SrNo": "00000007", "Status": "01"}]
    create.rows_by_key = {"origin": [{"company_code": "1000"}], "origin_line": [{"line_no": "001"}]}
    body, status = la.create_application("CR1", DATA)
    assert status == 201 and [key for key, _ in create.posts] == ["sanction", "origin", "origin_line", "origin_line"]


def test_a_pending_application_with_an_origin_header_but_no_lines_gets_only_its_lines(create):
    create.existing = [{"CompanyCode": "1000", "SrNo": "00000007", "Status": "01", "RequestedAmount": "2000000.00", "StartDate": "2999-01-31",
                        "PenalInterest": "12", "ProposalDate": "2026-11-27"}]
    create.rows_by_key = {"origin": [{"company_code": "1000"}], "sanction_line": [{"Security": "INE001A01036", "Quantity": "10"}]}
    body, status = la.create_application("CR1", DATA)
    assert status == 201
    assert [key for key, _ in create.posts][:2] == ["origin_line", "sanction"]    # the pending header is not written twice
    line = create.posts[0][1]
    assert line["SrNo"] == "00000007" and line["SecurityId"] == "INE001A01036" and line["Quantity"] == 10.0 and "ProductType" not in line


def test_a_failed_repair_of_a_pending_application_does_not_stop_a_new_one(create, monkeypatch):
    create.existing = [{"CompanyCode": "1000", "SrNo": "00000007", "Status": "01"}]

    def broken(customer, row):
        raise sap_client.SapError("SAP_UNREACHABLE", "x", 503, "down")

    monkeypatch.setattr(la, "repair_origin", broken)
    body, status = la.create_application("CR1", DATA)
    assert status == 201 and create.posts[0][0] == "sanction"


def test_the_currency_is_the_customers_own_from_the_customer_master():
    values = la.validate(DATA)
    me = {"vendor_id": "CR1", "business_partner": "BP1", "vendor_type": "Organization", "currency": " usd "}
    assert la.sap_body(me, values, "1000")["Currency"] == "USD"
    assert la.origin_rows(me, values, "1000", "00000042")[0]["Currency"] == "USD"
    assert la.sap_body({**me, "currency": None}, values, "1000")["Currency"] == "INR"     # a record with no currency keeps INR


def test_a_collateral_line_with_a_value_carries_the_currency():
    data = {**DATA, "lines": [{"productType": "ST", "securityId": "INE001A01036", "quantity": 10, "collateralValue": 1653.5, "ltvPercent": 50},
                              {"productType": "MF", "securityId": "INF209K01YY7", "quantity": "2.5"}]}
    me = {"vendor_id": "CR1", "business_partner": "BP1", "vendor_type": "Organization", "currency": "USD"}
    with_value, without = la.sap_body(me, la.validate(data), "1000")["_Collateral"]
    assert with_value["CollateralValue"] == 1653.5 and with_value["Currency"] == "USD"
    assert "CollateralValue" not in without and "Currency" not in without


def test_the_maximum_loan_is_sent_per_line_and_in_total_so_the_maker_can_send_it_on():
    """10000300 reached SAP with MaxLoanAmount 0 (header and line): the portal never sent it. 100 x 1655 at 50% = 82750 per line (SAP's own
    figures on 10000299 / 10000271, whose maker completed them); the header holds the totals."""
    data = {"startDate": "2026-12-01", "sanctionAmount": "82,750", "penalInterest": "18",
            "lines": [{"productType": "ST", "securityId": "400119", "quantity": "100", "collateralValue": "1655", "ltvPercent": "50"},
                      {"productType": "ST", "securityId": "400120", "quantity": "10", "collateralValue": "200.55", "ltvPercent": "40"}]}
    me = {"vendor_id": "CR1", "business_partner": "BP1", "vendor_type": "Organization", "currency": "INR"}
    body = la.sap_body(me, la.validate(data), "9990")
    first, second = body["_Collateral"]
    assert (first["Quantity"], first["CollateralValue"], first["LtvPct"], first["MaxLoanAmount"], first["Currency"]) == (100.0, 1655.0, 50.0, 82750.0, "INR")
    assert second["MaxLoanAmount"] == 802.2
    assert (body["MaxLoanAmount"], body["CollateralValue"], body["LtvPct"]) == (83552.2, 167505.5, 49.88)
    assert body["MaxLoanAmount"] >= body["RequestedAmount"]
    one = la.sap_body(me, la.validate({**data, "lines": data["lines"][:1]}), "9990")
    assert (one["MaxLoanAmount"], one["CollateralValue"], one["LtvPct"]) == (82750.0, 165500.0, 50.0)   # exactly what SAP holds on 10000299
    unpriced = la.sap_body(me, la.validate({**data, "lines": [{"productType": "ST", "securityId": "400119", "quantity": "100"}]}), "9990")
    assert "MaxLoanAmount" not in unpriced["_Collateral"][0] and unpriced["MaxLoanAmount"] == 0   # no price or LTV: nothing invented, LAS sends 0


def test_the_end_date_defaults_to_36_months_from_the_start_date():
    from datetime import date
    assert la.default_end_date(date(2026, 12, 1)) == date(2029, 11, 30)      # SAP: 9990-10000299 starts 2026-12-01, ends 2029-11-30
    assert la.default_end_date(date(2026, 11, 23)) == date(2029, 11, 22)
    assert la.default_end_date(date(2026, 2, 28)) == date(2029, 2, 27)
    assert la.default_end_date(date(2024, 2, 29)) == date(2027, 2, 27)       # no 29 Feb in 2027: the last day of February, less a day
    assert la.default_end_date(date(2026, 1, 31)) == date(2029, 1, 30)
    me = {"vendor_id": "CR1", "business_partner": "BP1", "vendor_type": "Organization", "currency": "INR"}
    body = la.sap_body(me, la.validate({**DATA, "startDate": "2026-12-01"}), "9990")
    assert (body["StartDate"], body["EndDate"]) == ("2026-12-01", "2029-11-30")


def test_the_t001_body_has_the_shape_lasms_create_sends():
    """Mirrors LAS's buildLasSanctionPayload: ALPHA partner, header collateral fields always present, no Remark."""
    data = {**DATA, "startDate": "2026-12-01", "sanctionAmount": "1000"}
    me = {"vendor_id": "CR1", "business_partner": "700000046", "vendor_type": "Organization", "currency": "INR"}
    body = la.sap_body(me, la.validate(data), "9990")
    assert body["CustomerCode"] == "0700000046"
    assert {"CollateralType", "Security", "Quantity", "CollateralValue", "LtvPct", "MaxLoanAmount", "SanctionNo"} <= set(body)
    assert "Remark" not in body


def test_the_purpose_is_read_from_t050_then_t001(monkeypatch):
    """The purpose shown on the application: the portal's loan request (T050 Remarks) first, T001's Remark only when T050 has none."""
    row = {"CompanyCode": "9990", "SrNo": "0000000007", "Remark": "Rejected: short of collateral"}
    monkeypatch.setattr(la.sap_loans, "rows", lambda entity, flt, top=None: [{"Remarks": "Working capital"}] if entity == "origin" else [])
    assert la._purpose(row) == "Working capital"
    monkeypatch.setattr(la.sap_loans, "rows", lambda entity, flt, top=None: [{"Remarks": "  "}] if entity == "origin" else [])
    assert la._purpose(row) == "Rejected: short of collateral"
