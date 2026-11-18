import { forwardRef } from 'react'

// LAS's .button: 32px, 12px sides, 13px semibold type, a 6px corner; secondary is LAS's blue outline.
// Touch screens keep a 40px target.
const Button = forwardRef(function Button({ variant = 'primary', className = '', children, ...props }, ref) {
  const styles = {
    primary: 'border-brand-600 bg-brand-600 text-white hover:border-[#105bb5] hover:bg-[#105bb5] active:border-brand-700 active:bg-brand-700',
    secondary: 'border-brand-600 bg-white text-navy-900 hover:bg-brand-50 active:border-brand-700',
    ghost: 'border-transparent bg-transparent text-slate-600 hover:bg-slate-100 hover:text-navy-900',
    danger: 'border-red-200 bg-white text-red-700 hover:border-red-300 hover:bg-red-50',
  }
  return (
    <button
      ref={ref}
      className={`inline-flex min-h-9 items-center justify-center gap-2 whitespace-nowrap rounded-lg border px-4 text-[13px] font-semibold leading-none transition focus:outline-none focus-visible:ring-3 focus-visible:ring-brand-500/25 pointer-coarse:min-h-10 disabled:cursor-not-allowed disabled:shadow-none disabled:opacity-50 ${styles[variant]} ${className}`}
      {...props}
    >
      {children}
    </button>
  )
})

export default Button
