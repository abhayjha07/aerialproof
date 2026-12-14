import './index.css';
import { lazy, Suspense, useState, useEffect, StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';

const Lab = lazy(() => import('./components/ModelLab'));
function LabEntry() {
  const [open, set] = useState(false);
  useEffect(() => {
    const show = () => set(true);
    window.addEventListener('open-lab', show);
    return () => window.removeEventListener('open-lab', show);
  }, []);
  return open ? (
    <Suspense fallback={<div role="status">Loading Model Lab…</div>}>
      <Lab close={() => set(false)} />
    </Suspense>
  ) : null;
}
const rootEl = document.getElementById('root');
if (!rootEl) {
  throw new Error('Root mount element #root not found');
}

createRoot(rootEl).render(
  <StrictMode>
    <App />
    <LabEntry />
  </StrictMode>,
);
