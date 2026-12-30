import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api, authApi, mediaUrl } from '../api';
import { useAuth } from '../auth';
import Icon from '../icons';
import {
  canvasUrl, COLOUR_EXAMPLES, fetchCodes, focusOf, FORMATS, histogram, jumpTo, loadImage, MATCH_ROUNDS, MOODS, normalize,
  paintImage, plural, saveBlob, TYPES,
} from '../lib';
import { useHome } from '../pages/Home';
import { track } from '../track';
import { Img, Mini, SaveButton } from './Library';
import { PricingDialog, ZoomDialog } from './shop';

/* ---------- Collections and About ---------- */

export function CollectionsDialog() {
  const h = useHome();
  const sets = h.collections.filter((c) => c.count);
  return (
    <>
      <h2 id="dialogTitle">Collections</h2>
      <p className="desc">Explore a theme selected from our catalogue.</p>
      <div className="sets">
        {sets.map((c) => (
          <button type="button" className="set" key={c.slug} onClick={() => h.change({ group: { title: c.name, collection: c.slug } })}>
            {c.cover_url && <img src={mediaUrl(c.cover_url)} alt="" loading="lazy" />}
            <span>{c.name}<small>{plural(c.count, 'image')}</small></span>
          </button>
        ))}
      </div>
    </>
  );
}

export function AboutDialog() {
  return (
    <>
      <h2 id="dialogTitle">About AIStockBazar</h2>
      <p className="desc">A catalogue of Indian stock images, including AI-generated imagery and illustrations. Use the watermarked previews to explore ideas and test layouts, then license the full-resolution original with a plan or image pack.</p>
      <p className="desc">Search uses image tags. Style Match uses your picks in this visit. Colour search compares only a summary of your reference image’s colours; the file stays on your device. Your saved images, cart, recent searches and recently viewed images stay in this browser.</p>
      <p className="desc">We record searches, the images people view, save and add to the cart, and visits to the plans, to run accounts and improve the catalogue. While you’re signed in, this is kept with your account.</p>
    </>
  );
}

/* ---------- Filters ---------- */

export function FiltersDialog() {
  const h = useHome();
  const { countFor } = h;
  const [s, setS] = useState(h.state);
  const [count, setCount] = useState(null);
  const [used, setUsed] = useState({ locations: [], events: [] });
  useEffect(() => { api.places().then(setUsed).catch(() => {}); }, []);
  const names = (list, now) => ['Any', ...new Set([...(now === 'Any' ? [] : [now]), ...list.map((x) => x.name)])].slice(0, 13);
  const groups = [['type', 'Image type', TYPES], ['mood', 'Mood', MOODS], ['format', 'Orientation', FORMATS],
    ['place', 'Place', names(used.locations, s.place)], ['event', 'Event', names(used.events, s.event)]].filter(([, , o]) => o.length > 1);
  useEffect(() => {
    let live = true;
    setCount(null);
    const t = setTimeout(() => countFor(s).then((n) => live && setCount(n)).catch(() => live && setCount(-1)), 120);
    return () => { live = false; clearTimeout(t); };
  }, [s, countFor]);
  return (
    <>
      <h2 id="dialogTitle">Filters</h2>
      <div id="options">
        {groups.map(([k, name, opts]) => (
          <fieldset key={k}>
            <legend>{name}</legend>
            {opts.map((o) => (
              <button type="button" key={o} className="pick" aria-pressed={s[k] === o} onClick={() => setS({ ...s, [k]: o })}>{o}</button>
            ))}
          </fieldset>
        ))}
      </div>
      <div className="line">
        <button type="button" id="resetF" onClick={() => setS({ ...s, type: 'All images', mood: 'Any', format: 'Any', place: 'Any', event: 'Any' })}>Reset filters</button>
        <button type="button" className="pill dark" id="apply" onClick={() => h.change(s)}>
          {count === null ? 'Counting…' : count < 0 ? 'Show images' : `Show ${plural(count, 'image')}`}
        </button>
      </div>
    </>
  );
}

/* ---------- Image preview ---------- */

const CROPS = [['Original', 0, 'original', 'wide'], ['Square', 1, 'square', 'square'], ['Story', 9 / 16, 'story', 'story'], ['Banner', 16 / 9, 'banner', 'wide']];

