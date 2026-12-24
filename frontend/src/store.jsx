import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';

const StoreContext = createContext(null);
const KEY = 'aistockbazar3:saved';

/** Saved image codes, newest first. Picks up favourites saved by the static design (ids → AB- codes). */
function readSaved() {
  try {
    const own = localStorage.getItem(KEY);
    if (own) {
      const v = JSON.parse(own);
      return Array.isArray(v) ? v.filter((c) => typeof c === 'string').slice(0, 500) : [];
    }
    const legacy = JSON.parse(localStorage.getItem('aistockbazar:saved') || '[]');
    return Array.isArray(legacy) ? legacy.filter((id) => typeof id === 'string').map((id) => `AB-${id}`).reverse() : [];
  } catch {
    return [];
  }
}

export function StoreProvider({ children }) {
  const [notice, setNotice] = useState({ text: '', show: false });
  const timer = useRef(0);
  const notify = useCallback((text, ms = 2100) => {
    clearTimeout(timer.current);
    setNotice({ text, show: true });
    timer.current = setTimeout(() => setNotice((n) => ({ ...n, show: false })), ms);
  }, []);

  const [saved, setSaved] = useState(readSaved);
  const savedRef = useRef(saved);
  savedRef.current = saved;

  /** Returns [now saved?, stored in the browser?]. */
  const toggleSaved = useCallback((code) => {
    const on = !savedRef.current.includes(code);
    const next = on ? [code, ...savedRef.current] : savedRef.current.filter((c) => c !== code);
    savedRef.current = next;
    setSaved(next);
    let local = true;
    try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { local = false; }
    return [on, local];
  }, []);

  const value = useMemo(() => ({ notice, notify, saved, toggleSaved }), [notice, notify, saved, toggleSaved]);
  return <StoreContext.Provider value={value}>{children}</StoreContext.Provider>;
}

export function useStore() {
  return useContext(StoreContext);
}
