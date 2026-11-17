// The page's working width: LAS's tight 12–16px gutters, so screens use the window instead of a narrow centre column.
export default function PageContainer({ className = '', wide = false, children }) {
  return (
    <div className={`mx-auto w-full ${wide ? 'max-w-none px-2 sm:px-3' : 'max-w-[1600px] px-3 sm:px-4'} ${className}`}>
      {children}
    </div>
  )
}
