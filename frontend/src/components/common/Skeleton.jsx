// Skeleton loading (human, 2026-11-19): while LAS is being read, the page shows the shape of what is coming (grey
// blocks with a soft shimmer, styles/motion.css .skeleton) instead of a spinner and a line of text. Screen readers hear
// the `label` once; the blocks themselves are hidden from them.

const card = 'rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_1px_3px_rgb(16_42_76/0.04)]'

// One grey block. Size it with classes (h-*, w-*, rounded-*).
export function Bone({ className = '' }) {
  return <span className={`skeleton block rounded-md ${className}`} aria-hidden="true" />
}

// The wrapper every skeleton sits in: announces `label` and marks the region busy.
export function SkeletonRegion({ label, className = '', children }) {
  return (
    <div role="status" aria-busy="true" className={className}>
      <span className="sr-only">{label}</span>
      {children}
    </div>
  )
}

// A card with a heading line and a few lines of text.
export function SkeletonCard({ lines = 3, className = '' }) {
  return (
    <div className={`${card} p-4 ${className}`} aria-hidden="true">
      <div className="mb-3 flex items-center gap-2.5">
        <Bone className="size-7 rounded-lg" />
        <Bone className="h-3.5 w-36" />
      </div>
      <div className="grid gap-2">
        {Array.from({ length: lines }, (_, i) => <Bone key={i} className={`h-3 ${['w-full', 'w-11/12', 'w-3/4', 'w-2/3'][i % 4]}`} />)}
      </div>
    </div>
  )
}

// A row of figure tiles (label, icon, big number, caption), as KpiCard draws them.
export function SkeletonKpis({ count = 4, className = 'grid grid-cols-2 gap-2 sm:gap-3 xl:grid-cols-4' }) {
  return (
    <div className={className} aria-hidden="true">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className={`${card} px-3.5 py-3 sm:px-4`}>
          <div className="mb-3 flex items-center justify-between gap-2">
            <Bone className="h-3 w-24" />
            <Bone className="size-7 rounded-lg" />
          </div>
          <Bone className="h-5 w-28" />
          <Bone className="mt-2 h-2.5 w-20" />
        </div>
      ))}
    </div>
  )
}

// A few lines of text, for a small panel or a section inside a card.
export function SkeletonLines({ lines = 3, className = '' }) {
  return (
    <div className={`grid gap-2 ${className}`} aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => <Bone key={i} className={`h-3 ${['w-full', 'w-5/6', 'w-2/3', 'w-3/4'][i % 4]}`} />)}
    </div>
  )
}

// A list of rows: an icon tile, a title and a sub-line, and a status pill at the end (notifications, documents,
// agreements, activity). `bare` drops the card around it, for a list already inside one.
export function SkeletonList({ rows = 4, bare = false, pill = true, className = '' }) {
  return (
    <ul className={`${bare ? '' : `${card} overflow-hidden`} divide-y divide-[#edf2f7] ${className}`} aria-hidden="true">
      {Array.from({ length: rows }, (_, i) => (
        <li key={i} className="flex items-center gap-3 px-4 py-3">
          <Bone className="size-8 shrink-0 rounded-lg" />
          <span className="grid min-w-0 flex-1 gap-1.5">
            <Bone className={`h-3 ${['w-1/2', 'w-2/5', 'w-3/5'][i % 3]}`} />
            <Bone className={`h-2.5 ${['w-3/4', 'w-2/3', 'w-1/2'][i % 3]}`} />
          </span>
          {pill && <Bone className="h-5 w-16 shrink-0 rounded-full" />}
        </li>
      ))}
    </ul>
  )
}

// Label-and-field pairs, for a form or a details panel still loading.
export function SkeletonFields({ count = 6, className = 'grid gap-4 sm:grid-cols-2' }) {
  return (
    <div className={className} aria-hidden="true">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="grid gap-1.5">
          <Bone className={`h-2.5 ${['w-24', 'w-32', 'w-20'][i % 3]}`} />
          <Bone className="h-9 w-full rounded-lg" />
        </div>
      ))}
    </div>
  )
}

// A document page (agreements, PDFs, previews): a sheet with a title block and paragraphs.
export function SkeletonDocument({ className = '' }) {
  return (
    <div className={`mx-auto w-full max-w-[640px] rounded-md bg-white p-6 shadow-[0_1px_4px_rgb(16_42_76/0.1)] sm:p-8 ${className}`} aria-hidden="true">
      <Bone className="mx-auto h-4 w-1/2" />
      <Bone className="mx-auto mt-2 h-2.5 w-1/3" />
      {[0, 1, 2].map((p) => (
        <div key={p} className="mt-6 grid gap-2">
          <Bone className="h-3 w-1/3" />
          <Bone className="h-2.5 w-full" />
          <Bone className="h-2.5 w-full" />
          <Bone className="h-2.5 w-11/12" />
          <Bone className="h-2.5 w-3/5" />
        </div>
      ))}
    </div>
  )
}

// The whole portal while the signed-in customer is read: the top bar, the side rail and a page of cards.
export function SkeletonApp() {
  return (
    <SkeletonRegion label="Loading the portal…" className="flex min-h-screen bg-[#f4f8fc]">
      <div className="hidden w-[60px] shrink-0 flex-col items-center gap-4 border-r border-[#dce5ef] bg-white py-3 md:flex" aria-hidden="true">
        <Bone className="size-8 rounded-lg" />
        {[0, 1, 2, 3, 4, 5].map((i) => <Bone key={i} className="size-6 rounded-md" />)}
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-[54px] items-center justify-between border-b border-[#dce5ef] bg-white px-4" aria-hidden="true">
          <Bone className="h-3.5 w-40" />
          <span className="flex items-center gap-3"><Bone className="size-7 rounded-full" /><Bone className="h-3 w-24" /></span>
        </div>
        <div className="grid gap-4 px-3 py-5 sm:px-3.5">
          <Bone className="h-5 w-56" />
          <SkeletonKpis />
          <SkeletonTable rows={5} cols={5} />
        </div>
      </div>
    </SkeletonRegion>
  )
}

// A table: a header row and `rows` body rows of `cols` cells.
export function SkeletonTable({ rows = 5, cols = 5, className = '' }) {
  return (
    <div className={`${card} overflow-hidden ${className}`} aria-hidden="true">
      <div className="flex items-center justify-between gap-3 border-b border-[#dce5ef] px-4 py-3">
        <Bone className="h-3.5 w-40" />
        <Bone className="h-7 w-24 rounded-lg" />
      </div>
      <div className="grid gap-x-4 border-b border-[#edf2f7] bg-[#f8fafd] px-4 py-2.5" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
        {Array.from({ length: cols }, (_, i) => <Bone key={i} className="h-2.5 w-2/3" />)}
      </div>
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="grid items-center gap-x-4 border-b border-[#edf2f7] px-4 py-3 last:border-0" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
          {Array.from({ length: cols }, (_, c) => (
            <Bone key={c} className={c === cols - 1 ? 'h-5 w-16 rounded-full' : `h-3 ${['w-4/5', 'w-3/5', 'w-2/3', 'w-1/2'][(r + c) % 4]}`} />
          ))}
        </div>
      ))}
    </div>
  )
}
