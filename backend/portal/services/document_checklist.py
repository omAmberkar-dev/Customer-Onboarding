"""The required documents of a customer, grouped by who they are about (2026-11-24; key individuals feature guide, A7, B5, B6 and the appendix).

`checklist(...)` is a pure function of the customer, its key individuals and the files on record; the requirements themselves are configuration
(document_requirements.json), not code. Every document has a holder: "" (the customer itself, banking and tax, and every file that predates
holders), "signatory", or "ki:<PAN>" (one key individual). A document is its type and its holder together, so one PAN card never satisfies
two people. The groups, in display order: the entity's own, one per key individual, the authorised signatory (an individual or sole
proprietor is their own signatory: one kit, id "individual", holder ""), banking and tax, and the field investigation report, which the bank's
visit produces and which therefore never holds the customer's submit back.

Counting: a file counts toward a group only if its holder is one the group accepts. An un-held file ("") counts toward every entity-level group
that lists its type (so one GST certificate answers both the proprietorship's registrations and the tax list), and toward the signatory's kit
only when no entity-level group lists that type (so a legacy Aadhaar fills the kit, while the company's own PAN card stays the company's).
The same holds for "" and "signatory": one slot."""
import json
import re
from pathlib import Path

from portal.services import key_individuals

CONFIG = json.loads((Path(__file__).with_name("document_requirements.json")).read_text(encoding="utf-8"))
TYPE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
HOLDER_RE = re.compile(r"^(signatory|ki:[A-Z]{5}[0-9]{4}[A-Z])?$")
BASE, KEY_INDIVIDUALS, SIGNATORY, BANKING, FIELD_INVESTIGATION = "base", "keyIndividuals", "signatory", "banking", "fieldInvestigation"
SIGNATORY_HOLDERS = ("", "signatory")
NOT_MAPPED = "The legal entity type is not set or not mapped, so only the authorised signatory's identity documents are listed here."


def label_of(doc_type):
    return CONFIG["types"].get(doc_type, {}).get("label") or doc_type.replace("_", " ").capitalize()


def hint_of(doc_type):
    return CONFIG["types"].get(doc_type, {}).get("hint", "")


def known_types():
    return list(CONFIG["types"])


def max_files(doc_type):
    return int(CONFIG["types"].get(doc_type, {}).get("max_files", 1))


def _conditions(vendor):
    # An Organization always gives its GSTIN, so its GST certificate is always asked for (2026-11-25), even before the number is typed.
    organization = str(vendor.get("vendor_type") or "").strip() == "Organization"
    return {"registered": bool(str(vendor.get("registration_number") or "").strip()), "gst": organization or bool(str(vendor.get("gstin") or "").strip())}


def _items(raw, conditions):
    out = []
    for item in raw:
        entry = item if isinstance(item, dict) else {"type": item}
        if entry.get("when") and not conditions.get(entry["when"]):
            continue
        out.append({"type": entry["type"], "label": entry.get("label") or label_of(entry["type"]), "hint": entry.get("hint") or hint_of(entry["type"])})
    return out


def _kit(group_id, kind, title, holder):
    kit = CONFIG["identity_kit"]
    attributes = [{"id": a["id"], "label": a["label"], "options": list(a["options"])} for a in kit["attributes"]]
    types = [kit["mandatory"], *[t for a in attributes for t in a["options"] if t != kit["mandatory"]]]
    return {"id": group_id, "kind": kind, "title": title, "holder": holder, "mode": "coverage", "mandatory": kit["mandatory"],
            "attributes": attributes, "types": list(dict.fromkeys(types))}


def _items_group(group_id, kind, title, items, note=""):
    return {"id": group_id, "kind": kind, "title": title, "holder": "", "mode": "all", "items": items, "types": [i["type"] for i in items], "note": note}


def groups_for(vendor, people):
    """The groups of this customer in display order, each with what it accepts. Also returns whether the entity type is mapped."""
    conditions = _conditions(vendor)
    is_individual = str(vendor.get("vendor_type") or "").strip() == "Individual"
    entity = "" if is_individual else key_individuals.entity_type_of(vendor.get("legal_entity_type"))
    role = key_individuals.role_of(entity)
    groups = []
    spec = CONFIG["entity_documents"].get(entity)
    if spec and "anyOf" in spec:
        items = _items(spec["anyOf"], conditions)
        groups.append({"id": "entity", "kind": BASE, "title": spec["title"], "holder": "", "mode": "anyOf", "need": int(spec["need"]),
                       "items": items, "types": [i["type"] for i in items], "note": spec.get("note", ""), "optional": bool(spec.get("optional"))})
    elif spec:
        groups.append(_items_group("entity", BASE, spec["title"], _items(spec["items"], conditions), spec.get("note", "")))
        groups[-1]["optional"] = bool(spec.get("optional"))
    if role:
        for n, person in enumerate(people or [], start=1):
            pan = str(person.get("pan") or "").strip().upper()
            if pan:
                groups.append(_kit(f"ki:{pan}", KEY_INDIVIDUALS, f"{role[0]} {n} KYC", f"ki:{pan}"))
    if is_individual or entity == "Sole proprietorship":
        groups.append(_kit("individual", SIGNATORY, "Identity Documents", ""))
    # No "Authorised Signatory KYC" group for other customers (human, 2026-11-24): their key individuals each have their own KYC.
    banking = CONFIG["banking"]
    groups.append(_items_group("banking", BANKING, banking["title"], _items(banking["items"], conditions)))
    # No "Field Investigation" group either (human, 2026-11-24): the bank's own report is not asked for here.
    return groups, bool(spec) or is_individual


