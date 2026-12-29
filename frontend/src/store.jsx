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

/** A list of codes or words kept in this browser, newest first. */
function useKept(name, max) {
  const key = `aistockbazar3:${name}`;
  const [list, setList] = useState(() => {
    try {
      const v = JSON.parse(localStorage.getItem(key) || '[]');
      return Array.isArray(v) ? v.filter((x) => typeof x === 'string').slice(0, max) : [];
    } catch { return []; }
  });
  const now = useRef(list);
  const set = useCallback((next) => {
    now.current = next.slice(0, max);
    setList(now.current);
    try { localStorage.setItem(key, JSON.stringify(now.current)); } catch { /* kept for this visit */ }
  }, [key, max]);
  const add = useCallback((x) => set([x, ...now.current.filter((y) => y !== x)]), [set]);
  const remove = useCallback((...xs) => set(now.current.filter((y) => !xs.includes(y))), [set]);
  return useMemo(() => ({ list, add, remove }), [list, add, remove]);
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

  const cart = useKept('cart', 100);
  const compare = useKept('compare', 4);
  const viewed = useKept('viewed', 45);
  const recent = useKept('recent', 6); // searches

  const value = useMemo(() => ({ notice, notify, saved, toggleSaved, cart, compare, viewed, recent }),
    [notice, notify, saved, toggleSaved, cart, compare, viewed, recent]);
  return <StoreContext.Provider value={value}>{children}</StoreContext.Provider>;
}

export function useStore() {
  return useContext(StoreContext);
}
