import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { adminApi } from '../../api';
import Icon from './AdminIcon';
import TagInput from './TagInput';
import ImageFields, { CategorySelect, EMPTY_FIELDS, KIND_OPTIONS, MoodPicker, titleFromFilename, validate } from './ImageFields';

const PARALLEL = 2;
// Past this many files the page lists them compactly: no previews or per-image forms,
// every file takes the batch details, so thousands can be queued without freezing the browser.
const BULK = 40;
const SHOW_WAITING = 100;
let nextId = 1;

const fmtSize = (b) => (b > 1024 * 1024 ? `${(b / 1024 / 1024).toFixed(1)} MB` : `${Math.ceil(b / 1024)} KB`);

export default function UploadPanel({ session, categories, reloadCategories, onUploaded, onUnauthorized }) {
  const [items, setItems] = useState([]);
  const [defaults, setDefaults] = useState({ category: '', tags: [], moods: [], kind: 'photo', price_inr: 999, model_released: false, status: 'published' });
  const [dragging, setDragging] = useState(false);
  const [running, setRunning] = useState(false);
  const [showErrors, setShowErrors] = useState(false);
  const inputRef = useRef(null);
  const itemsRef = useRef(items);
  itemsRef.current = items;
  const bulk = items.length > BULK;

  const patch = (id, change) => setItems((list) => list.map((it) => (it.id === id ? { ...it, ...change } : it)));

  const addFiles = (fileList) => {
    const maxBytes = session.max_upload_mb * 1024 * 1024;
    const added = Array.from(fileList).map((file) => {
      let problem = null;
      if (!session.types.includes(file.type)) problem = 'Only JPEG, PNG or WebP files';
      else if (file.size > maxBytes) problem = `Larger than ${session.max_upload_mb} MB`;
      return {
        id: nextId++,
        file,
        fields: { ...EMPTY_FIELDS, ...defaults, tags: [...defaults.tags], moods: [...defaults.moods], title: titleFromFilename(file.name) },
        state: problem ? 'rejected' : 'ready',
        progress: 0,
        error: problem,
        result: null,
      };
    });
    setItems((list) => [...list, ...added]);
  };

  const remove = (id) => setItems((list) => list.filter((x) => x.id !== id));
  const removeWhere = (test) => setItems((list) => list.filter((x) => !test(x)));

  // In a bulk batch every file uses the batch details as they are now, titled from its file name.
  const fieldsFor = (it) => (bulk
    ? { ...EMPTY_FIELDS, ...defaults, tags: [...defaults.tags], moods: [...defaults.moods], title: titleFromFilename(it.file.name) }
    : it.fields);

  const applyDefaults = () => setItems((list) => list.map((it) => (
    it.state === 'ready' || it.state === 'error'
      ? { ...it, fields: { ...it.fields, ...defaults, tags: [...new Set([...it.fields.tags, ...defaults.tags])], moods: [...new Set([...it.fields.moods, ...defaults.moods])] } }
      : it
  )));

  const pending = items.filter((it) => it.state === 'ready' || it.state === 'error');

  // Closing or reloading the tab would drop files that are not uploaded yet.
  const unsaved = running || pending.length > 0;
  useEffect(() => {
    if (!unsaved) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ''; };
    // In-app links (header, footer) change the page without unloading it; ask first.
    const guard = (e) => {
      const a = e.target.closest?.('a[href]');
      if (!a || a.target === '_blank' || a.closest('.upitem')) return;
      if (!window.confirm('Leave this page? Images that are not uploaded yet will be lost.')) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    window.addEventListener('beforeunload', warn);
    document.addEventListener('click', guard, true);
    return () => {
      window.removeEventListener('beforeunload', warn);
      document.removeEventListener('click', guard, true);
    };
  }, [unsaved]);
  const invalid = pending.filter((it) => Object.keys(validate(fieldsFor(it))).length);
  const done = items.filter((it) => it.state === 'done' || it.state === 'exists');

  const uploadOne = async (it) => {
    patch(it.id, { state: 'uploading', progress: 0, error: null });
    const f = fieldsFor(it);
    try {
      const result = await adminApi.upload(it.file, {
        title: f.title.trim(), category: f.category, description: f.description.trim(), tags: f.tags,
        kind: f.kind, price_inr: Number(f.price_inr), model_released: f.model_released, status: f.status, moods: f.moods,
      }, bulk ? undefined : (p) => patch(it.id, { progress: p }));
      patch(it.id, { state: 'done', progress: 1, result });
      return true;
    } catch (e) {
      if (e.status === 401) onUnauthorized();
      // 409: the same file is already in the catalogue, so a re-dropped folder simply carries on.
      patch(it.id, e.status === 409 ? { state: 'exists', error: e.message } : { state: 'error', error: e.message });
      return false;
    }
  };

  const uploadAll = async () => {
    setShowErrors(true);
    if (invalid.length) {
      if (bulk) {
        document.getElementById('defaults-h')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        return;
      }
      document.getElementById(`up-${invalid[0].id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    setRunning(true);
    const queue = [...pending];
    let ok = 0;
    const worker = async () => {
      while (queue.length) {
        const it = queue.shift();
        const current = itemsRef.current.find((x) => x.id === it.id);
        if (current && await uploadOne(current)) ok += 1;
      }
    };
    await Promise.all(Array.from({ length: PARALLEL }, worker));
    setRunning(false);
    if (ok) onUploaded(ok);
  };

  return (
    <div className="col g24">
      <div className={`dropzone ${dragging ? 'is-over' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files); }}>
        <span className="dz-icon"><Icon name="upload" size="lg" /></span>
        <p className="t-h3">Drop images here</p>
        <p className="t-sm muted">JPEG, PNG or WebP, up to {session.max_upload_mb} MB each. Select as many as you like.</p>
        <button type="button" className="btn btn-primary" onClick={() => inputRef.current?.click()}>
          <Icon name="plus" />Choose files
        </button>
        <input ref={inputRef} type="file" multiple accept={session.types.join(',')} hidden
          onChange={(e) => { addFiles(e.target.files); e.target.value = ''; }} />
      </div>

      <section className="admin-card col g16" aria-labelledby="defaults-h">
        <div className="row between g16" style={{ flexWrap: 'wrap' }}>
          <div>
            <h2 id="defaults-h" className="t-h3">Details for this batch</h2>
            <p className="t-sm muted">{bulk
              ? `With more than ${BULK} files, every image gets these details and a title from its file name.`
              : 'New files start with these. Change any image below on its own.'}</p>
          </div>
          {!bulk && (
            <button type="button" className="btn btn-sm" disabled={!pending.length} onClick={applyDefaults}>
              Apply to {pending.length || ''} waiting image{pending.length === 1 ? '' : 's'}
            </button>
          )}
        </div>
        <div className="defaults-grid">
          <div className="field">
            <label className="t-label" htmlFor="def-cat">Category</label>
            <CategorySelect id="def-cat" value={defaults.category} categories={categories} onCreated={reloadCategories}
              onChange={(v) => setDefaults((d) => ({ ...d, category: v }))} />
          </div>
          <div className="field">
            <label className="t-label" htmlFor="def-kind">Type</label>
            <div className="selwrap">
              <select id="def-kind" className="input select" value={defaults.kind}
                onChange={(e) => setDefaults((d) => ({ ...d, kind: e.target.value }))}>
                {KIND_OPTIONS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
              </select>
              <Icon name="chevron" />
            </div>
          </div>
          <div className="field">
            <label className="t-label" htmlFor="def-price">Price (₹)</label>
            <input id="def-price" className="input" type="number" min="0" step="1" value={defaults.price_inr}
              onChange={(e) => setDefaults((d) => ({ ...d, price_inr: e.target.value }))} />
          </div>
          <div className="field">
            <label className="t-label" htmlFor="def-status">Visibility</label>
            <div className="selwrap">
              <select id="def-status" className="input select" value={defaults.status}
                onChange={(e) => setDefaults((d) => ({ ...d, status: e.target.value }))}>
                <option value="published">Published</option>
                <option value="draft">Draft</option>
              </select>
              <Icon name="chevron" />
            </div>
          </div>
          <div className="field span-all">
            <label className="t-label" htmlFor="def-tags">Tags</label>
            <TagInput id="def-tags" value={defaults.tags} onChange={(tags) => setDefaults((d) => ({ ...d, tags }))} />
          </div>
          <div className="field span-all">
            <span className="t-label" id="def-moods">Moods</span>
            <MoodPicker labelledBy="def-moods" value={defaults.moods} onChange={(moods) => setDefaults((d) => ({ ...d, moods }))} />
          </div>
          <label className="checkrow span-all">
            <input type="checkbox" checked={defaults.model_released}
              onChange={(e) => setDefaults((d) => ({ ...d, model_released: e.target.checked }))} />
            <span>Model released</span>
          </label>
        </div>
      </section>

      {items.length > 0 && (
        <section className="col g16" aria-label="Images to upload">
          <div className="row between g16 upload-bar">
            <p className="t-sm">
              <strong>{items.length}</strong> file{items.length === 1 ? '' : 's'} · {pending.length} waiting · {done.length} uploaded
              {showErrors && invalid.length > 0 && <span className="err-text"> · {bulk ? 'pick a category for this batch' : `${invalid.length} need details`}</span>}
            </p>
            <div className="row g8">
              {done.length > 0 && (
                <button type="button" className="btn btn-sm btn-ghost" disabled={running}
                  onClick={() => removeWhere((it) => it.state === 'done' || it.state === 'exists')}>Clear uploaded</button>
              )}
              {bulk && !running && items.some((it) => it.state !== 'uploading') && (
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setItems([])}>Clear all</button>
              )}
              <button type="button" className="btn btn-primary" disabled={running || !pending.length} onClick={uploadAll}>
                {running ? <><span className="spinner" />Uploading…</> : <><Icon name="upload" />Upload {pending.length || ''}</>}
              </button>
            </div>
          </div>

          {bulk ? <BulkList items={items} running={running} onRemove={remove} /> : items.map((it) => (
            <UploadItem key={it.id} it={it} categories={categories} reloadCategories={reloadCategories}
              showErrors={showErrors} running={running}
              onChange={(fields) => patch(it.id, { fields })} onRemove={() => remove(it.id)}
              onRetry={() => uploadOne(it).then((ok) => ok && onUploaded(1))} />
          ))}
        </section>
      )}
    </div>
  );
}

