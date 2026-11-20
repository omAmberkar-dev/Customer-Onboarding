import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
// DSA Central's typeface (human, 2026-11-19: the portal follows DSA Central's design).
import '@fontsource-variable/host-grotesk'
import './styles/index.css'
import './styles/shell.css'
import './styles/login.css'
import './styles/illustration.css'
import './styles/motion.css'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
)
