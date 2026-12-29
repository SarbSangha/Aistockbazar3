import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import Box from '../components/Box';
import Footer from '../components/Footer';
import Guide from '../components/Guide';
import Header from '../components/Header';
import Hero from '../components/Hero';
import Library from '../components/Library';
import Shelf from '../components/Shelf';
import Studio from '../components/Studio';
import { PreviewDialog } from '../components/dialogs';
import { apiParams, blank, matches, normalize, reduceMotion, STUDIO_POOL } from '../lib';
import { useStore } from '../store';
import { track } from '../track';

const HomeContext = createContext(null);
export const useHome = () => useContext(HomeContext);

const PAGE = 8;
const range = (a, b) => Array.from({ length: Math.max(0, b - a + 1) }, (_, i) => a + i);

/** Saved images in saved order (newest first), fetched by code. */
function useSavedItems(active, saved) {
  const [items, setItems] = useState(null);
  const key = saved.join(',');
  useEffect(() => {
    if (!active) return undefined;
    let live = true;
    const codes = key ? key.split(',').slice(0, 200) : [];
    if (!codes.length) { setItems([]); return undefined; }
    Promise.all([0, 100].filter((n) => n < codes.length).map((n) => api.images({ codes: codes.slice(n, n + 100).join(','), page_size: 100 })))
      .then((rs) => {
        if (!live) return;
        const byCode = new Map(rs.flatMap((r) => r.items).map((i) => [i.code, normalize(i)]));
        setItems(codes.map((c) => byCode.get(c)).filter(Boolean));
      })
      .catch(() => live && setItems([]));
    return () => { live = false; };
  }, [active, key]);
  return items;
}

