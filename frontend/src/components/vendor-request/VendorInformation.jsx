import { useEffect, useRef } from "react";
import { Lock } from "lucide-react";
import Input from "../common/Input";
import AadhaarInput from "../common/AadhaarInput";
import SelectMenu from "../common/SelectMenu";
import FormSection from "./FormSection";
import { relationshipManagers } from "../../data/mockData";
import {
  checkPanExists,
  lookupPincode,
  verifyGstin,
} from "../../api/vendorApi";
import useDuplicateCheck from "../../hooks/useDuplicateCheck";
import useAutoVerify from "../../hooks/useAutoVerify";
import YearPicker from "../common/YearPicker";
import { PIN_PATTERN } from "../../hooks/usePincodeAutofill";
import { useFlag } from "../../context/flags-context";
import { PAN_TAKEN_MESSAGE } from "../../utils/constants";
import { indianStates } from "../../data/mockData";
import {
  LEGAL_ENTITY_TYPES,
  VENDOR_TYPES,
  cinApplies,
  isIndividual,
  isOrganization,
  isoDate,
  latestBirthDate,
  panOptional,
  udyamApplies,
} from "../../data/vendorTypes";

const PAN_PATTERN = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
const GSTIN_PATTERN = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

// The date of birth's alert (LAS's birthHint): shown only when it does not match the verified Aadhaar record.
function birthHint(identity, dateOfBirth) {
  const check = identity.enabled
    ? identity.birthDateCheck(dateOfBirth)
    : "unverified";
  return check === "mismatch" ? "Must Match the Aadhaar Record." : undefined;
}

