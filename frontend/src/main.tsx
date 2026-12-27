import '@fontsource/barlow/400.css'
import '@fontsource/barlow/500.css'
import '@fontsource/barlow/600.css'
import '@fontsource/barlow-semi-condensed/600.css'
import '@fontsource/barlow-semi-condensed/700.css'
import { createRoot } from 'react-dom/client'
import { Buyer } from './Buyer'
import { Console } from './Console'
import { Shop } from './Shop'
import './styles.css'

const path = location.pathname
const page = path.startsWith('/r/') ? <Buyer token={path.slice(3)} /> : path === '/shop' ? <Shop /> : <Console />
createRoot(document.getElementById('root')!).render(page)
