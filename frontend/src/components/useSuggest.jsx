import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import Icon from '../icons';
import { normalize } from '../lib';
import { useHome } from '../pages/Home';
import { useStore } from '../store';
import { Img } from './Library';

const TRENDING = ['Kite', 'Holi', 'Family', 'Diwali', 'Kerala'];

/** Suggestions under the search box: matching images, or recent searches, then popular terms. */
export function useSuggest(q) {
  const h = useHome();
  const { recent } = useStore();
  const [shown, setShown] = useState(false);
  const [cursor, setCursor] = useState(-1);
  const [found, setFound] = useState({ q: '', items: [] });
  const box = useRef(null);
  const words = q.trim();
  const close = () => { setShown(false); setCursor(-1); };

  useEffect(() => {
    if (!shown || !words) return undefined;
    let live = true;
    const t = setTimeout(() => {
      api.images({ q: words, page_size: 4 })
        .then((r) => { if (live) { setFound({ q: words, items: r.items.map(normalize) }); setCursor(-1); } })
        .catch(() => {});
    }, 180);
    return () => { live = false; clearTimeout(t); };
  }, [words, shown]);

  useEffect(() => {
    if (!shown) return undefined;
    const away = (e) => { if (!e.target.closest?.('#suggest, #search input')) close(); };
    document.addEventListener('pointerdown', away);
    return () => document.removeEventListener('pointerdown', away);
  }, [shown]);

  const buttons = () => [...(box.current?.querySelectorAll('button') || [])];
  useEffect(() => {
    buttons().forEach((b, i) => b.classList.toggle('selected', i === cursor));
    if (cursor >= 0) buttons()[cursor]?.scrollIntoView({ block: 'nearest' });
  }, [cursor]);

  const onKeyDown = (e) => {
    if (e.key === 'Escape' && shown) { e.preventDefault(); close(); return; }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (!shown) { setShown(true); return; }
      const n = buttons().length;
      setCursor((c) => (e.key === 'ArrowDown' ? (c + 1) % n : (Math.max(c, 0) - 1 + n) % n));
    } else if (e.key === 'Enter' && shown && cursor >= 0) {
      e.preventDefault();
      buttons()[cursor]?.click();
    }
  };

  const search = (term) => { close(); h.change({ q: term }); };
  const settled = found.q === words;
  const list = shown && (
    <div id="suggest" ref={box}>
      {words ? (
        <>
          <strong>{found.items.length && (settled || found.q) ? 'Matching images' : settled ? 'Try a broader search' : 'Searching…'}</strong>
          {found.items.map((i) => (
            <button type="button" className="hint" key={i.code} onClick={() => { close(); h.preview(i); }}>
              <Img item={i} />{i.title}<small>{i.code}</small>
            </button>
          ))}
        </>
      ) : recent.list.length > 0 && (
        <>
          <strong>Recent searches</strong>
          {recent.list.map((v) => <button type="button" className="hint" key={v} onClick={() => search(v)}><Icon name="search" />{v}</button>)}
        </>
      )}
      <strong>Popular searches</strong>
      <div className="rowBtns">{TRENDING.map((v) => <button type="button" className="pick" key={v} onClick={() => search(v)}>{v}</button>)}</div>
    </div>
  );
  return {
    list, close, open: () => setShown(true),
    form: { onBlur: (e) => { if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) close(); } },
    input: { onFocus: () => setShown(true), onClick: () => setShown(true), onKeyDown, 'aria-expanded': shown, 'aria-controls': 'suggest', role: 'combobox' },
  };
}
