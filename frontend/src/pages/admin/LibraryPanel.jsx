import { useCallback, useEffect, useRef, useState } from 'react';
import { adminApi, formatCount, formatINR, mediaUrl } from '../../api';
import Icon from './AdminIcon';
import ImageFields, { askAnyway, needsRelease, validate } from './ImageFields';

const PAGE = 30;

export default function LibraryPanel({ categories, reloadCategories, refreshKey, notify, onUnauthorized }) {
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('all');
  const [category, setCategory] = useState('');
  const [data, setData] = useState({ items: [], total: 0, page: 0, has_more: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState(null);
  const seq = useRef(0);
  const [picked, setPicked] = useState(() => new Set());
  const [saving, setSaving] = useState(null); // { done, total } while many are changed

  const fail = useCallback((e) => {
    if (e.status === 401) onUnauthorized();
    setError(e.message);
  }, [onUnauthorized]);

  const load = useCallback(async (page = 1) => {
    const mine = ++seq.current;
    setLoading(true); setError('');
    try {
      const res = await adminApi.images({ q: query, ...(status === 'review' ? { status: 'all', review: true } : { status }), category, page, page_size: PAGE, sort: query ? 'relevance' : 'newest' });
      if (mine !== seq.current) return;
      setData((prev) => ({ ...res, items: page === 1 ? res.items : [...prev.items, ...res.items] }));
    } catch (e) {
      if (mine === seq.current) fail(e);
    } finally {
      if (mine === seq.current) setLoading(false);
    }
  }, [query, status, category, fail]);

  useEffect(() => { load(1); }, [load, refreshKey]);
  useEffect(() => { setPicked(new Set()); }, [query, status, category]);


  const replace = (img) => setData((d) => ({ ...d, items: d.items.map((x) => (x.code === img.code ? img : x)) }));

  const chosen = data.items.filter((img) => picked.has(img.code));
  const pick = (code) => setPicked((old) => { const next = new Set(old); if (!next.delete(code)) next.add(code); return next; });

  /** Publish or hide every ticked image. What fails stays ticked. */
  const setMany = async (to) => {
    const queue = chosen.filter((img) => img.status !== to);
    const total = queue.length;
    let done = 0;
    let problem = null;
    const faces = to === 'published' ? queue.filter(needsRelease) : [];
    if (faces.length && !askAnyway(faces.length)) return;
    setSaving({ done, total }); setError('');
    const worker = async () => {
      while (queue.length) {
        const img = queue.shift();
        try {
          replace(await adminApi.update(img.code, { status: to, publish_anyway: to === 'published' }));
          done += 1;
          setPicked((old) => { const next = new Set(old); next.delete(img.code); return next; });
          setSaving({ done, total });
        } catch (e) {
          problem = e;
          if (e.status === 401) queue.length = 0;
        }
      }
    };
    await Promise.all([worker(), worker(), worker()]);
    setSaving(null);
    if (done) {
      const one = done === 1;
      notify(to === 'published' ? `${done} image${one ? ' is' : 's are'} live` : `${done} image${one ? ' is now a draft' : 's are now drafts'}`);
    }
    if (problem) fail(problem);
    else setPicked(new Set());
  };

  const toggleStatus = async (img) => {
    const publish = img.status !== 'published';
    if (publish && needsRelease(img) && !askAnyway()) return;
    try {
      const next = await adminApi.update(img.code, { status: publish ? 'published' : 'draft', publish_anyway: publish });
      replace(next);
      notify(next.status === 'published' ? `${next.code} is live` : `${next.code} is now a draft`);
    } catch (e) { fail(e); }
  };

  const remove = async (img) => {
    try {
      await adminApi.remove(img.code);
      setData((d) => ({ ...d, total: d.total - 1, items: d.items.filter((x) => x.code !== img.code) }));
      notify(`Deleted ${img.code}`);
    } catch (e) { fail(e); }
  };

  return (
    <div className="col g16">
      <div className="row g12 lib-filters">
        <form className="grow row g8" role="search" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); }}>
          <input className="input" type="search" placeholder="Search title, tag or code" value={q}
            onChange={(e) => { setQ(e.target.value); if (!e.target.value) setQuery(''); }} aria-label="Search images" />
          <button className="btn" type="submit"><Icon name="search" />Search</button>
        </form>
        <div className="selwrap">
          <select className="input select" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Visibility">
            <option value="all">All images</option>
            <option value="published">Published</option>
            <option value="draft">Drafts</option>
            <option value="review">Needs a look</option>
          </select>
          <Icon name="chevron" />
        </div>
        <div className="selwrap">
          <select className="input select" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
            <option value="">All categories</option>
            {(categories || []).map((c) => <option key={c.slug} value={c.slug}>{c.name}</option>)}
          </select>
          <Icon name="chevron" />
        </div>
      </div>

      <p className="t-sm muted" aria-live="polite">{loading && !data.items.length ? 'Loading…' : `${formatCount(data.total)} image${data.total === 1 ? '' : 's'}`}</p>
      {error && <div className="alert" role="alert"><Icon name="alert" /><span>{error}</span></div>}

      {data.items.length > 0 && (
        <div className="row g12 lib-many">
          <label className="checkrow">
            <input type="checkbox" checked={chosen.length === data.items.length} disabled={!!saving}
              ref={(el) => { if (el) el.indeterminate = chosen.length > 0 && chosen.length < data.items.length; }}
              onChange={() => setPicked(chosen.length === data.items.length ? new Set() : new Set(data.items.map((i) => i.code)))} />
            <span>{chosen.length ? `${chosen.length} selected` : `Select all ${data.items.length} shown`}</span>
          </label>
          {saving ? <span className="t-sm muted" role="status">Saving {saving.done} of {saving.total}…</span> : chosen.length > 0 && (
            <>
              <button type="button" className="btn btn-sm btn-primary" disabled={chosen.every((i) => i.status === 'published')}
                onClick={() => setMany('published')}>Publish selected</button>
              <button type="button" className="btn btn-sm" disabled={chosen.every((i) => i.status === 'draft')}
                onClick={() => setMany('draft')}>Make drafts</button>
            </>
          )}
        </div>
      )}

      <div className="admin-card lib-list">
        {data.items.map((img) => (
          <LibraryRow key={img.code} img={img} picked={picked.has(img.code)} onPick={() => pick(img.code)} busy={!!saving}
            onEdit={() => setEditing(img)} onToggle={() => toggleStatus(img)} onDelete={() => remove(img)} />
        ))}
        {!loading && !data.items.length && <p className="t-sm muted" style={{ padding: 24 }}>No images match.</p>}
      </div>

      {data.has_more && (
        <button type="button" className="btn" style={{ alignSelf: 'center' }} disabled={loading} onClick={() => load(data.page + 1)}>
          {loading ? <><span className="spinner dark" />Loading…</> : 'Load more'}
        </button>
      )}

      {editing && (
        <EditModal img={editing} categories={categories} reloadCategories={reloadCategories} onUnauthorized={onUnauthorized}
          onClose={() => setEditing(null)}
          onSaved={(img) => { replace(img); setEditing(null); notify(`Saved ${img.code}`); }} />
      )}
    </div>
  );
}

