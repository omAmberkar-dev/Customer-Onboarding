import { forwardRef } from 'react'

// The portal's button (human, 2026-11-19: darker, in the DSA Central look): solid blue primary with white type and a
// soft lift; an off-white (light grey) secondary with dark navy type on a grey border; a solid red danger. 36px, 8px corners, 13px
// semibold type; touch screens keep a 40px target. A disabled button stays readable (grey fill, slate type) instead
// of fading to half its colour.
const Button = forwardRef(function Button({ variant = 'primary', className = '', children, ...props }, ref) {
  const styles = {
    primary: 'border-brand-600 bg-brand-600 text-white shadow-[0_1px_2px_rgb(11_55_104/0.18),0_4px_10px_-4px_rgb(18_101_200/0.55)] hover:border-brand-700 hover:bg-brand-700 active:border-brand-800 active:bg-brand-800',
    secondary: 'border-[#c5d5e5] bg-[#f2f5f9] text-navy-950 shadow-[0_1px_2px_rgb(11_55_104/0.06)] hover:border-[#9aaabd] hover:bg-[#e8edf3] active:bg-[#dfe5ed]',
    ghost: 'border-transparent bg-transparent text-navy-800 hover:bg-slate-100 hover:text-navy-950',
    danger: 'border-[#c53b3b] bg-[#c53b3b] text-white shadow-[0_1px_2px_rgb(11_55_104/0.18)] hover:border-[#a83030] hover:bg-[#a83030] active:bg-[#922828]',
  }
  return (
    <button
      ref={ref}
      className={`inline-flex min-h-9 items-center justify-center gap-2 whitespace-nowrap rounded-lg border px-4 text-[13px] font-semibold leading-none transition duration-150 focus:outline-none focus-visible:ring-3 focus-visible:ring-brand-500/30 active:translate-y-px pointer-coarse:min-h-10 disabled:cursor-not-allowed disabled:translate-y-0 disabled:border-[#d3d9e2] disabled:bg-[#edf0f4] disabled:text-[#5b708c] disabled:shadow-none ${styles[variant]} ${className}`}
      {...props}
    >
      {children}
    </button>
  )
})

export default Button
