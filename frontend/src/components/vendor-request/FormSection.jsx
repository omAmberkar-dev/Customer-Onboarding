import { Building2, ClipboardList, FileText, Landmark, MapPin, Phone, ShieldCheck, Wallet } from 'lucide-react'

// A titled card of the form, in the DSA Portal's look (vendorRequest.css): a soft blue icon badge, the title with its
// one-line subtitle beside it, an optional `action` on the right (Edit on the review step), then the body.
// The icon follows the title unless the caller passes its own `icon`.
const SECTION_ICONS = {
  'Contact Details': Phone,
  'Customer Information': Building2,
  'Demat Account Details': Wallet,
  'Registered Address': MapPin,
  'Bank Details': Landmark,
  'Address Details': MapPin,
  'Supporting Documents': FileText,
  'Upload Supporting Documents': FileText,
  'Confirm Declarations': ShieldCheck,
}

export default function FormSection({ id, title, description, action, icon, children }) {
  const Icon = icon || SECTION_ICONS[title] || ClipboardList
  return (
    <section id={id} className="vr-section" aria-label={title}>
      <header className="vr-section-head">
        <span className="vr-section-icon" aria-hidden="true"><Icon size={20} /></span>
        <div className="min-w-0">
          <h2>{title}</h2>
          {description && <p>{description}</p>}
        </div>
        {action}
      </header>
      <div className="vr-section-body">{children}</div>
    </section>
  )
}