function LibraryRow({ img, picked, onPick, busy, onEdit, onToggle, onDelete }) {
  const [confirming, setConfirming] = useState(false);
  useEffect(() => {
    if (!confirming) return undefined;
    const t = setTimeout(() => setConfirming(false), 6000);
    return () => clearTimeout(t);
  }, [confirming]);

  return (
    <div className="lib-row">
      <input type="checkbox" className="lib-pick" checked={picked} disabled={busy} onChange={onPick} aria-label={`Select ${img.title}`} />
      <img className="lib-thumb" src={mediaUrl(img.thumb_url)} alt="" loading="lazy" style={{ backgroundColor: img.color }} />
      <div className="grow" style={{ minWidth: 0 }}>
        <p className="medium lib-title">{img.title}</p>
        <p className="t-meta">
          {img.code} · {img.category} · {img.kind} · {img.width} × {img.height}
          {img.location && ` · ${img.location}`}{img.event && ` · ${img.event}`}
          {img.tags.length > 0 && <> · {img.tags.slice(0, 4).join(', ')}{img.tags.length > 4 ? '…' : ''}</>}
        </p>
        {(img.to_check?.length > 0 || needsRelease(img)) && (
          <p className="t-meta err-text">{[...(img.to_check || []), ...(needsRelease(img) ? ['Recognisable person, no signed release'] : [])].join('. ')}</p>
        )}
      </div>
      <span className="lib-price mono">{formatINR(img.price_inr)}</span>
      <span className={`badge ${img.status === 'published' ? 'b-accent' : 'b-neutral'}`}>
        {img.status === 'published' ? 'Published' : 'Draft'}
      </span>
      <div className="row g4 lib-actions">
        <button type="button" className="btn btn-sm btn-ghost" onClick={onEdit}><Icon name="edit" />Edit</button>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onToggle}>
          {img.status === 'published' ? 'Unpublish' : 'Publish'}
        </button>
        {confirming ? (
          <button type="button" className="btn btn-sm btn-danger" onClick={onDelete}>Confirm delete</button>
        ) : (
          <button type="button" className="icon-btn" aria-label={`Delete ${img.code}`} onClick={() => setConfirming(true)}>
            <Icon name="trash" />
          </button>
        )}
      </div>
    </div>
  );
}

