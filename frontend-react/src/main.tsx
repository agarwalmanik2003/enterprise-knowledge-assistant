import { createRoot } from 'react-dom/client'
import App from './App'
import './index.css'

const name = import.meta.env.VITE_APP_NAME?.trim() || 'Nexus'
document.title = name + ' — Enterprise Knowledge Assistant'
createRoot(document.getElementById('root')!).render(<App name={name} />)
