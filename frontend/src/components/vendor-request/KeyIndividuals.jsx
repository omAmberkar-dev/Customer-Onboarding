import { useEffect, useRef, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import FormSection from "./FormSection";
import FieldTip from "../common/FieldTip";
import { useFlags } from "../../context/flags-context";
import { verifyIdentity } from "../../api/verification";
import usePincodeAutofill, {
  pincodeStatusHint,
} from "../../hooks/usePincodeAutofill";
import { VerifyMark } from "./VerifyControls";
import { AutoVerify } from "../../hooks/useAutoVerify";
import {
  MAX_INDIVIDUALS,
  PAN_PATTERN,
  blankPerson,
  isVerified,
  missingForPeople,
  roleOf,
} from "../../utils/keyIndividuals";

// Address in the order of the rest of the form: the lines across two columns each, then PIN code, district, city, state.
const ADDRESS = [
  ["addressLine1", "Address Line 1", true, true],
  ["addressLine2", "Address Line 2", false, true],
  ["addressLine3", "Address Line 3", false, true],
  ["pinCode", "Pin Code", true],
  ["district", "District"],
  ["city", "City", true],
  ["state", "State", true],
];

// A hover / focus tip for the fields that need a word of help (the same custom tip as the other fields of the form).
const TIPS = {
  pan: "Enter the 10-character PAN: it is verified on its own. Name and mobile number are filled in from it when available.",
  aadhaar: "Optional. The 12-digit Aadhaar number.",
  mobile: "A 10-digit Indian mobile number.",
  pinCode:
    "City, District and State are filled in from the PIN code. You can still edit them.",
};

// One field in the form's own look (.vr-field: caption over the input, a red message under it).
function Field({ label, required, span2, error, id, tooltip, children }) {
  return (
    <div className={`vr-field relative${span2 ? " vr-span-2" : ""}`}>
      <label htmlFor={id}>
        {label}
        {required && <span aria-hidden="true">*</span>}
      </label>
      <FieldTip tooltip={tooltip} />
      {children}
      {error && (
        <p id={`${id}-error`} role="alert" className="vr-field-error">
          {error}
        </p>
      )}
    </div>
  );
}

// Fills a person's City, District and State from their PIN code (only what is still empty, see usePincodeAutofill) and reports
// the lookup status. It draws nothing.
function PinAutofill({ address, onFill, onStatus }) {
  const status = usePincodeAutofill({
    pincode: String(address.pinCode ?? "").trim(),
    fields: ["city", "district", "state"],
    getCurrent: () => address,
    apply: onFill,
  });
  useEffect(() => {
    onStatus(status);
  }); // reports every render; the parent ignores repeats
  return null;
}

// The key individuals of an Organization, one card each (partners, directors, co-parceners or trustees by legal entity type).
// `people` is the form list and `onChange` replaces it; each PAN is verified here (the server proves it back with an attestation).
export default function KeyIndividuals({
  entityType,
  people,
  onChange,
  tried = false,
}) {
  const { restrict, editable } = useFlags();
  const peopleLocked = restrict && !editable?.has('keyIndividuals'); // a whole-application return opens the people too
  const role = roleOf(entityType);
  const [checking, setChecking] = useState({}); // person index -> a PAN check is running
  // The people as they are now: a check that comes back after the customer went on typing (or removed someone) must not undo that.
  const latest = useRef(people);
  useEffect(() => {
    latest.current = people;
  });
  const [notes, setNotes] = useState({});
  const [pinStatus, setPinStatus] = useState({});
  if (!role) return null;
  const missing = missingForPeople(entityType, people);

  const update = (index, patch) =>
    onChange(
      latest.current.map((person, i) =>
        i === index ? { ...person, ...patch } : person,
      ),
    );
  const setAddress = (index, key, value) =>
    update(index, {
      address: { ...latest.current[index].address, [key]: value },
    });
  const fillAddress = (index, patch) =>
    update(index, { address: { ...latest.current[index].address, ...patch } });
  const reportPin = (index, status) =>
    setPinStatus((current) =>
      current[index] === status ? current : { ...current, [index]: status },
    );
  const setPan = (index, value) => {
    setNotes((current) => ({ ...current, [index]: "" }));
    update(index, {
      pan: value
        .toUpperCase()
        .replace(/[^A-Z0-9]/g, "")
        .slice(0, 10),
    });
  };
  // A PAN is verified on its own once it is complete (see <AutoVerify> below); a refused one stays refused until it is edited.
  const verify = async (index) => {
    const pan = latest.current[index].pan.trim().toUpperCase();
    const done = (patch) =>
      latest.current[index]?.pan.trim().toUpperCase() === pan && patch();
    setChecking((current) => ({ ...current, [index]: true }));
    setNotes((current) => ({ ...current, [index]: "" }));
    try {
      const result = await verifyIdentity("PAN", pan, {
        field_key: `keyIndividual${index + 1}`,
      });
      if (result.verified && result.attestation) {
        const prefill = result.prefill || {};
        done(() => {
          const person = latest.current[index];
          update(index, {
            verifiedPan: pan,
            attestation: result.attestation,
            name: person.name || prefill.name || "",
            mobile:
              person.mobile ||
              String(prefill.mobile || "")
                .replace(/\D/g, "")
                .slice(-10),
          });
        });
      } else {
        done(() =>
          setNotes((current) => ({
            ...current,
            [index]: result.message || "The PAN could not be verified.",
          })),
        );
      }
    } catch (err) {
      done(() =>
        setNotes((current) => ({
          ...current,
          [index]: err.message || "Verification is unavailable right now.",
        })),
      );
    } finally {
      setChecking((current) => ({ ...current, [index]: false }));
    }
  };

  return (
    <FormSection
      id="key-individuals"
      title={role.plural}
      description={`Add each ${role.singular.toLowerCase()} of the ${String(entityType).toLowerCase()} and its PAN is verified. Up to ${MAX_INDIVIDUALS}.`}
    >
      {/* LAS's Required Changes never name a partner / director: in a returned application they stay as submitted. */}
      <fieldset disabled={peopleLocked} className="vr-people">
        {people.map((person, index) => {
          const verified = isVerified(person);
          const pan = person.pan.trim().toUpperCase();
          const canVerify =
            PAN_PATTERN.test(pan) &&
            !verified &&
            !checking[index] &&
            !notes[index];
          const title = `${role.singular} ${index + 1}`;
          return (
            <section key={index} aria-label={title} className="vr-person">
              <div className="vr-person-head">
                <h3>{title}</h3>
                <button
                  type="button"
                  onClick={() => onChange(people.filter((_, i) => i !== index))}
                  aria-label={`Remove ${title}`}
                  className="vr-remove-btn"
                >
                  <Trash2 size={14} aria-hidden="true" /> Remove
                </button>
              </div>
              <AutoVerify
                valueKey={`${index}:${pan}`}
                ready={canVerify}
                run={() => verify(index)}
              />
              <PinAutofill
                address={person.address}
                onFill={(patch) => fillAddress(index, patch)}
                onStatus={(status) => reportPin(index, status)}
              />
              <div className="vr-grid">
                <Field
                  label="PAN"
                  required
                  span2
                  error={notes[index]}
                  id={`ki-${index}-pan`}
                  tooltip={TIPS.pan}
                >
                  <div
                    className={
                      verified || checking[index] ? "has-vmark" : undefined
                    }
                  >
                    <input
                      id={`ki-${index}-pan`}
                      aria-label={`${title} PAN`}
                      className="app-field"
                      value={person.pan}
                      onChange={(event) => setPan(index, event.target.value)}
                      placeholder="ABCDE1234F"
                      maxLength={10}
                    />
                    <VerifyMark
                      state={
                        verified
                          ? "verified"
                          : checking[index]
                            ? "busy"
                            : undefined
                      }
                    />
                  </div>
                </Field>
                <Field
                  label="Aadhaar Number"
                  id={`ki-${index}-aadhaar`}
                  tooltip={TIPS.aadhaar}
                >
                  <input
                    id={`ki-${index}-aadhaar`}
                    aria-label={`${title} Aadhaar`}
                    className="app-field"
                    value={person.aadhaar}
                    onChange={(event) =>
                      update(index, { aadhaar: event.target.value })
                    }
                    placeholder="2345 6789 0123"
                    maxLength={14}
                  />
                </Field>
                <Field
                  label="Mobile Number"
                  required
                  id={`ki-${index}-mobile`}
                  tooltip={TIPS.mobile}
                >
                  <div className="vr-input-row">
                    <span className="app-field vr-code">+91</span>
                    <input
                      id={`ki-${index}-mobile`}
                      aria-label={`${title} Mobile`}
                      className="app-field"
                      inputMode="numeric"
                      value={person.mobile}
                      onChange={(event) =>
                        update(index, {
                          mobile: event.target.value
                            .replace(/\D/g, "")
                            .slice(0, 10),
                        })
                      }
                      maxLength={10}
                    />
                  </div>
                </Field>
                <Field label="Name" required span2 id={`ki-${index}-name`}>
                  <input
                    id={`ki-${index}-name`}
                    aria-label={`${title} Name`}
                    className="app-field"
                    value={person.name}
                    onChange={(event) =>
                      update(index, { name: event.target.value })
                    }
                  />
                </Field>
                {ADDRESS.map(([key, label, required, span2]) => (
                  <Field
                    key={key}
                    label={label}
                    required={required}
                    span2={span2}
                    id={`ki-${index}-${key}`}
                    tooltip={TIPS[key]}
                    error={
                      key === "pinCode"
                        ? pincodeStatusHint[pinStatus[index]]
                        : undefined
                    }
                  >
                    <input
                      id={`ki-${index}-${key}`}
                      aria-label={`${title} ${label}`}
                      className="app-field"
                      inputMode={key === "pinCode" ? "numeric" : undefined}
                      value={person.address[key]}
                      onChange={(event) =>
                        setAddress(
                          index,
                          key,
                          key === "pinCode"
                            ? event.target.value.replace(/\D/g, "").slice(0, 6)
                            : event.target.value,
                        )
                      }
                    />
                  </Field>
                ))}
              </div>
            </section>
          );
        })}
        <button
          type="button"
          onClick={() => onChange([...people, blankPerson()])}
          disabled={people.length >= MAX_INDIVIDUALS}
          className="vr-add-btn"
        >
          <Plus size={14} aria-hidden="true" /> Add {role.singular}
        </button>
        {tried && missing.length > 0 && (
          <div
            role="alert"
            className="rounded-md border border-red-200 bg-red-50 p-2 text-xs font-medium text-red-700"
          >
            <p className="font-bold">
              Complete the {role.plural.toLowerCase()} to continue:
            </p>
            <ul className="ml-4 list-disc">
              {missing.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}
      </fieldset>
    </FormSection>
  );
}