function EditModal({ img, categories, reloadCategories, onClose, onSaved, onUnauthorized }) {
  const [fields, setFields] = useState({
    title: img.title, category: img.category_slug, description: img.description, tags: img.tags,
    kind: img.kind, price_inr: img.price_inr, model_released: img.model_released, status: img.status, moods: img.moods || [],
    people: !!img.people, location: img.location || '', event: img.event || '',
  });
  const [errors, setErrors] = useState({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = ''; };
  }, [onClose]);

  const save = async (e) => {
    e.preventDefault();
    const errs = validate(fields);
    setErrors(errs);
    if (Object.keys(errs).length) return;
    const newly = fields.status === 'published' && needsRelease(fields) && !(img.status === 'published' && needsRelease(img));
    if (newly && !askAnyway()) return;
    setSaving(true); setError('');
    try {
      onSaved(await adminApi.update(img.code, {
        ...fields, title: fields.title.trim(), description: fields.description.trim(), price_inr: Number(fields.price_inr), publish_anyway: newly,
      }));
    } catch (err) {
      if (err.status === 401) onUnauthorized();
      setError(err.message);
      setSaving(false);
    }
  };

  return (
    <div className="overlay" role="dialog" aria-modal="true" aria-labelledby="edit-h">
      <div className="scrim" onClick={onClose} />
      <form className="modal edit-modal" onSubmit={save}>
        <div className="row between">
          <div className="row g12">
            <img className="lib-thumb" src={mediaUrl(img.thumb_url)} alt="" />
            <div>
              <h2 id="edit-h" className="t-h3">Edit image</h2>
              <p className="t-meta">{img.code} · {img.width} × {img.height} px · {formatCount(img.downloads)} downloads</p>
            </div>
          </div>
          <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}><Icon name="close" /></button>
        </div>
        {error && <div className="alert" role="alert"><Icon name="alert" /><span>{error}</span></div>}
        <ImageFields idp="edit" value={fields} onChange={setFields} categories={categories}
          onCategoryCreated={reloadCategories} errors={errors} disabled={saving} />
        <div className="row g8" style={{ justifyContent: 'flex-end' }}>
          <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? <><span className="spinner" />Saving…</> : 'Save changes'}
          </button>
        </div>
      </form>
    </div>
  );
}
