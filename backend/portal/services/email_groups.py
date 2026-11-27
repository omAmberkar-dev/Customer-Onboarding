"""E-mail groups and event recipients from SAP: T036 (group), T037 (member), T038 (event recipient), service zfs_sd_lascore (SAP-SCHEMA-PLAN §4.7).

Replaces the enterprise database's `email_groups`, `email_group_members`, `notification_events` and `notification_event_recipients`. The groups
are maintained in SM30 on the SAP side; the portal only reads them, and falls back to the address the caller names when SAP has none (or
cannot be read): an e-mail to the team must never be lost because a lookup failed.
"""
import logging

from portal.integrations import sap_client

log = logging.getLogger(__name__)

# ---- SAP names -------------------------------------------------------------------------------------------------------------------
# PROVISIONAL (contract proposed to LASCC-Re-Architecture, 2026-11-26): snake_case guesses from SAP-SCHEMA-PLAN §4.7. Not yet checked
# against the generated $metadata. Change the names HERE only; every query below goes through these constants.
SERVICE = "zfs_sd_lascore"                    # verified
BINDING = "zfs_sb_lascore_o4"                 # verified (SAP, 2026-11-27)
GROUPS = "LasEmailGroup"                      # verified, T036
MEMBERS = "LasEmailGroupMember"               # verified, T037
RECIPIENTS = "LasEventRecipient"              # verified, T038 (properties still provisional)

# portal key -> SAP property, per entity set
P_GROUP = {"group_code": "group_code", "is_active": "is_active"}                                     # PROVISIONAL
P_MEMBER = {"group_code": "group_code", "email": "email", "is_active": "is_active"}                  # PROVISIONAL
P_RECIPIENT = {"event_code": "event_code", "group_code": "group_code", "is_active": "is_active"}     # PROVISIONAL

ACTIVE = "X"  # ABAP boolean value (a domain value, not a name)


def _lit(value):
    return sap_client.odata_string(value)


def _eq(names, key, value):
    """`<SAP property> eq '<value>'` for one portal key."""
    return f"{names[key]} eq {_lit(value)}"


def _emails(rows):
    addresses = (str(row.get(P_MEMBER["email"]) or "").strip().lower() for row in rows)
    return sorted({address for address in addresses if address})


def _members(group_code):
    rows, _ = sap_client.query(SERVICE, MEMBERS, binding=BINDING, top=200,
                               filter=f"{_eq(P_MEMBER, 'group_code', group_code)} and {_eq(P_MEMBER, 'is_active', ACTIVE)}")
    return rows


def group_emails(group_code, fallback):
    """The active members' addresses of one group (SUPPORT, MAKER, CHECKER ...), else [fallback]. A group that is switched off has none."""
    try:
        groups, _ = sap_client.query(SERVICE, GROUPS, binding=BINDING, top=1,
                                     filter=f"{_eq(P_GROUP, 'group_code', group_code)} and {_eq(P_GROUP, 'is_active', ACTIVE)}")
        emails = _emails(_members(group_code)) if groups else []
    except sap_client.SapError as err:
        log.warning("EMAIL_GROUP_UNREADABLE %s: %s", group_code, err.code)
        emails = []
    return emails or [fallback]


def event_emails(event_code, fallback):
    """The addresses that get the e-mail of one event: the active members of every active group the event is linked to, else [fallback]."""
    try:
        links, _ = sap_client.query(SERVICE, RECIPIENTS, binding=BINDING, top=50,
                                    filter=f"{_eq(P_RECIPIENT, 'event_code', event_code)} and {_eq(P_RECIPIENT, 'is_active', ACTIVE)}")
        found = set()
        for link in links:
            found.update(group_emails(link.get(P_RECIPIENT["group_code"]), ""))
        emails = sorted(address for address in found if address)
    except sap_client.SapError as err:
        log.warning("EVENT_RECIPIENTS_UNREADABLE %s: %s", event_code, err.code)
        emails = []
    return emails or ([fallback] if fallback else [])
