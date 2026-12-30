import { useState } from 'react';
import { adminApi } from '../../api';
import Icon from './AdminIcon';
import TagInput from './TagInput';

export const KIND_OPTIONS = [
  { value: 'photo', label: 'Photo' },
  { value: 'vector', label: 'Vector' },
  { value: 'illustration', label: 'Illustration' },
];

export const EMPTY_FIELDS = {
  title: '', category: '', description: '', tags: [], kind: 'photo',
  price_inr: 999, model_released: false, status: 'published', moods: [],
  people: false, to_check: [], location: '', event: '',
};

// The site's Mood filter and Style Match use these; tick the ones a picture fits.
export const MOOD_OPTIONS = ['warm', 'calm', 'bright'];

export function MoodPicker({ value = [], onChange, labelledBy }) {
  const toggle = (m) => onChange(value.includes(m) ? value.filter((x) => x !== m) : MOOD_OPTIONS.filter((x) => x === m || value.includes(x)));
  return (
    <div className="row g8" role="group" aria-labelledby={labelledBy} style={{ flexWrap: 'wrap' }}>
      {MOOD_OPTIONS.map((m) => (
        <button key={m} type="button" className={`chip chip-sm ${value.includes(m) ? 'is-active' : ''}`} aria-pressed={value.includes(m)}
          onClick={() => toggle(m)}>{m[0].toUpperCase() + m.slice(1)}</button>
      ))}
    </div>
  );
}

/** Field-level problems, keyed by field name. Empty object = ready to save. */
export function validate(f) {
  const errs = {};
  const title = f.title.trim();
  if (title.length < 3) errs.title = 'At least 3 characters';
  else if (title.length > 200) errs.title = 'At most 200 characters';
  if (!f.category) errs.category = 'Pick a category';
  const price = Number(f.price_inr);
  if (f.price_inr === '' || !Number.isInteger(price) || price < 0) errs.price_inr = 'A whole number, 0 or more';
  return errs;
}

export function titleFromFilename(name) {
  const stem = name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim();
  const t = stem.charAt(0).toUpperCase() + stem.slice(1);
  return t.length >= 3 ? t.slice(0, 200) : `Image ${t}`.trim();
}

export function CategorySelect({ id, value, onChange, categories, onCreated, error, allowEmpty = true }) {
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  const create = async () => {
    if (name.trim().length < 2) return setErr('At least 2 characters');
    setBusy(true); setErr('');
    try {
      const cat = await adminApi.createCategory(name.trim());
      await onCreated?.();
      onChange(cat.slug);
      setAdding(false); setName('');
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  if (adding) {
    return (
      <div className="col g6">
        <div className="row g8">
          <input className={`input ${err ? 'is-error' : ''}`} autoFocus placeholder="New category name" value={name}
            onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), create())}
            aria-label="New category name" />
          <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={create}>Add</button>
          <button type="button" className="btn btn-sm btn-ghost" onClick={() => { setAdding(false); setErr(''); }}>Cancel</button>
        </div>
        {err && <p className="help err">{err}</p>}
      </div>
    );
  }

  return (
    <div className="selwrap">
      <select id={id} className={`input select ${error ? 'is-error' : ''}`} value={value}
        onChange={(e) => (e.target.value === '__new' ? setAdding(true) : onChange(e.target.value))}>
        {allowEmpty && <option value="">Choose a category…</option>}
        {(categories || []).map((c) => <option key={c.slug} value={c.slug}>{c.name}</option>)}
        <option value="__new">+ New category…</option>
      </select>
      <Icon name="chevron" />
    </div>
  );
}

function Field({ label, htmlFor, error, required, hint, children, className = '' }) {
  return (
    <div className={`field ${className}`}>
      <label className="t-label" htmlFor={htmlFor}>
        {label}{required && <span className="req" aria-hidden="true"> *</span>}
      </label>
      {children}
      {error ? <p className="help err">{error}</p> : hint ? <p className="help">{hint}</p> : null}
    </div>
  );
}

