import { useMemo } from 'react'
import { toSafeElements } from '../../utils/safeHtml'

// An email's HTML content, shown safely: see utils/safeHtml.js (never dangerouslySetInnerHTML).
const styles = '[&_a]:font-semibold [&_a]:text-brand-700 [&_a]:underline [&_h1]:text-[15px] [&_h1]:font-bold [&_h2]:text-[14px] [&_h2]:font-bold [&_h3]:font-bold [&_h4]:font-bold [&_li]:ml-4 [&_ol]:list-decimal [&_p]:my-1 [&_table]:my-1.5 [&_table]:border-collapse [&_td]:border [&_td]:border-[#dce5ef] [&_td]:px-2 [&_td]:py-0.5 [&_th]:border [&_th]:border-[#dce5ef] [&_th]:bg-[#f4f6fa] [&_th]:px-2 [&_th]:py-0.5 [&_th]:text-left [&_ul]:list-disc'

export default function SafeHtml({ html, className = '' }) {
  const elements = useMemo(() => toSafeElements(html), [html])
  return <div className={`break-words ${styles} ${className}`}>{elements}</div>
}
