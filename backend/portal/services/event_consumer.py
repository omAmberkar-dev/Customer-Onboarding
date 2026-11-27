"""The portal's consumer of the events SAP is the bus for (SAP-SCHEMA-PLAN §17.4): no HTTP between LAS Central and Customer Central.

LAS Central's actions write event rows in SAP (T030, TargetApp 'PORTAL'). This module polls them (sap_core.poll: SeqNo gt LastSeqNo - 50, repeats
dropped by SourceKey, the cursor in T089 moved only after a batch is handled, so delivery is at least once) and, for each one, does the ONLY thing
the portal needs to do: forget what it cached for that customer (T088 rows), so the next read comes straight from SAP. It never copies data.
Handlers are idempotent: dropping a cache row twice is the same as once.

Who sends the customer's e-mails after cutover is LAS Central, not this module.

Run one poll on demand, or keep polling:
    python -m portal.services.event_consumer             one poll, prints how many events were handled
    python -m portal.services.event_consumer --every 20  poll every 20 seconds until stopped

Event type names and the payload keys are PROVISIONAL (contract proposed to LASCC-Re-Architecture, 2026-11-26).
"""
import json
import logging
import sys
import time

from portal.services import sap_core

log = logging.getLogger(__name__)

# What each event invalidates, as T088 key prefixes ("<prefix>:<customer id>"). WS is the customer's workspace snapshot.
CACHE_PREFIXES = {
    "return.created": ("WS", "READINESS"), "return.withdrawn": ("WS", "READINESS"),
    "customer.approved": ("WS", "READINESS"), "customer.rejected": ("WS",),
    "agreement.sent": ("AGR", "WS"),
    "change_request.forwarded": ("WS",), "change_request.returned": ("WS",), "change_request.rejected": ("WS",), "change_request.applied": ("WS", "READINESS"),
    "document_change.forwarded": ("WS",), "document_change.returned": ("WS",), "document_change.rejected": ("WS",), "document_change.applied": ("WS",),
    "communication.created": ("WS", "BELL"),
    "refund.approved": ("WS", "BELL"), "closure.declined": ("WS",), "closure.initiated": ("WS",),
    "drawdown.returned": ("WS",), "drawdown.rejected": ("WS",), "drawdown.approved": ("WS",),
    "loan_application.returned": ("WS",), "loan_application.rejected": ("WS",), "loan_application.approved": ("WS",),
    "details_request.applied": ("WS", "READINESS"), "details_request.rejected": ("WS", "READINESS"),
}


# The event row's SAP property names come from sap_core.P_EVENT (the T030 names); nothing here spells them out.
E = sap_core.P_EVENT


def customer_of(event):
    """The customer an event is about: the payload's CustomerId, else the object key of a CUSTOMER event; None when it names none."""
    try:
        payload = json.loads(event.get(E["payload_json"]) or "{}")
    except ValueError:
        payload = {}
    customer = (payload.get("CustomerId") or payload.get("customer_id")) if isinstance(payload, dict) else None
    if not customer and event.get(E["obj_type"]) == "CUSTOMER":
        customer = event.get(E["obj_key"])
    return str(customer) if customer else None


def handle(event):
    """Forget the cache rows an event makes stale. Unknown event types are ignored (the cursor still moves past them)."""
    event_type = event.get(E["event_type"])
    prefixes = CACHE_PREFIXES.get(event_type)
    if prefixes is None:
        log.info("EVENT_IGNORED type=%s source=%s", event_type, event.get(E["source_key"]))
        return
    customer = customer_of(event)
    if customer is None:
        log.warning("EVENT_WITHOUT_CUSTOMER type=%s source=%s", event_type, event.get(E["source_key"]))
        return
    for prefix in prefixes:
        sap_core.cache_drop(f"{prefix}:{customer}")
    log.info("EVENT_HANDLED type=%s customer=%s source=%s", event_type, customer, event.get(E["source_key"]))


def run_once():
    """One poll: how many events were handled. Raises sap_client.SapError when SAP cannot be asked (the cursor has not moved)."""
    return sap_core.poll(handle)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    every = int(argv[argv.index("--every") + 1]) if "--every" in argv else 0
    while True:
        print(f"{run_once()} event(s) handled")
        if not every:
            return 0
        time.sleep(every)


if __name__ == "__main__":
    sys.exit(main())