def _holder(value):
    """A holder as the checklist compares it. SAP stores a key individual's holder as "KI:<PAN>" (the upper-case prefix), the checklist names it
    "ki:<PAN>": the prefix's case never makes a file a different person's, so both are read as "ki:<PAN>"."""
    text = str(value or "").strip()
    return "ki:" + text[3:].strip().upper() if text[:3].lower() == "ki:" else text


def accepts(group, holder, doc_type, entity_level_types):
    """Whether a file (its holder, its type) counts toward the group."""
    if doc_type not in group["types"]:
        return False
    if group["kind"] == KEY_INDIVIDUALS:
        return _holder(holder) == _holder(group["holder"])
    if group["kind"] == SIGNATORY:
        # an un-held file reaches the kit only when no entity-level group lists the type (the company's PAN card stays the company's)
        return holder == "signatory" or (holder == "" and (group["id"] == "individual" or doc_type not in entity_level_types))
    return holder == ""


def _present(documents):
    """{(holder, type)} of the files on record, with holder "" for the files that predate holders."""
    return {(_holder(d.get("holder")), d.get("type")) for d in documents or [] if d.get("type")}


def _evaluate(group, present, entity_level_types):
    have = {t for t in group["types"] if any(accepts(group, h, t, entity_level_types) for (h, ty) in present if ty == t)}
    slots, satisfied = [], True
    title = group["title"]
    if group["mode"] == "coverage":
        mandatory = group["mandatory"]
        group["mandatoryPresent"] = mandatory in have
        if mandatory not in have:
            satisfied = False
            slots.append({"type": mandatory, "label": label_of(mandatory), "options": [mandatory]})
        for attribute in group["attributes"]:
            by = next((o for o in attribute["options"] if o in have), None)
            attribute["satisfiedBy"] = by
            if not by:
                satisfied = False
                names = ", ".join(label_of(o) for o in attribute["options"])
                slots.append({"attribute": attribute["id"], "label": f"{attribute['label']} ({names})", "options": list(attribute["options"])})
    else:
        for item in group["items"]:
            item["present"] = item["type"] in have
        if group["mode"] == "anyOf":
            got = sum(1 for item in group["items"] if item["present"])
            if got < group["need"]:
                satisfied = False
                names = ", ".join(i["label"] for i in group["items"] if not i["present"])
                slots.append({"label": f"Any {group['need'] - got} more of: {names}", "options": [i["type"] for i in group["items"] if not i["present"]]})
        else:
            for item in group["items"]:
                if not item["present"]:
                    satisfied = False
                    slots.append({"type": item["type"], "label": item["label"], "options": [item["type"]]})
    group["satisfied"] = satisfied
    return [{"groupId": group["id"], "holder": group["holder"], "kind": group["kind"], "groupTitle": title,
             **({"type": s["type"]} if "type" in s else {"type": None}), **({"attribute": s["attribute"]} if "attribute" in s else {}),
             "label": s["label"], "options": s["options"], "status": "Missing", "optional": bool(group.get("optional"))} for s in slots]


def checklist(vendor, people, documents):
    """The checklist (B5): {groups, typeGroups, missing, missingSlots, unapproved, types, labels, satisfied, role, notes}.
    `satisfied` leaves out the field investigation report (the bank's own step). `unapproved` is always empty here: the portal does not
    know which files LAS's maker has approved, so a held file is "Pending review"."""
    groups, mapped = groups_for(vendor, people)
    entity_level_types = {t for g in groups if g["kind"] in (BASE, BANKING, FIELD_INVESTIGATION) for t in g["types"]}
    present = _present(documents)
    slots = []
    for group in groups:
        slots.extend(_evaluate(group, present, entity_level_types))
    per_person = {KEY_INDIVIDUALS, SIGNATORY}
    kinds = {g["id"]: g["kind"] for g in groups}
    missing = [(f"{s['groupTitle']}: {s['label']}" if kinds[s["groupId"]] in per_person else s["label"]) for s in slots]
    type_groups = [{"id": g["id"], "kind": g["kind"], "title": g["title"], "holder": g["holder"], "types": list(g["types"])} for g in groups]
    types = list(dict.fromkeys([*[t for g in groups for t in g["types"]], "other"]))
    role = key_individuals.role_of(vendor.get("legal_entity_type")) if str(vendor.get("vendor_type") or "").strip() != "Individual" else None
    return {
        "groups": groups, "typeGroups": type_groups, "missing": missing, "missingSlots": slots, "unapproved": [], "types": types,
        "labels": {t: label_of(t) for t in types},
        "satisfied": all(g["satisfied"] for g in groups if g["kind"] != FIELD_INVESTIGATION),
        "role": {"singular": role[0], "plural": role[1]} if role else None,
        "notes": [] if mapped else [NOT_MAPPED],
    }


def submit_missing(result):
    """What the customer cannot submit without: every missing sentence except the field investigation report, which the bank produces."""
    stop = {s["groupId"] for s in result["missingSlots"] if s["kind"] == FIELD_INVESTIGATION}
    return [m for m, s in zip(result["missing"], result["missingSlots"]) if s["groupId"] not in stop]


def holder_error(result, doc_type, holder):
    """"Invalid document holder" when a holder is named that no group has, or whose group does not take the type; otherwise None. An empty holder is
    always the customer's own (older clients and the other portal's uploads behave as before)."""
    holder = str(holder or "")
    if holder == "":
        return None
    if not HOLDER_RE.match(holder) or len(holder) > 20:
        return "Invalid document holder"
    ok = any(g["holder"] == holder and doc_type in g["types"] for g in result["typeGroups"])
    return None if ok else "Invalid document holder"
