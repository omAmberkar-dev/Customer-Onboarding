// The portal's loader: four arrows in the Fourth Signal logo's colours (red, yellow, green, grey), moving forward one after another.
// Styled by .portal-loader in styles/index.css. Hidden from screen readers; the text beside it says what is loading.
export default function Loader() {
  return (
    <span className="portal-loader" aria-hidden="true">
      {["arrow-red", "arrow-yellow", "arrow-green", "arrow-grey"].map((c) => (
        <svg key={c} className={`portal-loader__arrow ${c}`} viewBox="0 0 10 10" focusable="false">
          <path d="M1 1 L9 5 L1 9 Z" />
        </svg>
      ))}
    </span>
  )
}
