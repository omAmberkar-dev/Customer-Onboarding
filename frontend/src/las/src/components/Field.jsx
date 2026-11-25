import React from "react";
/* `tip`: what the field is for, shown as a tooltip over the whole field. `field`: its name,
   as data-field, for taking the user to it when it is wrong (utils/fieldFocus.js). */
/* `size`: how wide the value is (utils/fieldSize.js): xs, sm, md, lg, xl or full. */
export function Field({ label, children, className = "", tip, field, size, ...props }) {
  return (
    <label className={"field" + (className ? " " + className : "")} data-tip={tip} data-field={field} data-size={size}>
      <span>
        {label}
        {props.required && <em> *</em>}
      </span>
      {children || <input {...props} />}
    </label>
  );
}
export const FormField = Field;

/*
 * ReadonlyField: a value the system fills in, shown as plain text under its label (no input
 * box, no lock), so the customer reads it and accepts it as it is (human, 2026-11-26).
 * `amount`: right-aligned figures. `hint`: a line under the value. The value sits in a
 * <data> rather than a <span>, so the field's only child span stays its label.
 */
export function ReadonlyField({ label, value, tip, amount = false, hint, className = "", field, size }) {
  return (
    <Field label={label} tip={tip} field={field} size={size} className={"is-readonly" + (className ? " " + className : "")}>
      <data className={"readonly-value" + (amount ? " amount" : "")} value={value}>
        {value === "" || value == null ? "—" : value}
      </data>{" "}
      {hint && <small>{hint}</small>}
    </Field>
  );
}
