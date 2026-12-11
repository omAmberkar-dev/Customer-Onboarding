import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
// The LAS design system (las-ui-port): LAS's typeface and its tokens, base, components, layout, pages and uniform
// sheets, copied from Loans-Against-Securities/src/styles. Loaded after the portal's own sheets so LAS's tokens win.
import '@fontsource-variable/host-grotesk'
import './styles/index.css'
import './styles/shell.css'
import './styles/login.css'
import './styles/illustration.css'
import './styles/motion.css'
import './styles/las/tokens.css'
import './styles/las/base.css'
import './styles/las/components.css'
import './styles/las/layout.css'
import './styles/las/pages.css'
import './styles/las/tableLayouts.css'
import './styles/las/uniform.css'
// LAS's restyled record pop-ups (summary strip, side-by-side sections). Loaded after uniform.css so it wins, as in LAS.
import './styles/las/modalDetails.css'
import './styles/las/skeleton.css'
import './styles/las/motion.css'
import './styles/theme.css'
import './styles/theme-dark-colors.css'
import './hooks/useTheme' // sets the first theme (the device preference) before anything is drawn

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
)
