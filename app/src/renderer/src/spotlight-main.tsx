import './assets/spotlight.css'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import SpotlightInput from './components/SpotlightInput'
import { followTheme } from './utils/followTheme'

followTheme()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <SpotlightInput />
  </StrictMode>
)
