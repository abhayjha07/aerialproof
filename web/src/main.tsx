import FeatureBoundary from './components/FeatureBoundary';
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
    <FeatureBoundary feature="Model Lab" dismiss={() => set(false)}>
      <Suspense
        fallback={
          <div role="status" className="fixed top-4 left-4 z-50 bg-slate-900 p-4 text-white">
            Loading Model Lab…
          </div>
        }
      >
        <Lab close={() => set(false)} />
      </Suspense>
    </FeatureBoundary>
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
