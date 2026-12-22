import { createRoot } from 'react-dom/client'
import { App } from './App'
import { registerApp } from './PushSettings'
import './styles.css'
import './company.css'
import './spaces.css'

registerApp()
createRoot(document.getElementById('root')!).render(<App />)
