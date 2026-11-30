import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import { installGlobalFailureHandlers } from './shared/diagnostics'
import './styles.css'
import './motion.css' // animaciones de la interfaz (A13); después de styles.css

installGlobalFailureHandlers()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