export default function Home() {
  const { saved, toggleSaved, notify } = useStore();
  const [state, setState] = useState(blank);
  const [limit, setLimit] = useState(8);
  const [categories, setCategories] = useState([]);
  const [collections, setCollections] = useState([]);
  const [box, setBox] = useState(null); // { Comp, props, variant }
  const [art, setArt] = useState({ item: null, layout: 'wide' });
  const library = useRef(null);
  const boxOpen = useRef(false);
  boxOpen.current = !!box;

  useEffect(() => {
    document.title = 'AIStockBazar — Indian stock images';
    api.categories().then(setCategories).catch(() => {});
    api.collections().then(setCollections).catch(() => {});
    // The studio starts on the first image of its pool that the catalogue still has.
    api.images({ codes: STUDIO_POOL.join(','), page_size: STUDIO_POOL.length })
      .then((r) => {
        const items = r.items.map(normalize);
        const first = STUDIO_POOL.map((c) => items.find((i) => i.code === c)).find(Boolean);
        return first || api.images({ page_size: 1 }).then((x) => x.items[0] && normalize(x.items[0]));
      })
      .then((item) => item && setArt((a) => (a.item ? a : { ...a, item })))
      .catch(() => {});
  }, []);

  /* ---------- the gallery ---------- */

  const savedItems = useSavedItems(state.favs, saved);
  const fixed = state.personal || state.group?.items || (state.favs ? (savedItems || []).filter((i) => saved.includes(i.code)) : null);
  const params = useMemo(() => apiParams(state, categories), [state, categories]);
  const key = JSON.stringify(params);
  const waitingForCategories = state.cat !== 'All' && !categories.length;
  const [feed, setFeed] = useState({ key: '', items: [], total: 0, pages: 0, loading: true, error: '' });

  useEffect(() => {
    if (fixed || waitingForCategories) return undefined;
    const want = Math.ceil(limit / PAGE);
    const same = feed.key === key;
    const from = same ? feed.pages + 1 : 1;
    if (same && from > want) return undefined;
    let live = true;
    setFeed((f) => (same ? { ...f, loading: true } : { key, items: [], total: 0, pages: 0, loading: true, error: '' }));
    Promise.all(range(from, want).map((page) => api.images({ ...params, page, page_size: PAGE })))
      .then((rs) => {
        if (!live) return;
        setFeed((f) => ({
          key, pages: want, loading: false, error: '',
          items: [...(same ? f.items : []), ...rs.flatMap((r) => r.items).map(normalize)],
          total: rs.length ? rs[rs.length - 1].total : f.total,
        }));
      })
      .catch((e) => live && setFeed((f) => ({ ...f, key, loading: false, error: e.message })));
    return () => { live = false; };
    // `feed` is read as it was when the query or limit changed; that is the point.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, limit, !!fixed, waitingForCategories]);

  const filtered = useMemo(() => (fixed ? fixed.filter((i) => matches(i, state)) : null), [fixed, state]);
  const results = filtered
    ? { items: filtered.slice(0, limit), total: filtered.length, loading: state.favs && savedItems === null, error: '' }
    : { items: feed.key === key ? feed.items.slice(0, limit) : [], total: feed.key === key ? feed.total : 0, loading: feed.loading || feed.key !== key, error: feed.error };

  // Record what the visitor asked the gallery for, whichever control they used.
  const seen = useRef(state);
  useEffect(() => {
    const was = seen.current;
    seen.current = state;
    if (state.cat !== was.cat && state.cat !== 'All') track('category', state.cat);
    if (state.group?.collection && state.group.collection !== was.group?.collection) track('collection', state.group.title);
    if (state.favs && !was.favs) track('saved_view');
    const none = blank();
    const on = ['type', 'mood', 'format'].filter((k) => state[k] !== none[k]);
    if (on.length && on.some((k) => state[k] !== was[k])) track('filter', on.map((k) => state[k]).join(', '));
  }, [state]);
  const searched = useRef('');
  useEffect(() => {
    if (!state.q) searched.current = '';
    else if (!results.loading && !results.error && searched.current !== state.q) {
      searched.current = state.q;
      track('search', state.q, { value: results.total });
    }
  }, [state.q, results.loading, results.error, results.total]);

  /** How many images a set of filters would show (for the Filters dialog's button). */
  const countFor = useCallback(async (s) => {
    if (fixed) return fixed.filter((i) => matches(i, s)).length;
    return (await api.images({ ...apiParams(s, categories), page_size: 1 })).total;
  }, [fixed, categories]);

  /* ---------- actions ---------- */

  const closeBox = useCallback(() => setBox(null), []);
  const openBox = useCallback((Comp, props = {}, variant = '') => setBox({ Comp, props, variant }), []);

  const change = useCallback((p = {}, scroll = true) => {
    setBox(null);
    const next = { ...blank(), ...p };
    setState(next);
    const plain = next.cat === 'All' && !next.group && !next.q && !next.personal && !next.favs && next.type === 'All images';
    setLimit(plain ? 8 : 16);
    if (scroll) requestAnimationFrame(() => library.current?.scrollIntoView({ block: 'start', behavior: reduceMotion() ? 'instant' : 'smooth' }));
  }, []);
  const patch = useCallback((p) => setState((s) => ({ ...s, ...p })), []);

  const save = useCallback((item) => {
    const [on, local] = toggleSaved(item.code);
    track(on ? 'save' : 'unsave', item.code);
    if (!boxOpen.current) notify(on ? (local ? 'Added to Saved' : 'Saved for this visit') : 'Removed from Saved');
  }, [toggleSaved, notify]);

  const preview = useCallback((item) => { track('image_view', item.code); openBox(PreviewDialog, { item }, 'wide detail'); }, [openBox]);
  const previewCode = useCallback((code) => {
    api.image(code).then((i) => preview(normalize(i))).catch(() => notify('That image is no longer in the catalogue.'));
  }, [preview, notify]);

  const useArt = useCallback((item, layout) => setArt((a) => ({ item, layout: layout || a.layout })), []);

  const value = useMemo(() => ({
    state, limit, setLimit, results, categories, collections, change, patch, save, saved,
    preview, previewCode, openBox, closeBox, countFor, art, useArt, notify,
  }), [state, limit, results, categories, collections, change, patch, save, saved, preview, previewCode, openBox, closeBox, countFor, art, useArt, notify]);

  return (
    <HomeContext.Provider value={value}>
      <Header />
      <main>
        <Hero />
        <Library ref={library} />
        <Shelf />
        <Studio />
        <Guide />
      </main>
      <Footer />
      <Box open={!!box} variant={box?.variant || ''} onClose={closeBox}>
        {box && <box.Comp {...box.props} />}
      </Box>
    </HomeContext.Provider>
  );
}
