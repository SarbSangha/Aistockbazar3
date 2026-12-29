import { Suspense, lazy, useEffect } from 'react';
import { Link, Route, Routes, useLocation } from 'react-router-dom';
import { Brand } from './components/Header';
import Home from './pages/Home';
import { useStore } from './store';
import { track } from './track';

const Admin = lazy(() => import('./pages/Admin'));
const Account = lazy(() => import('./pages/Account'));

/** The plain layout shared by /account and /admin: the site's header bar, then the page. */
function Shell({ children }) {
  return (
    <div className="adm">
      <header className="adm-bar">
        <div className="container bar">
          <Link to="/" className="brand" aria-label="AIStockBazar home"><Brand /></Link>
          <Link to="/" className="adm-back">Back to images</Link>
        </div>
      </header>
      <Suspense fallback={<p className="wrap sec-pad t-sm muted">Loading…</p>}>{children}</Suspense>
    </div>
  );
}

function Notice() {
  const { notice } = useStore();
  return <div id="notice" role="status" className={notice.show ? 'show' : ''}>{notice.text}</div>;
}

export default function App() {
  const { pathname } = useLocation();
  useEffect(() => { if (!pathname.startsWith('/admin')) track('page_view', pathname); }, [pathname]);
  return (
    <>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/admin" element={<Shell><Admin /></Shell>} />
        <Route path="/account" element={<Shell><Account /></Shell>} />
        <Route path="*" element={<Home />} />
      </Routes>
      <Notice />
    </>
  );
}