export function PreviewDialog({ item }) {
  const h = useHome();
  const [crop, setCrop] = useState(0);
  const [href, setHref] = useState('');
  const [failed, setFailed] = useState(false);
  const stage = useRef(null);
  const pic = useRef(null);
  const ratio = CROPS[crop][1] || item.width / item.height;

  // Fit the picture to the stage at the chosen crop (the design's crop()).
  const fit = useCallback(() => {
    const p = stage.current;
    const el = pic.current;
    if (!p || !el) return;
    const w = Math.max(40, Math.min(p.clientWidth - 40, (p.clientHeight - 118) * ratio));
    el.style.width = `${w}px`;
    el.style.height = `${w / ratio}px`;
  }, [ratio]);
  useLayoutEffect(() => {
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, [fit]);

  // The download: this crop of the watermarked preview, labelled like the design's.
  useEffect(() => {
    let live = true;
    let url = '';
    setHref('');
    setFailed(false);
    loadImage(item.preview).then(async (img) => {
      if (!live) return;
      const w = img.naturalWidth;
      const hh = img.naturalHeight;
      const r = CROPS[crop][1] || w / hh;
      const cw = Math.min(w, hh * r);
      const ch = Math.min(hh, w / r);
      const [px, py] = focusOf(item).split(' ').map(parseFloat);
      const can = document.createElement('canvas');
      can.width = Math.round(cw);
      can.height = Math.round(ch);
      const ctx = can.getContext('2d');
      ctx.drawImage(img, (w - cw) * px / 100, (hh - ch) * py / 100, cw, ch, 0, 0, can.width, can.height);
      ctx.font = `bold ${Math.max(11, Math.round(can.width / 27))}px Arial`;
      ctx.fillStyle = '#ffffffcc';
      ctx.shadowBlur = 4;
      ctx.shadowColor = '#000';
      ctx.fillText('AIStockBazar  /  Preview', can.width * 0.045, can.height * 0.93);
      url = await canvasUrl(can, 0.92);
      if (live) setHref(url); else URL.revokeObjectURL(url);
    }).catch(() => live && setFailed(true));
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [item, crop]);

  return (
    <>
      <div className="stage" ref={stage}>
        <img id="focus" ref={pic} src={item.preview} alt={item.title} onLoad={fit}
          style={{ objectPosition: focusOf(item), backgroundColor: item.color }} />
        <div className="stageTools">
          <Mini icon="zoom" label="Full screen" onClick={() => h.openBox(ZoomDialog, { item }, 'largeView')} />
          <Mini icon="compare" label={h.compare.list.includes(item.code) ? 'Remove from compare' : 'Compare'} onClick={() => h.toggleCompare(item)} />
          <Mini icon="share" label="Share image" onClick={() => h.share([item.code], item.title)} />
        </div>
      </div>
      <section className="details">
        <small>{item.category} · {item.typeLabel}</small>
        <h2 id="dialogTitle">{item.title}</h2>
        <p className="desc">{item.width} × {item.height} px · {item.code}</p>
        <h4>Preview a crop</h4>
        <div className="crops">
          {CROPS.map(([name], i) => <button type="button" key={name} className="pick" aria-pressed={crop === i} onClick={() => setCrop(i)}>{name}</button>)}
        </div>
        <div className="previewActions">
          <SaveButton item={item} full />
          <a className="pill dark" id="download" href={href || undefined} aria-disabled={href ? undefined : 'true'}
            onClick={() => href && track('preview_download', item.code, { detail: CROPS[crop][0] })}
            download={`AIStockBazar-${item.code}-${CROPS[crop][2]}.jpg`}>
            <Icon name="download" />{failed ? 'Preview unavailable' : 'Download preview'}
          </a>
        </div>
        <LicenceBox item={item} />
        <div className="detailExtras">
          <button type="button" className="related" onClick={() => { track('studio', item.code); h.closeBox(); h.useArt(item, CROPS[crop][3]); setTimeout(() => jumpTo('studio'), 30); }}>
            <Icon name="layout" />Try a layout
          </button>
          <button type="button" className="related" onClick={() => h.similar(item)}><Icon name="spark" />Find similar</button>
        </div>
        {item.tags.length > 0 && (
          <div className="tags" aria-label="Search by tag">
            {item.tags.slice(0, 6).map((t) => <button type="button" className="tag" key={t} onClick={() => h.change({ q: t })}>{t}</button>)}
          </div>
        )}
      </section>
    </>
  );
}

const EXT = { 'image/png': '.png', 'image/webp': '.webp', 'image/jpeg': '.jpg' };

/** Licensed originals: sign in, spend a credit once, then download any time. */
function LicenceBox({ item }) {
  const h = useHome();
  const { user, account, requireUser, refreshAccount } = useAuth();
  const [licensed, setLicensed] = useState(null); // null = checking
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');

  useEffect(() => {
    setMsg('');
    if (!user) { setLicensed(false); return undefined; }
    let live = true;
    setLicensed(null);
    authApi.licences({ codes: item.code, page_size: 1 })
      .then((r) => live && setLicensed(r.total > 0)).catch(() => live && setLicensed(false));
    return () => { live = false; };
  }, [user, item.code]);

  const fetchOriginal = async () => {
    const blob = await authApi.original(item.code);
    saveBlob(blob, `AIStockBazar-${item.code}${EXT[blob.type] || '.jpg'}`);
  };
  const run = (fn) => async () => {
    setBusy(true);
    setMsg('');
    try { await fn(); } catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  const license = run(async () => {
    const r = await authApi.license(item.code);
    setLicensed(true);
    await fetchOriginal();
    setMsg(r.spent ? `Licensed. ${plural(r.credits, 'credit')} left.` : 'Downloaded again.');
    refreshAccount().catch(() => {});
  });

  let text;
  let action = null;
  if (!user) {
    text = 'Need it without the watermark? License the full-resolution original with a plan or image pack.';
    action = <button type="button" className="pill outline" onClick={() => requireUser(() => {}, 'Sign in to license full-resolution originals.')}><Icon name="user" />Sign in to license</button>;
  } else if (licensed) {
    text = <span className="ok"><Icon name="check" />You’ve licensed this image.</span>;
    action = <button type="button" className="pill outline" disabled={busy} onClick={run(fetchOriginal)}><Icon name="download" />{busy ? 'Downloading…' : 'Download original'}</button>;
  } else if (licensed === null || !account) {
    text = 'Checking your licences…';
  } else if (account.credits > 0) {
    text = `Standard licence, full resolution, no watermark. Uses 1 of your ${plural(account.credits, 'credit')}.`;
    action = <button type="button" className="pill outline" disabled={busy} onClick={license}><Icon name="lock" />{busy ? 'Licensing…' : 'License and download'}</button>;
  } else if (user.staff) {
    text = 'You’re signed in with a team account. Licensing is for customer accounts.';
  } else {
    text = 'You have no download credits. Choose a plan or image pack to license originals.';
    action = <button type="button" className="pill outline" onClick={() => h.openBox(PricingDialog, {}, 'wide')}>See plans</button>;
  }
  return (
    <div className="licence">
      <p>{text}</p>
      <div className="licenceActions">
        {action}
        {!licensed && !user?.staff && (
          <button type="button" className="pill outline" onClick={() => h.addToCart(item)}>
            <Icon name="cart" />{h.cart.list.includes(item.code) ? 'View cart' : 'Add to cart'}
          </button>
        )}
      </div>
      {msg && <p role="status" className="note">{msg}</p>}
    </div>
  );
}

/* ---------- Style Match ---------- */

export function MatchDialog() {
  const h = useHome();
  const [pairs, setPairs] = useState(null);
  const [n, setN] = useState(0);
  const [picks, setPicks] = useState([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    (async () => {
      const wanted = MATCH_ROUNDS.flat();
      const found = await fetchCodes(wanted).catch(() => []);
      const have = new Set(found.map((i) => i.code));
      // Replace any curated image the catalogue no longer has with a random one.
      let spare = [];
      if (found.length < wanted.length) {
        spare = (await api.images({ sort: 'random', page_size: 12 }).catch(() => ({ items: [] }))).items
          .map(normalize).filter((i) => !have.has(i.code));
      }
      const byCode = new Map(found.map((i) => [i.code, i]));
      const rounds = MATCH_ROUNDS.map((pair) => pair.map((c) => byCode.get(c) || spare.shift()).filter(Boolean));
      if (live) setPairs(rounds.filter((p) => p.length === 2));
    })();
    return () => { live = false; };
  }, []);

  const choose = async (item) => {
    const next = [...picks.slice(0, n), item];
    setPicks(next);
    if (n < pairs.length - 1) { setN(n + 1); return; }
    setBusy(true);
    track('style_match', '', { detail: next.map((i) => i.title).join(', ') });
    try {
      const recs = (await api.recommend(next.map((i) => i.code), 9)).map(normalize);
      h.change({ personal: [...recs.slice(0, 6), ...next, ...recs.slice(6)].slice(0, 12) });
    } catch (e) {
      setBusy(false);
      h.notify(e.message);
    }
  };

  const total = pairs?.length || 3;
  return (
    <>
      <div className="eyebrow"><Icon name="spark" />Style Match</div>
      <h2 id="dialogTitle">Which image draws you in?</h2>
      <p className="desc">Choose one from each pair to get your own image collection.</p>
      <div className="choices">
        {(pairs?.[n] || [null, null]).map((item, i) => (item ? (
          <button type="button" className="choice" key={item.code} disabled={busy} onClick={() => choose(item)}>
            <Img item={item} /><span>{item.title}</span>
          </button>
        ) : <div className="choice" key={i} aria-hidden="true" />))}
      </div>
      <div className="line">
        <button type="button" id="back" onClick={() => (n ? setN(n - 1) : h.closeBox())}>{n ? 'Back' : 'Cancel'}</button>
        <span>{busy ? 'Finding your images…' : `Pick ${n + 1} of ${total}`}</span>
        <div className="steps">{Array.from({ length: total }, (_, i) => <i key={i} className={i <= n ? 'done' : ''} />)}</div>
      </div>
    </>
  );
}

/* ---------- Search by colour ---------- */

export function PaletteDialog() {
  const h = useHome();
  const [examples, setExamples] = useState([]);
  const [msg, setMsg] = useState('Or try a sample');
  const busy = useRef(false);
  useEffect(() => { fetchCodes(COLOUR_EXAMPLES).then(setExamples).catch(() => {}); }, []);

  const compare = async (file, item) => {
    if (busy.current) return;
    if (file && (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 20971520)) {
      setMsg('Choose a JPG, PNG or WebP smaller than 20 MB.');
      return;
    }
    busy.current = true;
    setMsg('Matching colours…');
    let url;
    try {
      // The reference is read here, in the browser; only its 216 colour counts are sent.
      const pic = item ? await loadImage(item.thumb) : await (async () => {
        const im = new Image();
        im.src = url = URL.createObjectURL(file);
        await im.decode();
        return im;
      })();
      const items = (await api.colourMatch(histogram(pic), item?.code)).map(normalize);
      track('colour_search', '', { value: items.length });
      h.change({ group: { title: 'Similar colours', items } });
    } catch {
      setMsg('Unable to read that image. Try another one.');
    } finally {
      if (url) URL.revokeObjectURL(url);
      busy.current = false;
    }
  };

  return (
    <>
      <h2 id="dialogTitle">Search by colour</h2>
      <p className="desc">Choose a reference image to find a similar palette. Your file stays on this device: only a summary of its colours is compared.</p>
      <label className="uploader">
        <Icon name="camera" />Choose a JPG, PNG or WebP
        <input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => e.target.files[0] && compare(e.target.files[0])} />
      </label>
      <p id="matchState" role="status">{msg}</p>
      <div className="examples">
        {examples.map((item) => (
          <button type="button" key={item.code} aria-label={`Match ${item.title}`} onClick={() => compare(null, item)}><Img item={item} /></button>
        ))}
      </div>
    </>
  );
}

/* ---------- Layout studio: choose any image ---------- */

export function ChooseArtDialog() {
  const h = useHome();
  const [items, setItems] = useState(null);
  const [page, setPage] = useState(1);
  const [more, setMore] = useState(false);
  useEffect(() => {
    let live = true;
    Promise.all([fetchCodes(h.saved.slice(0, 100)).catch(() => []), api.images({ page: 1, page_size: 60 })])
      .then(([saved, r]) => {
        if (!live) return;
        const seen = new Set(saved.map((i) => i.code));
        setItems([...saved, ...r.items.map(normalize).filter((i) => !seen.has(i.code))]);
        setMore(r.has_more);
      })
      .catch(() => live && setItems([]));
    return () => { live = false; };
  }, [h.saved]);
  const loadMore = async () => {
    const r = await api.images({ page: page + 1, page_size: 60 });
    setPage(page + 1);
    setMore(r.has_more);
    setItems((cur) => {
      const seen = new Set(cur.map((i) => i.code));
      return [...cur, ...r.items.map(normalize).filter((i) => !seen.has(i.code))];
    });
  };
  return (
    <>
      <h2 id="dialogTitle">Choose an image</h2>
      <p className="desc">{h.saved.length ? 'Your saved images appear first.' : 'Use any image from the catalogue.'}</p>
      <div className="libraryGrid">
        {(items || []).map((i) => (
          <button type="button" key={i.code} aria-label={i.title} onClick={() => { track('studio', i.code); h.useArt(i); h.closeBox(); }}><Img item={i} lazy /></button>
        ))}
      </div>
      {more && <div id="end"><button type="button" className="pill outline" onClick={loadMore}>Show more images</button></div>}
    </>
  );
}

/* ---------- Saved: export a moodboard ---------- */

export function MoodboardDialog() {
  const h = useHome();
  const surface = useRef(null);
  const [href, setHref] = useState('');
  const [error, setError] = useState('');
  const count = h.saved.length;

  useEffect(() => {
    let live = true;
    let url = '';
    (async () => {
      const items = await fetchCodes(h.saved.slice(0, 100));
      if (!live || !items.length) return;
      const cols = Math.min(4, items.length);
      const rows = Math.ceil(items.length / cols);
      const gap = 24;
      const tile = cols === 1 ? 760 : cols === 2 ? 630 : 440;
      const hh = Math.round(tile * 0.82);
      const c = surface.current;
      c.width = (tile + gap) * cols + gap;
      c.height = (hh + 67) * rows + 147;
      const ctx = c.getContext('2d');
      ctx.fillStyle = 'white';
      ctx.fillRect(0, 0, c.width, c.height);
      await document.fonts.ready;
      ctx.fillStyle = '#141516';
      ctx.font = 'bold 36px Archivo, sans-serif';
      ctx.fillText('AIStockBazar', gap, 63);
      ctx.font = '500 22px Archivo, sans-serif';
      ctx.textAlign = 'right';
      ctx.fillText('Moodboard  /  Preview only', c.width - gap, 61);
      ctx.textAlign = 'left';
      const pics = await Promise.all(items.map((i) => loadImage(i.src)));
      if (!live) return;
      items.forEach((item, i) => {
        const x = gap + (i % cols) * (tile + gap);
        const y = 102 + Math.floor(i / cols) * (hh + 67);
        paintImage(ctx, item, pics[i], x, y, tile, hh);
        ctx.fillStyle = '#1b1c1c';
        ctx.fillText(item.title, x, y + hh + 32, tile);
        ctx.fillStyle = '#0009';
        ctx.fillRect(x + 12, y + hh - 45, 116, 33);
        ctx.fillStyle = '#fff';
        ctx.fillText('Preview', x + 29, y + hh - 21);
      });
      url = await canvasUrl(c);
      if (live) setHref(url); else URL.revokeObjectURL(url);
    })().catch(() => live && setError('Could not load a saved image'));
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [h.saved]);

  return (
    <>
      <h2 id="dialogTitle">Your moodboard</h2>
      <p className="desc">{plural(count, 'saved image')} · JPEG for internal review</p>
      <canvas id="board" ref={surface} width="1" height="1" />
      <a className="dark pill" id="getBoard" href={href || undefined} aria-disabled={href ? undefined : 'true'} download="AIStockBazar-moodboard.jpg"
        onClick={() => href && track('moodboard', '', { value: count })}>
        <Icon name="download" />{error || 'Download moodboard'}
      </a>
    </>
  );
}
