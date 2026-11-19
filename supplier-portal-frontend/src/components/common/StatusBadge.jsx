import { BADGE_TONES, badgeTone } from './statusBadgeTones'

// The portal's one status badge: see statusBadgeTones.js for which tone fits which state.

const SIZES = {
  xs: { box: 'min-h-[18px] gap-1 px-1.5 text-[10px]', icon: 11 },
  sm: { box: 'min-h-[22px] gap-1 px-2 text-[11px]', icon: 12 },
  md: { box: 'min-h-7 gap-1.5 px-2.5 text-[12.5px]', icon: 14 },
}

export default function StatusBadge({ tone = 'neutral', variant = 'outline', size = 'sm', icon, className = '', children, ...rest }) {
  const look = BADGE_TONES[badgeTone(tone)]
  const Icon = icon === null ? null : icon || look.icon
  const { box, icon: iconSize } = SIZES[size] || SIZES.sm
  return (
    <span
      className={`inline-flex shrink-0 items-center whitespace-nowrap rounded-full border font-semibold leading-none ${box} ${look[variant] || look.outline} ${className}`}
      {...rest}
    >
      {Icon && <Icon size={iconSize} strokeWidth={2.25} className="shrink-0" aria-hidden="true" />}
      {children}
    </span>
  )
}
