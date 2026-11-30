import AppRoutes from './routes/AppRoutes'
import ThemeToggle from './components/layout/ThemeToggle'
import ToastRegion from './components/common/Toast'

export default function App() {
  return (
    <>
      <AppRoutes />
      <ToastRegion />
      {/* The day / night switch for every screen: in the top bar where there is one (AppShell), and here, floating, where there is
          not (sign-in, sign-up, the signing screens); styles/theme.css hides this one when a top bar is on the page. */}
      <div className="theme-float no-print"><ThemeToggle /></div>
    </>
  )
}
