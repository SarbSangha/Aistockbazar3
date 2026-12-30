import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import Icon from '../icons';
import { blank, focusOf, normalize, plural, PROMO_FAN } from '../lib';
import { useHome } from '../pages/Home';
import { FiltersDialog, MatchDialog, MoodboardDialog } from './dialogs';
import { ZoomDialog } from './shop';

/** A catalogue picture, cropped around its focal point. */
export function Img({ item, lazy = false, sizes }) {
  return (
    <img src={item.src} srcSet={sizes ? `${item.thumb} 480w, ${item.src} 960w` : undefined} sizes={sizes} alt=""
      style={{ objectPosition: focusOf(item), backgroundColor: item.color }} loading={lazy ? 'lazy' : undefined} decoding="async" />
  );
}

export function SaveButton({ item, full = false }) {
  const h = useHome();
  const on = h.saved.includes(item.code);
  return (
    <button type="button" className={`${full ? 'pill outline' : 'like'}${on ? ' on' : ''}`} aria-pressed={on}
      aria-label={`${on ? 'Unsave' : 'Save'} ${item.title}`} onClick={() => h.save(item)}>
      <Icon name="heart" />{full && (on ? 'Saved' : 'Save')}
    </button>
  );
}

/** The design's quick actions: shown over a card on hover or keyboard focus. */
function Quick({ item }) {
  const h = useHome();
  const comparing = h.compare.list.includes(item.code);
  const acts = [
    ['download', 'Download preview', () => h.downloadPreview(item)],
    ['spark', 'Find similar', () => h.similar(item)],
    ['cart', h.cart.list.includes(item.code) ? 'In your cart' : 'Add to cart', () => h.addToCart(item)],
    ['compare', comparing ? 'Remove from compare' : 'Compare', () => h.toggleCompare(item)],
    ['share', 'Share', () => h.share([item.code], item.title)],
    ['zoom', 'Full screen', () => h.openBox(ZoomDialog, { item }, 'largeView')],
  ];
  return <div className="quick">{acts.map(([icon, label, on]) => <Mini key={icon} icon={icon} label={`${label}: ${item.title}`} title={label} onClick={on} />)}</div>;
}

export function Mini({ icon, label, title = label, onClick }) {
  return <button type="button" className="mini" aria-label={label} title={title} onClick={onClick}><Icon name={icon} /></button>;
}

const CARD_SIZES = '(max-width: 760px) 46vw, (max-width: 960px) 31vw, 23vw';

export function Card({ item, index }) {
  const h = useHome();
  return (
    <article className="card">
      <button type="button" className="photo" aria-label={`Preview ${item.title}`} onClick={() => h.preview(item)}>
        <Img item={item} lazy={index > 7} sizes={item.width / item.height > 1.7 ? undefined : CARD_SIZES} />
        <span className="caption">{item.title}<Icon name="zoom" /></span>
      </button>
      <SaveButton item={item} />
      <Quick item={item} />
    </article>
  );
}

function Promo({ fallback }) {
  const h = useHome();
  const [fan, setFan] = useState([]);
  useEffect(() => {
    api.images({ codes: PROMO_FAN.join(','), page_size: 3 })
      .then((r) => setFan(PROMO_FAN.map((c) => r.items.find((i) => i.code === c)).filter(Boolean).map(normalize)))
      .catch(() => {});
  }, []);
  const pics = fan.length === 3 ? fan : fallback.slice(0, 3);
  return (
    <div className="promo">
      <div className="fan">{pics.map((i) => <Img key={i.code} item={i} />)}</div>
      <div><h3>What catches your eye?</h3><p>Pick three favourites and get a collection tailored to your taste.</p></div>
      <button type="button" className="pill dark" onClick={() => h.openBox(MatchDialog, {}, 'wide')}><Icon name="spark" />Try Style Match</button>
    </div>
  );
}

