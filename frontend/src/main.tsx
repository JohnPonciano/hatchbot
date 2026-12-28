import { createRoot } from 'react-dom/client'
import { App } from './App'
import { PageBoundary } from './Boundary'
import { registerApp } from './PushSettings'
import './styles.css'
import './company.css'
import './spaces.css'

registerApp()
createRoot(document.getElementById('root')!).render(<PageBoundary><App /></PageBoundary>)
