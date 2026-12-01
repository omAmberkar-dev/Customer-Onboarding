import { Link } from "react-router-dom";
import FourthSignalMark from "./FourthSignalMark";

// The brand: the mark (no tile behind it), the product name and its subtitle (the LAS navbar brand). `compact` (the
// navbar) keeps only the mark on the narrowest phones, so the name never runs under the header's buttons.
export default function AppLogo({
  light = false,
  compact = false,
  to = "/",
  subtitle = "Your loans, in one place",
}) {
  return (
    <Link
      to={to}
      className="inline-flex min-h-8 min-w-10 items-center gap-3 rounded-lg no-underline! focus-visible:outline-none"
      aria-label="Customer Self Service Portal Home"
    >
      <span
        className={`grid shrink-0 place-items-center ${compact ? "size-[38px]" : "size-11"}`}
      >
        <FourthSignalMark className={compact ? "size-8" : "size-10"} />
      </span>
      <span className={compact ? "max-[419px]:sr-only" : ""}>
        <span
          className={`block whitespace-nowrap text-[15px] font-bold leading-tight tracking-[-0.01em] ${light ? "text-white" : "text-navy-950"}`}
        >
          Customer Self Service Portal
        </span>
        <span
          className={`mt-px block whitespace-nowrap text-[9px] font-semibold tracking-[0.02em] ${light ? "text-white/75" : "text-navy-950/65"}`}
        >
          {subtitle}
        </span>
      </span>
    </Link>
  );
}
