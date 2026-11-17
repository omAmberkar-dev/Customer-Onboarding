// LAS Central's flat spot illustrations (vendored verbatim in las/src), painted by styles/index.css and animated by
// styles/illustration.css. EmptyState is LAS's .empty-state: the picture, a title and a line of detail.
import { Illustration } from '../../las/src/components/Illustration'

export { Illustration }

export function EmptyState({ art = 'empty', title, detail, size = 120, compact = false, children, className = '' }) {
  return (
    <div className={`empty-state flex flex-col items-center justify-center text-center ${compact ? 'gap-1 px-4 py-3' : 'gap-1.5 px-5 py-5'} ${className}`}>
      <Illustration name={art} size={compact ? Math.min(size, 96) : size} />
      {title && <p className="text-[13px] font-bold text-navy-950">{title}</p>}
      {detail && <p className="max-w-sm text-xs leading-5 text-slate-600">{detail}</p>}
      {children}
    </div>
  )
}
