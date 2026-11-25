import { useState } from 'react'
import { CheckCircle2, Plus, Trash2 } from 'lucide-react'
import FormSection from './FormSection'
import { useFlags } from '../../context/flags-context'
import { verifyIdentity } from '../../api/verification'
import { MAX_INDIVIDUALS, PAN_PATTERN, blankPerson, isVerified, missingForPeople, roleOf } from '../../utils/keyIndividuals'

const ADDRESS = [
  ['addressLine1', 'Address Line 1', true], ['addressLine2', 'Address Line 2'], ['addressLine3', 'Address Line 3'],
  ['district', 'District'], ['city', 'City', true], ['state', 'State', true], ['pinCode', 'Pin Code', true],
]

function Field({ label, required, children }) {
  return (
    <label className="flex min-w-0 flex-col gap-1 text-xs font-semibold text-slate-600">
      <span>{label}{required && <span className="text-red-600"> *</span>}</span>
      {children}
    </label>
  )
}

// The key individuals of an Organization, one card each (partners, directors, co-parceners or trustees by legal entity type).
// `people` is the form list and `onChange` replaces it; each PAN is verified here (the server proves it back with an attestation).
export default function KeyIndividuals({ entityType, people, onChange, tried = false }) {
  const { restrict } = useFlags()
  const role = roleOf(entityType)
  const [checking, setChecking] = useState(-1)
  const [notes, setNotes] = useState({})
  if (!role) return null
  const missing = missingForPeople(entityType, people)

  const update = (index, patch) => onChange(people.map((person, i) => (i === index ? { ...person, ...patch } : person)))
  const setAddress = (index, key, value) => update(index, { address: { ...people[index].address, [key]: value } })
  const setPan = (index, value) => {
    setNotes((current) => ({ ...current, [index]: '' }))
    update(index, { pan: value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 10) })
  }
  const verify = async (index) => {
    const person = people[index]
    const pan = person.pan.trim().toUpperCase()
    setChecking(index)
    setNotes((current) => ({ ...current, [index]: '' }))
    try {
      const result = await verifyIdentity('PAN', pan, { field_key: `keyIndividual${index + 1}` })
      if (result.verified && result.attestation) {
        const prefill = result.prefill || {}
        update(index, {
          verifiedPan: pan, attestation: result.attestation,
          name: person.name || prefill.name || '',
          mobile: person.mobile || String(prefill.mobile || '').replace(/\D/g, '').slice(-10),
        })
      } else {
        setNotes((current) => ({ ...current, [index]: result.message || 'The PAN could not be verified.' }))
      }
    } catch (err) {
      setNotes((current) => ({ ...current, [index]: err.message || 'Verification is unavailable right now.' }))
    } finally {
      setChecking(-1)
    }
  }

  return (
    <FormSection id="key-individuals" title={role.plural} description={`Add each ${role.singular.toLowerCase()} of the ${String(entityType).toLowerCase()} and verify each PAN. Up to ${MAX_INDIVIDUALS}.`}>
      {/* LAS's Required Changes never name a partner / director: in a returned application they stay as submitted. */}
      <fieldset disabled={restrict} className="m-0 flex min-w-0 flex-col gap-3 border-0 p-0">
        {people.map((person, index) => {
          const verified = isVerified(person)
          const canVerify = PAN_PATTERN.test(person.pan.trim().toUpperCase()) && !verified
          const title = `${role.singular} ${index + 1}`
          return (
            <section key={index} aria-label={title} className="rounded-lg border border-slate-200 bg-white p-3">
              <div className="mb-2 flex items-center justify-between gap-2">
                <h4 className="text-[13px] font-bold text-navy-900">{title}</h4>
                <button type="button" onClick={() => onChange(people.filter((_, i) => i !== index))} aria-label={`Remove ${title}`} className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-semibold text-red-600 hover:bg-red-50">
                  <Trash2 size={14} aria-hidden="true" /> Remove
                </button>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <Field label="PAN" required>
                  <span className="flex gap-2">
                    <input aria-label={`${title} PAN`} className="app-field min-w-0 flex-1" value={person.pan} onChange={(event) => setPan(index, event.target.value)} placeholder="ABCDE1234F" maxLength={10} />
                    {verified
                      ? <span className="inline-flex items-center gap-1 whitespace-nowrap text-xs font-bold text-emerald-700"><CheckCircle2 size={15} aria-hidden="true" /> Verified</span>
                      : <button type="button" onClick={() => verify(index)} disabled={!canVerify || checking === index} aria-label={`Verify ${title} PAN`} className="rounded-md border border-brand-600 px-3 text-xs font-bold text-brand-700 disabled:opacity-50">{checking === index ? 'Verifying…' : 'Verify'}</button>}
                  </span>
                  {notes[index] && <span role="alert" className="text-[11px] font-medium text-red-600">{notes[index]}</span>}
                </Field>
                <Field label="Aadhaar Number">
                  <input aria-label={`${title} Aadhaar`} className="app-field" value={person.aadhaar} onChange={(event) => update(index, { aadhaar: event.target.value })} placeholder="2345 6789 0123" maxLength={14} />
                </Field>
                <Field label="Name" required>
                  <input aria-label={`${title} Name`} className="app-field" value={person.name} onChange={(event) => update(index, { name: event.target.value })} />
                </Field>
                <Field label="Mobile Number" required>
                  <span className="flex gap-2">
                    <span className="app-field grid w-14 place-items-center text-xs">+91</span>
                    <input aria-label={`${title} Mobile`} className="app-field min-w-0 flex-1" inputMode="numeric" value={person.mobile} onChange={(event) => update(index, { mobile: event.target.value.replace(/\D/g, '').slice(0, 10) })} maxLength={10} />
                  </span>
                </Field>
                {ADDRESS.map(([key, label, required]) => (
                  <Field key={key} label={label} required={required}>
                    <input aria-label={`${title} ${label}`} className="app-field" value={person.address[key]} onChange={(event) => setAddress(index, key, key === 'pinCode' ? event.target.value.replace(/\D/g, '').slice(0, 6) : event.target.value)} />
                  </Field>
                ))}
              </div>
            </section>
          )
        })}
        <div>
          <button type="button" onClick={() => onChange([...people, blankPerson()])} disabled={people.length >= MAX_INDIVIDUALS} className="inline-flex items-center gap-1.5 rounded-md border border-dashed border-brand-600 px-3 py-2 text-xs font-bold text-brand-700 disabled:opacity-50">
            <Plus size={14} aria-hidden="true" /> Add {role.singular}
          </button>
        </div>
        {tried && missing.length > 0 && (
          <div role="alert" className="rounded-md border border-red-200 bg-red-50 p-2 text-xs font-medium text-red-700">
            <p className="font-bold">Complete the {role.plural.toLowerCase()} to continue:</p>
            <ul className="ml-4 list-disc">{missing.map((line) => <li key={line}>{line}</li>)}</ul>
          </div>
        )}
      </fieldset>
    </FormSection>
  )
}
