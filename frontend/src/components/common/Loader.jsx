import { createPortal } from 'react-dom'

// The portal's loader: a strip along the very top of the window (over everything, taking no room), about three quarters of the width
// long, sweeping across in the logo's colours (red, yellow, green, grey) one after another. It replaces the spinners that used to sit
// inside buttons: a button that is working is simply disabled, and this shows that something is loading.
// Styled by .portal-loader in styles/index.css. Hidden from screen readers; the text beside the control says what is loading.
export default function Loader() {
  if (typeof document === 'undefined') return null
  return createPortal(
    <span className="portal-loader portal-loader--top" aria-hidden="true">
      <i />
    </span>,
    document.body,
  )
}
