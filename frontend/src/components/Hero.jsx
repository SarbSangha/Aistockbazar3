import { useEffect, useState } from 'react';
import Icon from '../icons';
import { FEATURES, TRY_TERMS, TYPES } from '../lib';
import { useHome } from '../pages/Home';
import { PaletteDialog } from './dialogs';

export default function Hero() {
  const h = useHome();
  const [slide, setSlide] = useState(0);
  const [q, setQ] = useState(h.state.q);
  const [type, setType] = useState(h.state.type);
  const [small, setSmall] = useState(() => matchMedia('(max-width:760px)').matches);

  // The box shows what the gallery is showing (as the design's render() does).
  useEffect(() => { setQ(h.state.q); setType(h.state.type); }, [h.state.q, h.state.type]);
  useEffect(() => {
    const mq = matchMedia('(max-width:760px)');
    const on = () => setSmall(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);

  const go = (i) => setSlide((i + FEATURES.length) % FEATURES.length);
  return (
    <section id="hero" aria-label="Featured images">
      <div id="slides">
        {FEATURES.map((f, i) => (
          <img key={f.code} className={`scene${i === slide ? ' show' : ''}`} src={f.src} alt={f.alt} aria-hidden={i !== slide}
            fetchPriority={i ? undefined : 'high'} />
        ))}
      </div>
      <div className="container feature">
        <div className="intro">
          <h1>India, in every <em>frame.</em></h1>
          <form id="search" role="search" onSubmit={(e) => { e.preventDefault(); h.change({ q: q.trim(), type }); }}>
            <label className="kind">
              <Icon name="picture" /><span>{type}</span><Icon name="down" />
              <select aria-label="Image type" value={type} onChange={(e) => setType(e.target.value)}>
                {TYPES.map((t) => <option key={t}>{t}</option>)}
              </select>
            </label>
            <input type="search" placeholder={small ? 'Search images…' : 'Search for people, places, festivals…'} aria-label="Search images"
              autoComplete="off" maxLength={90} value={q} onChange={(e) => setQ(e.target.value)} />
            <button type="button" id="palette" title="Search by image colour" aria-label="Search by image colour"
              onClick={() => h.openBox(PaletteDialog)}><Icon name="camera" /></button>
            <button id="go" aria-label="Search"><Icon name="search" /></button>
          </form>
          <div className="terms">
            <strong>Try</strong>
            {TRY_TERMS.map((t) => <button type="button" key={t} onClick={() => h.change({ q: t })}>{t}</button>)}
          </div>
        </div>
        <div className="heroFoot">
          <div id="dots" aria-label="Choose featured image">
            {FEATURES.map((f, i) => <button type="button" key={f.code} aria-label={f.place} aria-pressed={i === slide} onClick={() => go(i)} />)}
          </div>
          <div className="controls">
            <button type="button" id="where" onClick={() => h.previewCode(FEATURES[slide].code)}><Icon name="pin" /><span>{FEATURES[slide].place}</span></button>
            <button type="button" id="prev" className="circle" aria-label="Previous image" onClick={() => go(slide - 1)}><Icon name="left" /></button>
            <button type="button" id="next" className="circle" aria-label="Next image" onClick={() => go(slide + 1)}><Icon name="right" /></button>
          </div>
        </div>
      </div>
    </section>
  );
}
