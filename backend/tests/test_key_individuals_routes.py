"""Draft and submit with key individuals through the real endpoints (the lifecycle's throwaway database)."""
import pytest

from conftest import patch_app  # noqa: F401
from portal.services import key_individuals as ki
from test_application_lifecycle import life, submit  # noqa: F401 - `life` is the fixture

@pytest.fixture(autouse=True)
def no_birth_date_column(monkeypatch):
    patch_app(monkeypatch, "_birth_date_columns", ())


def signed_in(life, email="ki@example.test"):
    vid = life.signup(email)
    return vid, life.login(email)


PAN = "ABCPD1234E"
ADDRESS = {"addressLine1": "1 Road", "city": "Pune", "state": "Maharashtra", "pinCode": "411001"}


def person(**extra):
    return {"pan": PAN, "name": "Asha Rao", "mobile": "+919876543210", "address": ADDRESS, **extra}


def test_a_verified_person_saved_in_the_draft_lets_the_submit_through(life):
    _, headers = signed_in(life)
    proof = ki.issue_attestation(ki.CHECK_PAN, PAN, "verified", "keyIndividual1")
    r = life.client.put("/vendors/me/draft", headers=headers, json={"legal_entity_type": "HUF", "keyIndividuals": [person(attestation=proof)]})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["keyIndividuals"][0]["panVerified"] is True
    # the submit carries the list again (with and without the proof)
    r = submit(life, headers, legal_entity_type="HUF", keyIndividuals=[person()])  # a reload: no proof, the same PAN already verified
    assert r.status_code == 200, r.get_json()


def test_the_attestation_for_a_changed_pan_does_not_count(life):
    _, headers = signed_in(life)
    proof = ki.issue_attestation(ki.CHECK_PAN, "ABCPD1234F", "verified", "keyIndividual1")
    r = submit(life, headers, legal_entity_type="HUF", keyIndividuals=[person(attestation=proof)])
    assert r.status_code == 400 and "PAN is not verified" in r.get_json()["error"]


def test_without_a_proof_the_pan_is_not_verified(life):
    _, headers = signed_in(life)
    r = submit(life, headers, legal_entity_type="HUF", keyIndividuals=[person()])
    assert r.status_code == 400 and "PAN is not verified" in r.get_json()["error"]


def test_switching_the_type_away_and_back_in_a_draft_keeps_the_people_and_their_verification(life):
    _, headers = signed_in(life)
    proof = ki.issue_attestation(ki.CHECK_PAN, PAN, "verified", "keyIndividual1")
    put = lambda body: life.client.put("/vendors/me/draft", headers=headers, json=body)  # noqa: E731
    assert put({"legal_entity_type": "HUF", "keyIndividuals": [person(attestation=proof)]}).status_code == 200
    assert put({"legal_entity_type": "", "keyIndividuals": []}).status_code == 200            # a slip: another type, no people
    back = put({"legal_entity_type": "HUF"}).get_json()
    assert back["keyIndividuals"][0]["panVerified"] is True
    assert submit(life, headers, legal_entity_type="HUF", keyIndividuals=[person()]).status_code == 200
