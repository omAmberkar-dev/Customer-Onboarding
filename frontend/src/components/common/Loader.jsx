// The portal's loader: the same four dots as Loans Against Securities (red, yellow, green, grey) pulsing one after another.
// Styled by .portal-loader in styles/index.css. Hidden from screen readers; the text beside it says what is loading.
export default function Loader() {
  return (
    <span className="portal-loader" aria-hidden="true">
      <i />
      <i />
      <i />
      <i />
    </span>
  )
}
