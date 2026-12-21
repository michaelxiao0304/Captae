import { createRoot } from 'react-dom/client'
import { App } from './App'
import { Admin } from './Admin'
import { t } from '../i18n.js'
import './style.css'

const admin = location.pathname.startsWith('/captae/admin')
document.title = admin ? t('存图咪 · 控制台') : t('存图咪')
document.documentElement.lang = navigator.language.toLowerCase().startsWith('zh') ? 'zh-CN' : 'en'
createRoot(document.getElementById('root')!).render(admin ? <Admin /> : <App />)
