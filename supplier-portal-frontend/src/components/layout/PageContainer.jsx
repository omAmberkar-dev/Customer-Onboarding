// The page's working width: LAS Central's .content (up to 1920px, 12–14px gutters), so screens use the window instead
// of a narrow centre column, and line up with the page heading above them.
export default function PageContainer({ className = '', wide = false, children }) {
  return (
    <div className={`mx-auto w-full ${wide ? 'max-w-none px-2 sm:px-3' : 'max-w-[1920px] px-3 sm:px-3.5'} ${className}`}>
      {children}
    </div>
  )
}