/** Thousands of files: a running total, the problems in full, and a short look at what is waiting. */
function BulkList({ items, running, onRemove }) {
  const by = (s) => items.filter((it) => it.state === s);
  const done = by('done');
  const exists = by('exists');
  const failed = [...by('error'), ...by('rejected')];
  const sending = by('uploading');
  const waiting = by('ready');
  const finished = done.length + exists.length + failed.length;
  const total = items.length;
  return (
    <div className="col g16">
      <div className="admin-card col g12">
        <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={finished}
          aria-label="Batch progress">
          <span style={{ width: `${(finished / Math.max(total, 1)) * 100}%` }} />
        </div>
        <p className="t-sm">
          <strong>{done.length}</strong> uploaded · {exists.length} already on the site · {failed.length} failed
          · {sending.length} sending · {waiting.length} waiting
        </p>
        {running && <p className="t-meta">Keep this tab open until the batch finishes. Leaving it stops the uploads.</p>}
      </div>
      {failed.length > 0 && (
        <section className="admin-card col g8" aria-label="Files that failed">
          <h3 className="t-h3">Failed ({failed.length})</h3>
          <p className="t-sm muted">Fix the batch details if needed, then press Upload again to retry these.</p>
          <ul className="bulk-list">
            {failed.map((it) => (
              <li key={it.id}>
                <span className="grow" title={it.file.name}>{it.file.name}</span>
                <span className="help err">{it.error}</span>
                {it.state === 'rejected' && (
                  <button type="button" className="btn btn-sm btn-ghost" onClick={() => onRemove(it.id)}>Remove</button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      {waiting.length > 0 && (
        <details className="admin-card">
          <summary className="t-sm">Waiting ({waiting.length})</summary>
          <ul className="bulk-list">
            {waiting.slice(0, SHOW_WAITING).map((it) => (
              <li key={it.id}>
                <span className="grow" title={it.file.name}>{it.file.name}</span>
                <span className="t-meta">{fmtSize(it.file.size)}</span>
                <button type="button" className="btn btn-sm btn-ghost" disabled={running} onClick={() => onRemove(it.id)}>Remove</button>
              </li>
            ))}
            {waiting.length > SHOW_WAITING && <li className="t-meta">and {waiting.length - SHOW_WAITING} more</li>}
          </ul>
        </details>
      )}
    </div>
  );
}

/** A preview URL for a file, made only while its row is on the page. */
function usePreview(file) {
  const [url, setUrl] = useState(null);
  useEffect(() => {
    const u = URL.createObjectURL(file);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  return url;
}

function UploadItem({ it, categories, reloadCategories, showErrors, running, onChange, onRemove, onRetry }) {
  const errors = showErrors ? validate(it.fields) : {};
  const busy = it.state === 'uploading';
  const url = usePreview(it.file);

  if (it.state === 'exists') {
    return (
      <article className="upitem is-done" id={`up-${it.id}`}>
        {url && <img className="upthumb sm" src={url} alt="" />}
        <div className="grow">
          <p className="medium">{it.file.name}</p>
          <p className="t-meta">{it.error}</p>
        </div>
        <span className="badge b-neutral">Already on the site</span>
      </article>
    );
  }

  if (it.state === 'done') {
    const r = it.result;
    return (
      <article className="upitem is-done" id={`up-${it.id}`}>
        {url && <img className="upthumb sm" src={url} alt="" />}
        <div className="grow">
          <p className="medium">{r.title}</p>
          <p className="t-meta">{r.code} · {r.category} · {r.width} × {r.height} px · {r.status === 'draft' ? 'Draft' : 'Published'}</p>
        </div>
        <span className="badge b-accent"><Icon name="check" />Uploaded</span>
        {r.status === 'published' && <Link className="btn btn-sm btn-ghost" to={`/?q=${encodeURIComponent(r.code)}`}>View</Link>}
      </article>
    );
  }

  if (it.state === 'rejected') {
    return (
      <article className="upitem is-error" id={`up-${it.id}`}>
        <span className="upthumb sm ph"><Icon name="alert" /></span>
        <div className="grow">
          <p className="medium">{it.file.name}</p>
          <p className="help err">{it.error} ({fmtSize(it.file.size)})</p>
        </div>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onRemove}>Remove</button>
      </article>
    );
  }

  return (
    <article className={`upitem ${it.state === 'error' ? 'is-error' : ''}`} id={`up-${it.id}`}>
      <div className="col g8 upside">
        {url ? <img className="upthumb" src={url} alt="" /> : <span className="upthumb ph" />}
        <p className="t-meta" title={it.file.name}>{it.file.name}<br />{fmtSize(it.file.size)}</p>
        {busy && (
          <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100}
            aria-valuenow={Math.round(it.progress * 100)} aria-label={`Uploading ${it.file.name}`}>
            <span style={{ width: `${Math.max(4, it.progress * 100)}%` }} />
          </div>
        )}
        {busy && <p className="t-meta">{it.progress < 1 ? `Sending ${Math.round(it.progress * 100)}%` : 'Processing…'}</p>}
      </div>
      <div className="grow col g12">
        {it.state === 'error' && (
          <div className="alert" role="alert">
            <Icon name="alert" /><span className="grow">{it.error}</span>
            <button type="button" className="btn btn-sm" disabled={running} onClick={onRetry}>Try again</button>
          </div>
        )}
        <ImageFields idp={`u${it.id}`} value={it.fields} onChange={onChange} categories={categories}
          onCategoryCreated={reloadCategories} errors={errors} disabled={busy} />
      </div>
      <button type="button" className="icon-btn upremove" aria-label={`Remove ${it.file.name}`} disabled={busy} onClick={onRemove}>
        <Icon name="close" />
      </button>
    </article>
  );
}
