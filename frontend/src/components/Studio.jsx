import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import Icon from '../icons';
import { canvasUrl, loadImage, normalize, paintImage, STUDIO_POOL } from '../lib';
import { useHome } from '../pages/Home';
import { ChooseArtDialog } from './dialogs';
import { Img } from './Library';

const LAYOUTS = { wide: [1280, 720], story: [720, 1280], square: [1000, 1000] };
const LAYOUT_NAMES = [['wide', 'Banner'], ['square', 'Square'], ['story', 'Story']];

/** Break a headline into lines that fit `width` (long words are split by character, as in the design). */
function lines(ctx, headline, width) {
  const parts = [];
  let line = '';
  for (const word of headline.trim().split(/\s+/)) {
    if (ctx.measureText(`${line} ${word}`.trim()).width > width && line) { parts.push(line); line = ''; }
    if (line) line += ' ';
    for (const ch of word) {
      if (ctx.measureText(line + ch).width > width) { parts.push(line); line = ''; }
      line += ch;
    }
  }
  if (line) parts.push(line);
  return parts;
}

/** The Layout studio: an image, your headline and a format, drawn on one canvas that is also the download. */
export default function Studio() {
  const h = useHome();
  const { notify } = h;
  const { item, layout } = h.art;
  const [words, setWords] = useState('The road to Rajasthan');
  const [position, setPosition] = useState(0); // 0 bottom, 1 top, 2 centre
  const [pool, setPool] = useState([]);
  const [href, setHref] = useState('');
  const canvas = useRef(null);
  const revision = useRef(0);

  useEffect(() => {
    api.images({ codes: STUDIO_POOL.join(','), page_size: STUDIO_POOL.length })
      .then((r) => setPool(STUDIO_POOL.map((c) => r.items.find((i) => i.code === c)).filter(Boolean).map(normalize)))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!item) return undefined;
    const token = ++revision.current;
    setHref('');
    (async () => {
      let pic;
      try {
        pic = await loadImage(item.src);
        await document.fonts.ready;
      } catch {
        if (token === revision.current) notify('This image could not be loaded. Try another one.');
        return;
      }
      if (token !== revision.current) return;
      const [w, hgt] = LAYOUTS[layout];
      const c = canvas.current;
      c.width = w;
      c.height = hgt;
      const ctx = c.getContext('2d');
      paintImage(ctx, item, pic, 0, 0, w, hgt);
      const top = position === 1;
      const center = position === 2;
      const y = center ? 0.5 : top ? 0.09 : 0.83;
      const margin = w * 0.064;
      const copy = words.trim();
      const mask = ctx.createLinearGradient(0, 0, 0, hgt);
      if (center) { mask.addColorStop(0, '#0001'); mask.addColorStop(0.5, '#0009'); mask.addColorStop(1, '#0004'); }
      else { mask.addColorStop(0, top ? '#000b' : '#0000'); mask.addColorStop(0.52, '#0002'); mask.addColorStop(1, top ? '#0004' : '#000c'); }
      if (copy) { ctx.fillStyle = mask; ctx.fillRect(0, 0, w, hgt); }
      let font = w * (layout === 'wide' ? 0.076 : 0.1);
      let wrapped;
      do {
        ctx.font = `bold ${font}px Archivo, sans-serif`;
        wrapped = lines(ctx, copy, w * (center ? 0.83 : layout === 'wide' ? 0.6 : 0.85));
        if (wrapped.length * font * 1.04 < hgt * 0.53) break;
        font -= 3;
      } while (font > 22);
      const height = font * 1.04;
      const start = hgt * y - (top ? 0 : center ? 0.5 : 1) * height * wrapped.length;
      ctx.textAlign = center ? 'center' : 'left';
      ctx.textBaseline = 'top';
      ctx.fillStyle = '#fff';
      ctx.shadowColor = '#0005';
      ctx.shadowBlur = 8;
      wrapped.forEach((line, i) => ctx.fillText(line, center ? w / 2 : margin, start + height * i));
      ctx.font = `600 ${Math.round(Math.min(w, hgt) * 0.029)}px Archivo, sans-serif`;
      ctx.textAlign = 'left';
      ctx.shadowColor = '#000b';
      ctx.fillText('AIStockBazar   /   Preview', margin, hgt * 0.916);
      c.setAttribute('aria-label', `${item.title} · ${copy || 'Image preview'}`);
      try {
        const url = await canvasUrl(c);
        if (token === revision.current) setHref(url); else URL.revokeObjectURL(url);
      } catch { /* export failed: the download stays disabled */ }
    })();
    return undefined;
  }, [item, layout, words, position, notify]);

  useEffect(() => () => { if (href) URL.revokeObjectURL(href); }, [href]);

  // The design's thumbnail row: five fixed picks, with the chosen image replacing the fifth when it isn't one of them.
  const thumbs = [...pool];
  if (item && !thumbs.some((t) => t.code === item.code)) thumbs.splice(Math.min(4, thumbs.length), thumbs.length >= 5 ? 1 : 0, item);

  return (
    <section id="studio" className="container studio" aria-labelledby="studioTitle">
      <div className="editPanel">
        <div className="kicker"><Icon name="layout" />Layout studio</div>
        <h2 id="studioTitle">Try your headline.</h2>
        <p className="desc">See how an image works with your words before you choose it.</p>
        <label className="copyLabel" htmlFor="headline">Headline</label>
        <input id="headline" type="text" value={words} placeholder="Add your own headline" maxLength={55} autoComplete="off"
          onChange={(e) => setWords(e.target.value)} />
        <div className="formatRow" aria-label="Choose layout">
          {LAYOUT_NAMES.map(([id, name]) => (
            <button type="button" key={id} aria-pressed={layout === id} onClick={() => h.useArt(item, id)}>{name}</button>
          ))}
        </div>
        <div className="studioBtns">
          <button type="button" id="swapText" className="pill outline" onClick={() => setPosition((p) => (p + 1) % 3)}><Icon name="align" />Move text</button>
          <a className="pill dark" id="layoutDownload" href={href || undefined} aria-disabled={href ? undefined : 'true'}
            download={item ? `AIStockBazar-${layout}-${item.code}.jpg` : undefined}><Icon name="download" />Save preview</a>
        </div>
      </div>
      <div className="stagePanel">
        <div className="artboard"><canvas id="art" ref={canvas} width="1280" height="720" aria-label="Layout preview with your headline" /></div>
        <div className="selector">
          <div id="thumbs" aria-label="Try another image">
            {thumbs.map((t) => (
              <button type="button" key={t.code} aria-label={`Use ${t.title}`} aria-pressed={item?.code === t.code} onClick={() => h.useArt(t)}>
                <Img item={t} />
              </button>
            ))}
          </div>
          <button type="button" id="chooseArt" className="moreArt" title="Choose any image" aria-label="Choose any image"
            onClick={() => h.openBox(ChooseArtDialog, {}, 'wide')}><Icon name="All" /></button>
        </div>
      </div>
    </section>
  );
}
