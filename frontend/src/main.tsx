import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import { iniciarModalidad } from './lib/modalidad';
import { iniciarTema } from './lib/tema';
import './styles/base.css';
import './styles/dashboard.css';
import './styles/mobile.css';
import './styles/auth.css';
import './styles/login.css';
import './styles/datetime.css';
import './styles/fleet.css';
import './styles/timeline.css';
import './styles/scroll.css';
import './styles/reports.css';
import './styles/marco.css';
import './styles/ajustes.css';
import './styles/geocercas.css';
import './styles/motion.css';
import './styles/dark.css';

iniciarTema();
iniciarModalidad();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
