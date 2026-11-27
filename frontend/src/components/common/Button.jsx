import { forwardRef } from 'react'

// The portal's button, drawn as the Loans Against Securities button (styles/las/components.css `.button`, and the uniform sheet's
// outline-then-fill treatment): primary is the blue action, secondary a blue outline, danger the red action. `ghost` is the plain
// text button the portal had, and has no LAS counterpart. Sizes and spacing come from LAS's tokens; a call site's own `!` classes
// (min-h-8!, px-3!, …) still win over them.
const LAS_CLASS = { primary: 'button', secondary: 'button secondary', danger: 'button danger' }
const GHOST = 'inline-flex min-h-9 items-center justify-center gap-2 whitespace-nowrap rounded-lg border border-transparent bg-transparent px-4 text-[13px] font-semibold leading-none text-navy-800 transition duration-150 hover:bg-slate-100 hover:text-navy-950 focus:outline-none focus-visible:ring-3 focus-visible:ring-brand-500/30 disabled:cursor-not-allowed disabled:opacity-50'

const Button = forwardRef(function Button({ variant = 'primary', className = '', children, ...props }, ref) {
  return (
    <button ref={ref} className={`${LAS_CLASS[variant] || GHOST} ${className}`} {...props}>
      {children}
    </button>
  )
})

export default Button
