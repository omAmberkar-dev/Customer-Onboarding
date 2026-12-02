// The WhatsApp mark for the phone checks: a speech bubble with a handset in it, drawn in the current text colour (lucide has no brand icons).
export default function WhatsAppIcon({ size = 14, className = '', ...rest }) {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true" {...rest}>
      <path d="M3 20.5 4.2 17A8.5 8.5 0 1 1 7 19.8Z" />
      <path d="M9.2 8.6c.3-.6.8-.6 1.1-.1l.8 1.4c.2.4 0 .8-.3 1.1l-.5.5c.5 1.1 1.4 2 2.5 2.5l.5-.5c.3-.3.7-.5 1.1-.3l1.4.8c.5.3.5.8-.1 1.1-.8.4-1.7.4-2.6.1-2.1-.8-3.8-2.5-4.6-4.6-.3-.9-.3-1.8.1-2.6Z" />
    </svg>
  )
}
