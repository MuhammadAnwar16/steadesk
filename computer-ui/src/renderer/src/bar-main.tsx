import './assets/bar.css'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import ControlBar from './components/ControlBar'
import { followTheme } from './utils/followTheme'

followTheme()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ControlBar />
  </StrictMode>
)