/** The details every image needs. `idp` keeps ids unique when many forms are on the page. */
export default function ImageFields({ idp, value, onChange, categories, onCategoryCreated, errors = {}, disabled }) {
  const set = (k) => (v) => onChange({ ...value, [k]: v });
  const ev = (k) => (e) => set(k)(e.target.value);

  return (
    <fieldset className="imgfields" disabled={disabled}>
      <Field label="Title" htmlFor={`${idp}-title`} error={errors.title} required className="span2">
        <input id={`${idp}-title`} className={`input ${errors.title ? 'is-error' : ''}`} value={value.title}
          maxLength={200} onChange={ev('title')} placeholder="e.g. Lighting diyas for Diwali" />
      </Field>
      <Field label="Category" htmlFor={`${idp}-cat`} error={errors.category} required>
        <CategorySelect id={`${idp}-cat`} value={value.category} onChange={set('category')} categories={categories}
          onCreated={onCategoryCreated} error={errors.category} />
      </Field>
      <Field label="Type" htmlFor={`${idp}-kind`}>
        <div className="selwrap">
          <select id={`${idp}-kind`} className="input select" value={value.kind} onChange={ev('kind')}>
            {KIND_OPTIONS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
          </select>
          <Icon name="chevron" />
        </div>
      </Field>
      <div className="field span2">
        <span className="t-label" id={`${idp}-moods`}>Moods</span>
        <MoodPicker labelledBy={`${idp}-moods`} value={value.moods || []} onChange={set('moods')} />
        <p className="help">The Warm, Calm and Bright choices in Filters</p>
      </div>
      <Field label="Tags" htmlFor={`${idp}-tags`} hint="Buyers find images by these words" className="span2">
        <TagInput id={`${idp}-tags`} value={value.tags} onChange={set('tags')} />
      </Field>
      <Field label="Description" htmlFor={`${idp}-desc`} className="span2">
        <textarea id={`${idp}-desc`} className="input" rows={2} style={{ minHeight: 64 }} value={value.description}
          onChange={ev('description')} placeholder="Setting, clothing, light: what the title does not say" />
      </Field>
      <Field label="Place" htmlFor={`${idp}-place`}>
        <input id={`${idp}-place`} className="input" maxLength={120} value={value.location} onChange={ev('location')} placeholder="e.g. Jaipur, Rajasthan" />
      </Field>
      <Field label="Event" htmlFor={`${idp}-event`}>
        <input id={`${idp}-event`} className="input" maxLength={120} value={value.event} onChange={ev('event')} placeholder="e.g. Diwali 2026" />
      </Field>
      <Field label="Price (₹)" htmlFor={`${idp}-price`} error={errors.price_inr} required>
        <input id={`${idp}-price`} className={`input ${errors.price_inr ? 'is-error' : ''}`} type="number" min="0" step="1"
          inputMode="numeric" value={value.price_inr} onChange={ev('price_inr')} />
      </Field>
      <Field label="Visibility" htmlFor={`${idp}-status`}>
        <div className="selwrap">
          <select id={`${idp}-status`} className="input select" value={value.status} onChange={ev('status')}>
            <option value="published">Published: on the site</option>
            <option value="draft">Draft: hidden</option>
          </select>
          <Icon name="chevron" />
        </div>
      </Field>
      <label className="checkrow span2">
        <input type="checkbox" checked={value.people} onChange={(e) => set('people')(e.target.checked)} />
        <span>Shows a recognisable person <span className="muted">(stays a draft until released, unless you say otherwise)</span></span>
      </label>
      <label className="checkrow span2">
        <input type="checkbox" checked={value.model_released} onChange={(e) => set('model_released')(e.target.checked)} />
        <span>Model released <span className="muted">(signed release from every recognisable person)</span></span>
      </label>
    </fieldset>
  );
}

/** Asked before a recognisable person goes live without a signed release. */
export const askAnyway = (n = 1) => window.confirm(
  `${n === 1 ? 'This image shows' : `${n} images show`} a recognisable person and no signed release is ticked.\n\nPublish anyway? Buyers may not use ${n === 1 ? 'it' : 'them'} in adverts without a release.`);
export const needsRelease = (f) => f.people && !f.model_released;
