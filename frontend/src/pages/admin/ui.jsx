import { useCallback, useEffect, useState } from 'react';
import Icon from './AdminIcon';

export const fmtDate = (d) => (d ? new Date(d).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '—');
export const fmtDateTime = (d) => (d ? new Date(d).toLocaleString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' }) : '—');
export const inr = (n) => `₹${Number(n || 0).toLocaleString('en-IN')}`;
export const per = (m) => (m === 12 ? 'year' : m === 1 ? 'month' : `${m} months`);
export const planLine = (p) => (p.kind === 'subscription'
  ? `${inr(p.price_inr)} per ${per(p.interval_months)} · ${p.credits} downloads each ${per(p.interval_months)}`
  : `${inr(p.price_inr)} · ${p.credits} downloads, valid ${p.validity_days} days`);

/** Calls `fn` and keeps its result, loading state and error. `reload` calls it again. */
export function useLoad(fn, deps) {
  const [state, setState] = useState({ data: null, loading: true, error: '' });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(fn, deps);
  const reload = useCallback(async () => {
    setState((s) => ({ ...s, loading: true, error: '' }));
    try {
      const data = await run();
      setState({ data, loading: false, error: '' });
      return data;
    } catch (e) {
      setState((s) => ({ ...s, loading: false, error: e.message }));
      return null;
    }
  }, [run]);
  useEffect(() => { reload(); }, [reload]);
  return { ...state, reload, setData: (data) => setState((s) => ({ ...s, data })) };
}

export function Modal({ title, onClose, wide, children }) {
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = ''; };
  }, [onClose]);
  return (
    <div className="overlay" role="dialog" aria-modal="true" aria-label={title}>
      <div className="scrim" onClick={onClose} />
      <div className={`modal edit-modal ${wide ? 'wide' : ''}`}>
        <div className="row between g12">
          <h2 className="t-h3">{title}</h2>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}><Icon name="close" /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function ErrorNote({ text }) {
  if (!text) return null;
  return <div className="alert" role="alert"><Icon name="alert" /><span>{text}</span></div>;
}

/** A password shown once: the admin passes it on to the person. */
export function TempPassword({ email, password, onDone }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="alert warn col g8" role="status" style={{ alignItems: 'stretch' }}>
      <p className="t-sm">One-time password for <b>{email}</b>. Give it to them privately; they can change it after signing in.
        It won’t be shown again.</p>
      <div className="row g8">
        <code className="temp-pw grow">{password}</code>
        <button type="button" className="btn btn-sm" onClick={() => navigator.clipboard?.writeText(password).then(() => setCopied(true))}>
          {copied ? 'Copied' : 'Copy'}
        </button>
        {onDone && <button type="button" className="btn btn-sm btn-ghost" onClick={onDone}>Done</button>}
      </div>
    </div>
  );
}

export function LoadMore({ data, loading, onMore }) {
  if (!data?.has_more) return null;
  return (
    <button type="button" className="btn" style={{ alignSelf: 'center' }} disabled={loading} onClick={onMore}>
      {loading ? 'Loading…' : 'Load more'}
    </button>
  );
}

/** Paged lists that grow with "Load more". */
export function usePaged(fetchPage, deps) {
  const [data, setData] = useState({ items: [], page: 0, has_more: false, total: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const fetcher = useCallback(fetchPage, deps);
  const load = useCallback(async (page = 1) => {
    setLoading(true); setError('');
    try {
      const r = await fetcher(page);
      setData((d) => ({ ...r, items: page === 1 ? r.items : [...d.items, ...r.items] }));
    } catch (e) { setError(e.message); } finally { setLoading(false); }
  }, [fetcher]);
  useEffect(() => { load(1); }, [load]);
  return { data, loading, error, reload: () => load(1), more: () => load(data.page + 1) };
}

export const METHODS = [
  ['upi', 'UPI'], ['bank', 'Bank transfer'], ['invoice', 'Invoice'], ['card', 'Card (offline)'], ['cash', 'Cash'],
  ['other', 'Other'], ['free', 'Free (no payment)'],
];

export function Select({ id, value, onChange, children, disabled }) {
  return (
    <div className="selwrap">
      <select id={id} className="input select" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>{children}</select>
      <Icon name="chevron" />
    </div>
  );
}