export default function Library({ ref }) {
  const h = useHome();
  const { state, results, limit } = h;
  const heading = useRef(null);
  const cats = useRef(null);
  const defaults = blank();
  const applies = ['type', 'mood', 'format', 'place', 'event'].filter((k) => state[k] !== defaults[k]);
  const head = state.favs ? 'Saved images' : state.personal ? 'Your style matches' : state.group ? state.group.title : state.q ? `Results for “${state.q}”` : '';
  const n = results.total;
  const understood = state.q && n > 0 && [
    results.corrected && `Showing results for “${results.corrected}”`,
    results.closest && 'No image matches every word. These are the closest',
  ].filter(Boolean).join('. ');
  const sub = (understood ? `${understood} · ` : '') + plural(n, 'image') + (state.favs ? ' on this browser' : state.personal ? ' based on your three picks' : '');
  const showPromo = !head && !applies.length && state.cat === 'All';
  const more = useRef(-1);

  // After "Show more", focus the first new card (keyboard users keep their place).
  useEffect(() => {
    if (more.current < 0) return;
    const el = ref.current?.querySelectorAll('.photo')[more.current];
    if (el) { el.focus({ preventScroll: true }); more.current = -1; }
  }, [results.items.length, ref]);

  const pick = (name) => (e) => {
    h.patch({ cat: name });
    h.setLimit(16);
    e.currentTarget.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  };

  let grid;
  if (results.error && !results.items.length) {
    grid = <div className="blank"><h3>Images could not load</h3><p>{results.error}. Check your connection and try again.</p><button type="button" className="pill dark" onClick={() => h.change()}>Try again</button></div>;
  } else if (!results.loading && !results.items.length) {
    const empty = state.favs && !h.saved.length;
    grid = (
      <div className="blank">
        <h3>{empty ? 'Your shortlist starts here' : 'No matching images'}</h3>
        <p>{empty ? 'Tap the heart on an image to keep it here.' : 'Try fewer or simpler words, or remove a filter.'}</p>
        <button type="button" className="pill dark" onClick={() => h.change()}>{empty ? 'Explore images' : 'Reset search'}</button>
      </div>
    );
  } else if (!results.items.length) {
    grid = Array.from({ length: Math.min(limit, 8) }, (_, i) => <article className="card loading" key={i} aria-hidden="true" />);
  } else {
    grid = results.items.map((item, i) => <Card key={item.code} item={item} index={i} />);
  }

  return (
    <section id="library" className="container" aria-label="Image gallery" ref={ref} aria-busy={results.loading}>
      <div id="resultHead" hidden={!head}>
        <div><h2 tabIndex={-1} ref={heading}>{head}</h2><p>{results.loading && !results.items.length ? 'Loading…' : sub}</p></div>
        <button type="button" className="pill outline" id="clear" onClick={() => h.change()}>Clear all<Icon name="x" /></button>
      </div>
      <div className="tools">
        <div id="categories" aria-label="Categories" ref={cats}>
          {[{ name: 'All' }, ...h.categories].map((c) => (
            <button type="button" key={c.name} className="pick" aria-pressed={state.cat === c.name} onClick={pick(c.name)}>
              <Icon name={c.name} />{c.name === 'All' ? 'All images' : c.name}
            </button>
          ))}
        </div>
        <button type="button" id="filters" className="pill outline" onClick={() => h.openBox(FiltersDialog)}>
          <Icon name="filter" /><span>Filters</span><b hidden={!applies.length}>{applies.length}</b>
        </button>
      </div>
      <div id="applied">
        {applies.map((k) => (
          <button type="button" key={k} onClick={() => h.patch({ [k]: defaults[k] })}>{state[k]}<Icon name="x" /></button>
        ))}
        {state.personal && <button type="button" onClick={() => h.openBox(MatchDialog, {}, 'wide')}><Icon name="spark" />Try again</button>}
      </div>
      <div id="boardActions" hidden={!(state.favs && h.saved.length)}>
        <button type="button" id="exportBoard" className="pill dark" onClick={() => h.openBox(MoodboardDialog, {}, 'wide')}><Icon name="layout" />Export moodboard</button>
        <button type="button" className="pill outline" onClick={() => h.share(h.saved.slice(0, 50))}><Icon name="share" />Share</button>
        <span>All {plural(h.saved.length, 'saved image')} in one JPEG</span>
      </div>
      <div id="grid">{grid}</div>
      <div id="end">
        {n > results.items.length && results.items.length > 0 && (
          <button type="button" className="pill outline" id="more" disabled={results.loading}
            onClick={() => { more.current = results.items.length; h.setLimit(limit + 16); }}>
            {results.loading ? 'Loading…' : 'Show more images'}
          </button>
        )}
      </div>
      {showPromo && <Promo fallback={results.items} />}
    </section>
  );
}
