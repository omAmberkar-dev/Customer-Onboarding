import { Moon, Sun } from 'lucide-react'
import useTheme, { toggleTheme } from '../../hooks/useTheme'

// The day / night switch: the sun and the moon turn into each other, and the page changes with a sweeping curtain.
export default function ThemeToggle() {
  const theme = useTheme()
  const dark = theme === 'dark'
  return (
    <button
      type="button"
      className="shell-icon-button theme-toggle"
      aria-label={dark ? 'Switch to day mode' : 'Switch to night mode'}
      aria-pressed={dark}
      data-theme-state={theme}
      onClick={() => toggleTheme()}
    >
      <Sun className="theme-toggle__sun" aria-hidden="true" />
      <Moon className="theme-toggle__moon" aria-hidden="true" />
    </button>
  )
}
