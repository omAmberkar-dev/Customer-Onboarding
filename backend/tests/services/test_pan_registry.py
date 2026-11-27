"""A PAN already held by another customer in SAP stops the onboarding (pan_registry, reading T009 through sap_customers). SAP is mocked.

Safe over fast: when SAP cannot be asked the PAN is neither taken nor free (PanCheckUnavailable)."""
import pytest

from portal.integrations import sap_client
from portal.services import pan_registry, sap_customers


def test_a_pan_held_by_another_customer_is_taken(monkeypatch):
    asked = []
    monkeypatch.setattr(sap_customers, "pan_taken", lambda pan, exclude_request_id=None: asked.append((pan, exclude_request_id)) or True)
    assert pan_registry.taken("abcde1234f", "CR00000002") is True
    assert asked == [("abcde1234f", "CR00000002")]


def test_a_free_pan_is_not_taken(monkeypatch):
    monkeypatch.setattr(sap_customers, "pan_taken", lambda pan, exclude_request_id=None: False)
    assert pan_registry.taken("ABCDE1234F") is False


def test_sap_not_answering_is_unavailable_never_free(monkeypatch):
    def down(pan, exclude_request_id=None):
        raise sap_client.SapError("SAP_UNREACHABLE", "We couldn't reach our system just now.", 503, "ConnectionError: down")

    monkeypatch.setattr(sap_customers, "pan_taken", down)
    with pytest.raises(pan_registry.PanCheckUnavailable):
        pan_registry.taken("ABCDE1234F")


@pytest.mark.parametrize("value, enabled", [(None, True), ("on", True), ("off", False), ("0", False), ("No", False)])
def test_the_switch_is_on_unless_turned_off(monkeypatch, value, enabled):
    if value is None:
        monkeypatch.delenv("VENDOR_PAN_SAP_CHECK", raising=False)
    else:
        monkeypatch.setenv("VENDOR_PAN_SAP_CHECK", value)
    assert pan_registry.sap_check_enabled() is enabled