export default function VendorInformation({
  register,
  errors,
  watch,
  setValue,
  setError,
  clearErrors,
  lockedFields = [],
  disabled = false,
  gstLookup,
  setGstLookup,
  onGstLookupSuccess,
  onPanTakenChange,
  onPanCheckingChange,
  takenRef,
  identity,
}) {
  const msmeStatus = watch("msmeStatus");
  // What the customer type asks for (LAS, 2026-11-02 and 2026-11-15): an Organization its GSTIN and year of establishment and
  // no Aadhaar; an Individual its Aadhaar number and date of birth.
  const vendorType = watch("vendorType");
  const organization = isOrganization(vendorType);
  const individual = isIndividual(vendorType);
  // The MSME status alone decides between the two, for every customer type (2026-11-16): Registered asks for the Udyam number,
  // Not registered / Not applicable for the CIN; only that one is shown, and required. A field the reviewer flagged stays
  // editable whatever the status says (not required unless the status calls for it).
  const udyamRequired = udyamApplies(msmeStatus);
  const cinRequired = cinApplies(msmeStatus);
  const udyamFlagged = Boolean(useFlag("udyamNumber"));
  const cinFlagged = Boolean(useFlag("cin"));
  const pan = watch("pan")?.trim().toUpperCase() || "";
  // An Organization of legal entity type Other need not give a PAN; one given is still verified.
  const panFree = panOptional(vendorType, watch("legalEntityType"));
  const gstin = watch("gstin")?.trim().toUpperCase() || "";
  const aadhaarFilled = Boolean(watch("aadhaar")?.replace(/\D/g, ""));
  // Udyam is verified with FS TPI once the server has its URL (identity.available); a registered MSME's number only.
  const udyamFilled = Boolean(watch("udyamNumber")?.trim());
  const udyamVerifiable =
    Boolean(identity.available?.("UDYAM")) && udyamRequired;
  // With the new verification on, the GSTIN is verified when the backend has confirmed this exact value. In legacy mode
  // gstLookup (kept by the page, so it survives moving between steps) holds the GSTIN that was looked up, and is cleared
  // again if the GSTIN is changed.
  const gstVerified = identity.enabled
    ? identity.isVerified("GSTIN")
    : Boolean(gstLookup.gstin) && gstLookup.gstin === gstin;
  // The PAN is not typed: it comes from the verified GSTIN and is shown greyed out, like the legal name.
  const panFromGstin = identity.enabled;
  const failureOf = (service) =>
    identity.failure(service)
      ? { message: identity.failure(service) }
      : undefined;
  // A value that is still being completed, or is waiting for its turn, is not nagged about; one being checked shows the spinner instead.
  const needsVerify = (service, label, filled) =>
    identity.enabled &&
    filled &&
    identity.pending.includes(service) &&
    !identity.isBusy(service) &&
    identity.complete(service)
      ? `The ${label} has to be verified to continue.`
      : undefined;
  // What the field shows inside its box: a spinner while it is checked, a green tick once it is verified, nothing otherwise.
  const markOf = (verified, busy) =>
    verified ? "verified" : busy ? "busy" : undefined;

  // City and District come from the GSTIN's PIN code, right after the lookup rather than once the vendor reaches the
  // address step. They stay editable. A failed PIN lookup is silent: the address step retries it and tells the vendor.
  const cityLookupToken = useRef(0);
  const fillCityAndDistrict = async (pincode, token) => {
    if (!PIN_PATTERN.test(pincode)) return;
    try {
      const place = await lookupPincode(pincode);
      if (!place || token !== cityLookupToken.current) return;
      setValue("registeredCity", place.city, {
        shouldDirty: true,
        shouldValidate: true,
      });
      setValue("registeredDistrict", place.district, {
        shouldDirty: true,
        shouldValidate: true,
      });
    } catch {
      // Nothing to do: see above.
    }
  };

  // Puts what a verified GSTIN returned into the form and locks those fields, then fills City / District from the PIN.
  const applyGstDetails = (
    verifiedGstin,
    { legalName, address, state, postalCode, pan: gstPan },
    message,
  ) => {
    const appliedFields = [];
    setValue("gstin", verifiedGstin, {
      shouldDirty: true,
      shouldValidate: true,
    });
    if (legalName) {
      setValue("vendorLegalName", legalName, {
        shouldDirty: true,
        shouldValidate: true,
      });
      appliedFields.push("vendorLegalName");
    }
    if (address) {
      setValue("registeredAddress1", address, {
        shouldDirty: true,
        shouldValidate: true,
      });
      appliedFields.push("registeredAddress1");
    }
    if (state) {
      setValue("registeredState", state, {
        shouldDirty: true,
        shouldValidate: true,
      });
      appliedFields.push("registeredState");
    }
    if (postalCode) {
      setValue("registeredPostalCode", postalCode, {
        shouldDirty: true,
        shouldValidate: true,
      });
      appliedFields.push("registeredPostalCode");
    }
    if (gstPan)
      setValue("pan", gstPan, { shouldDirty: true, shouldValidate: true });
    clearErrors([
      "gstin",
      "pan",
      "vendorLegalName",
      "registeredAddress1",
      "registeredState",
      "registeredPostalCode",
    ]);
    onGstLookupSuccess?.(appliedFields);
    setGstLookup({ loading: false, gstin: verifiedGstin, message });
    fillCityAndDistrict(postalCode, ++cityLookupToken.current);
  };

  const handleGstVerify = async () => {
    setGstLookup({ loading: true, gstin: "", message: "" });
    clearErrors("gstin");
    const result = await identity.verify("GSTIN");
    if (!result) {
      setGstLookup({ loading: false, gstin: "", message: "" });
      return;
    }
    const { fill } = result;
    applyGstDetails(
      gstin,
      {
        legalName: fill.vendor_legal_name,
        address: fill.street,
        state: indianStates.includes(fill.state) ? fill.state : "",
        postalCode: fill.postal_code,
        pan: fill.pan,
      },
      "GSTIN Verified. Details Are Locked.",
    );
  };

  const handleLegacyGstLookup = async () => {
    if (!GSTIN_PATTERN.test(gstin)) {
      setError("gstin", {
        type: "manual",
        message: "Enter a Valid 15-Character GSTIN Before Verifying.",
      });
      return;
    }

    setGstLookup({ loading: true, gstin: "", message: "" });
    clearErrors("gstin");

    try {
      const result = await verifyGstin(gstin);
      const details = result.data;
      const address = [
        details.addrBnm,
        details.addrBno,
        details.addrSt,
        details.addrLoc,
      ]
        .map((part) => String(part || "").trim())
        .filter(Boolean)
        .join(", ");

      const verifiedGstin = result.gstin || details.gstin || gstin;
      const legalName = details.tradeName || details.legalName || "";
      const state = details.stateCode || "";
      const postalCode = String(details.addrPncd || "");
      const appliedFields = [];

      setValue("gstin", verifiedGstin, {
        shouldDirty: true,
        shouldValidate: true,
      });
      if (legalName) {
        setValue("vendorLegalName", legalName, {
          shouldDirty: true,
          shouldValidate: true,
        });
        appliedFields.push("vendorLegalName");
      }
      if (address) {
        setValue("registeredAddress1", address, {
          shouldDirty: true,
          shouldValidate: true,
        });
        appliedFields.push("registeredAddress1");
      }
      if (state) {
        setValue("registeredState", state, {
          shouldDirty: true,
          shouldValidate: true,
        });
        appliedFields.push("registeredState");
      }
      if (postalCode) {
        setValue("registeredPostalCode", postalCode, {
          shouldDirty: true,
          shouldValidate: true,
        });
        appliedFields.push("registeredPostalCode");
      }
      clearErrors([
        "gstin",
        "vendorLegalName",
        "registeredAddress1",
        "registeredState",
        "registeredPostalCode",
      ]);
      onGstLookupSuccess?.(appliedFields);
      setGstLookup({
        loading: false,
        gstin: verifiedGstin,
        message:
          result.message ||
          "GSTIN Details Applied. Verified Fields Are Locked.",
      });
      fillCityAndDistrict(postalCode, ++cityLookupToken.current);
    } catch (lookupError) {
      const message =
        lookupError?.message || "GSTIN Verification Failed. Please Try Again.";
      setError("gstin", { type: "manual", message });
      setGstLookup({ loading: false, gstin: "", message: "" });
    }
  };

  // The legal name and address were filled from one GSTIN. Change or remove that GSTIN and they no longer
  // belong to it, so they are cleared (to be filled again by a lookup of the new GSTIN).
  useEffect(() => {
    if (!gstLookup.gstin || gstLookup.gstin === gstin) return;
    cityLookupToken.current += 1; // a PIN lookup still in flight belongs to the old GSTIN
    // The PAN came from the GSTIN too (new verification), so it goes with it.
    const cleared = [
      "vendorLegalName",
      "registeredAddress1",
      "registeredCity",
      "registeredDistrict",
      "registeredState",
      "registeredPostalCode",
      ...(identity.enabled ? ["pan"] : []),
    ];
    cleared.forEach((name) => setValue(name, "", { shouldDirty: true }));
    // Nothing said about the old values (errors, "already exists", a PAN verification failure) applies to the empty fields.
    clearErrors(cleared);
    if (identity.enabled) {
      if (takenRef)
        takenRef.current = { ...takenRef.current, pan: "", panMessage: "" };
      onPanTakenChange?.(false);
    }
    setGstLookup({ loading: false, gstin: "", message: "" });
  }, [
    gstin,
    gstLookup.gstin,
    setGstLookup,
    setValue,
    clearErrors,
    onPanTakenChange,
    takenRef,
    identity.enabled,
  ]);

  // The checks start by themselves once the value is complete and passes the form's own validation (no Verify buttons). A refused value is
  // not sent again until it is changed (useAutoVerify), and one that failed validation is left alone.
  const gstinDue =
    !lockedFields.includes("gstin") &&
    !gstLookup.loading &&
    !errors.gstin &&
    (identity.enabled
      ? identity.due("GSTIN")
      : GSTIN_PATTERN.test(gstin) && !gstVerified);
  useAutoVerify(
    gstin,
    gstinDue,
    identity.enabled ? handleGstVerify : handleLegacyGstLookup,
  );
  useAutoVerify(
    pan,
    identity.due("PAN") && !errors.pan && !gstLookup.loading,
    () => identity.verify("PAN"),
  );
  useAutoVerify(
    identity.keyOf("AADHAAR"),
    identity.due("AADHAAR") && !errors.aadhaar,
    () => identity.verify("AADHAAR"),
  );
  useAutoVerify(
    identity.keyOf("UDYAM"),
    udyamVerifiable && identity.due("UDYAM") && !errors.udyamNumber,
    () => identity.verify("UDYAM"),
  );
  // A date of birth entered (or changed) after the Aadhaar was verified: the record is asked again, quietly, so the date can be compared with it.
  const dateOfBirth = watch("dateOfBirth");
  useAutoVerify(
    `${identity.keyOf("AADHAAR")}|${isoDate(dateOfBirth)}`,
    identity.enabled &&
      identity.settled &&
      identity.isVerified("AADHAAR") &&
      !identity.isBusy("AADHAAR") &&
      Boolean(isoDate(dateOfBirth)) &&
      identity.birthDateCheck(dateOfBirth) === "unknown",
    () => identity.verify("AADHAAR", { silent: true }),
  );

  useDuplicateCheck({
    value: pan,
    isValid: PAN_PATTERN.test(pan),
    checkFn: checkPanExists,
    message: PAN_TAKEN_MESSAGE,
    fieldName: "pan",
    setError,
    clearErrors,
    onTakenChange: onPanTakenChange,
    onCheckingChange: onPanCheckingChange,
    takenRef,
  });

  return (
    <FormSection id="customer-information" title="Customer Information">
      {disabled && (
        <p role="status" className="vr-note">
          <Lock size={14} aria-hidden="true" />
          Enter a valid phone number above to fill in the customer information.
        </p>
      )}
      {/* A disabled fieldset disables every native control inside it, including the custom selects. */}
      {/* One table: every field is a cell of the form's shared three-column grid (.vr-grid), so the edges line up across sections.
          A long field spans two columns (vr-span-2); the rest take one and flow in order, so a field that is not shown leaves no gap. */}
      <fieldset
        disabled={disabled}
        className={`vr-grid vr-fieldset ${disabled ? "vr-dim" : ""}`}
      >
        <SelectMenu
          className="vr-field"
          label="Customer Type"
          name="vendorType"
          register={register}
          watch={watch}
          setValue={setValue}
          error={errors.vendorType}
          options={VENDOR_TYPES}
          required
        />
        {organization && (
          <SelectMenu
            className="vr-field"
            label="Legal Entity Type"
            name="legalEntityType"
            register={register}
            watch={watch}
            setValue={setValue}
            error={errors.legalEntityType}
            options={LEGAL_ENTITY_TYPES}
            required
          />
        )}
        {organization && (<span className="vr-field vr-span-2"></span>) }
        <Input
          className="vr-field"
          label="GSTIN"
          name="gstin"
          register={register}
          error={errors.gstin || failureOf("GSTIN")}
          alert={needsVerify("GSTIN", "GSTIN", Boolean(gstin))}
          locked={lockedFields.includes("gstin")}
          required={organization}
          verify={markOf(
            gstVerified,
            gstLookup.loading || identity.isBusy("GSTIN"),
          )}
        />
        <Input
          className="vr-field"
          label="PAN"
          name="pan"
          register={register}
          error={errors.pan || failureOf("PAN")}
          alert={needsVerify("PAN", "PAN", Boolean(pan))}
          locked={panFromGstin}
          verify={
            identity.enabled
              ? markOf(identity.isVerified("PAN"), identity.isBusy("PAN"))
              : undefined
          }
          required={!panFree}
        />
        <Input
          // className="vr-field vr-span-2"
          className="vr-field"
          label="Customer Legal Name"
          name="vendorLegalName"
          register={register}
          error={errors.vendorLegalName}
          locked={lockedFields.includes("vendorLegalName")}
          required
        />
        {individual && (
          <AadhaarInput
            className="vr-field"
            label="Aadhaar Number"
            name="aadhaar"
            register={register}
            error={errors.aadhaar || failureOf("AADHAAR")}
            alert={needsVerify("AADHAAR", "Aadhaar Number", aadhaarFilled)}
            required={individual}
            verify={
              identity.enabled
                ? markOf(
                    identity.isVerified("AADHAAR"),
                    identity.isBusy("AADHAAR"),
                  )
                : undefined
            }
          />
        )}
        {/* Year of Establishment sits in line with Legal Entity Type (moved here 2026-11-30). */}
        {organization && (
          <YearPicker
            className="vr-field"
            label="Year of Establishment"
            name="yearEstablished"
            register={register}
            watch={watch}
            setValue={setValue}
            error={errors.yearEstablished}
            required
          />
        )}
        {/* An Individual may give a date of birth (optional since 2026-11-17), checked against the Aadhaar record when given; an Organization its year of establishment. */}
        {individual && (
          <Input
            className="vr-field"
            label="Date of Birth"
            name="dateOfBirth"
            type="date"
            max={latestBirthDate()}
            register={register}
            error={errors.dateOfBirth}
            alert={birthHint(identity, watch("dateOfBirth"))}
          />
        )}
        {/* Transaction Currency is hidden (2026-11-25, human): the form keeps its INR default and sends it as before. To show it again, restore:
          <SelectMenu className="vr-field" label="Transaction Currency" name="currency" register={register} watch={watch} setValue={setValue}
            error={errors.currency} options={currencies} required /> */}
        <SelectMenu
          className="vr-field vr-grid-newline"
          label="MSME Status"
          name="msmeStatus"
          register={register}
          watch={watch}
          setValue={setValue}
          error={errors.msmeStatus}
          options={["Registered", "Not registered", "Not applicable"]}
          required
        />
        {(cinRequired || cinFlagged) && (
          <Input
            className="vr-field"
            label="CIN"
            name="cin"
            maxLength={21}
            register={register}
            error={errors.cin}
            style={{ textTransform: "uppercase" }}
            required={cinRequired}
          />
        )}
        {(udyamRequired || udyamFlagged) && (
          <Input
            className="vr-field"
            label="MSME / Udyam Registration Number"
            name="udyamNumber"
            maxLength={30}
            register={register}
            error={errors.udyamNumber || failureOf("UDYAM")}
            required={udyamRequired}
            style={{ textTransform: "uppercase" }}
            alert={needsVerify(
              "UDYAM",
              "Udyam Registration Number",
              udyamFilled,
            )}
            verify={
              udyamVerifiable
                ? markOf(identity.isVerified("UDYAM"), identity.isBusy("UDYAM"))
                : undefined
            }
          />
        )}
        <SelectMenu
          className="vr-field"
          label="Relationship Manager"
          name="assignedRm"
          register={register}
          watch={watch}
          setValue={setValue}
          error={errors.assignedRm}
          options={relationshipManagers}
          placeholder="Select RM"
        />
      </fieldset>
    </FormSection>
  );
}
