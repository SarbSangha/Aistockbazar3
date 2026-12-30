import { useState } from 'react';
import { adminApi, mediaUrl } from '../../api';
import Icon from './AdminIcon';
import { ErrorNote, LoadMore, Select, fmtDateTime, useLoad, usePaged } from './ui';

const GROUPS = [
  ['all', 'Everything'], ['searches', 'Searches and filters'], ['images', 'Images'], ['plans', 'Plans'],
  ['licences', 'Licences and downloads'], ['account', 'Sign-ins'], ['pages', 'Pages'],
];
const PAGES = { '/': 'the home page', '/account': 'their account' };
const LABELS = {
  page_view: 'Opened', saved_view: 'Looked at their saved images', search: 'Searched for', filter: 'Filtered by',
  category: 'Browsed category', collection: 'Opened collection', colour_search: 'Searched by colour',
  style_match: 'Finished Style Match', image_view: 'Viewed', similar: 'Looked for images similar to', save: 'Saved',
  unsave: 'Removed from saved:', preview_download: 'Downloaded the preview of', studio: 'Tried a layout with',
  moodboard: 'Downloaded a moodboard', cart_view: 'Opened the cart', cart_add: 'Added to cart:', cart_remove: 'Removed from cart:',
  compare: 'Added to compare:', share: 'Shared', plans_view: 'Looked at the plans', plan_choose: 'Chose, before signing in:',
  plan_request: 'Requested', plan_withdraw: 'Withdrew the request for', licence: 'Licensed', download: 'Downloaded the original of',
  signup: 'Created an account', login: 'Signed in', logout: 'Signed out', password_change: 'Changed their password',
};

function EventRow({ e, openCustomer, showWho }) {
  const subject = e.image?.title || e.plan || (e.kind === 'page_view' ? PAGES[e.subject] || e.subject : e.subject);
  const notes = [
    e.kind === 'search' && e.value != null && (e.value ? `${e.value.toLocaleString('en-IN')} found` : 'no exact match'),
    e.image && e.subject, e.detail,
  ].filter(Boolean).join(' · ');
  return (
    <div className="lib-row">
      {e.image && <img className="lib-thumb sm" src={mediaUrl(e.image.thumb_url)} alt="" loading="lazy" style={{ backgroundColor: e.image.color }} />}
      <div className="grow">
        <p className="t-sm">
          {showWho && (e.customer
            ? <><button type="button" className="linkish" onClick={() => openCustomer(e.customer.id)}>{e.customer.name || e.customer.email}</button> · </>
            : <><span className="muted">Signed-out visitor</span> · </>)}
          {LABELS[e.kind] || e.kind}{subject ? <> <b>{subject}</b></> : ''}
        </p>
        {notes && <p className="t-meta">{notes}</p>}
      </div>
      <span className="t-meta">{fmtDateTime(e.created_at)}</span>
    </div>
  );
}

function EventList({ list, openCustomer, showWho }) {
  return (
    <>
      <ErrorNote text={list.error} />
      {list.data.items.length > 0 && (
        <div className="admin-card lib-list">
          {list.data.items.map((e) => <EventRow key={e.id} e={e} openCustomer={openCustomer} showWho={showWho} />)}
        </div>
      )}
      {!list.loading && !list.error && !list.data.items.length && <p className="t-sm muted">Nothing recorded here yet.</p>}
      <LoadMore data={list.data} loading={list.loading} onMore={list.more} />
    </>
  );
}

function Ranking({ title, rows, empty }) {
  return (
    <section className="admin-card col g8">
      <p className="t-label">{title}</p>
      {rows.length
        ? <ul className="acct-list">{rows.map(([key, label, n]) => <li key={key}><span className="clip">{label}</span><span className="mono">{n}</span></li>)}</ul>
        : <p className="t-sm muted">{empty}</p>}
    </section>
  );
}

const searchRows = (list) => list.map((s) => [s.q, s.q, s.count]);
const imageRows = (list) => list.map((i) => [i.code, i.image?.title || i.code, i.count]);

export default function BrowsingPanel({ plans, openCustomer }) {
  const [days, setDays] = useState('30');
  const [who, setWho] = useState('all');
  const [group, setGroup] = useState('all');
  const [plan, setPlan] = useState('any');
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const { data: sum, error } = useLoad(() => adminApi.insights({ days }), [days]);
  const list = usePaged((page) => adminApi.browsing({ days, who, group, plan, q: query, page }), [days, who, group, plan, query]);
  const n = (k) => (sum?.counts[k] || 0).toLocaleString('en-IN');

  return (
    <div className="col g16">
      <div className="row between g12">
        <p className="t-sm muted">What customers and visitors do on the site.{sum ? ` Kept for ${sum.retention_days} days.` : ''}</p>
        <div style={{ width: 170, flex: 'none' }}>
          <Select value={days} onChange={setDays}>
            <option value="1">Last 24 hours</option><option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option><option value="365">Last 12 months</option>
          </Select>
        </div>
      </div>
      <ErrorNote text={error} />
      {sum && (
        <>
          <div className="stat-grid">
            {[['Visits', sum.visits.toLocaleString('en-IN')], ['Active customers', sum.active_customers.toLocaleString('en-IN')],
              ['Searches', n('search')], ['Image views', n('image_view')], ['Plan page views', n('plans_view')], ['Licences', n('licence')],
            ].map(([label, value]) => (
              <div className="admin-card" key={label}><p className="t-label">{label}</p><p className="stat-n mono">{value}</p></div>
            ))}
          </div>
          <div className="rank-grid">
            <Ranking title="Top searches" rows={searchRows(sum.top_searches)} empty="No searches yet." />
            <Ranking title="Searches without an exact match" rows={searchRows(sum.empty_searches)} empty="None." />
            <Ranking title="Searches where no image was opened" rows={searchRows(sum.unopened_searches)} empty="None." />
            <Ranking title="Most viewed images" rows={imageRows(sum.top_images)} empty="No image views yet." />
            <Ranking title="Plan interest (requests)" empty="No plan requests yet."
              rows={sum.plans.map((p) => [p.slug, p.chosen ? `${p.name} · ${p.chosen} chose it signed out` : p.name, p.requested])} />
          </div>
        </>
      )}
      <div className="row g8 lib-filters">
        <form className="grow row g8" role="search" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); }}>
          <input className="input" type="search" aria-label="Search activity" placeholder="Customer, search words or image code" value={q} onChange={(e) => setQ(e.target.value)} />
          <button className="btn" type="submit"><Icon name="search" />Search</button>
        </form>
        <Select value={who} onChange={(v) => { setWho(v); if (v === 'guests') setPlan('any'); }}>
          <option value="all">Everyone</option><option value="customers">Customers</option><option value="guests">Signed-out visitors</option>
        </Select>
        <Select value={plan} disabled={who === 'guests'} onChange={setPlan}>
          <option value="any">Any plan</option><option value="none">No plan</option>
          {plans.map((p) => <option key={p.id} value={p.id}>On {p.name}</option>)}
        </Select>
        <Select value={group} onChange={setGroup}>{GROUPS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</Select>
      </div>
      <EventList list={list} openCustomer={openCustomer} showWho />
    </div>
  );
}

/** One customer's timeline, inside their dialog. */
export function CustomerActivity({ id }) {
  const [group, setGroup] = useState('all');
  const [sum, setSum] = useState(null);
  const list = usePaged(async (page) => {
    const r = await adminApi.customerActivity(id, { group, page });
    if (r.summary) setSum(r.summary);
    return r;
  }, [id, group]);
  return (
    <div className="col g16">
      {sum && (
        <>
          <p className="t-sm">
            {sum.last_seen ? <>Last active {fmtDateTime(sum.last_seen)} · {sum.visits} visit{sum.visits === 1 ? '' : 's'} · Searches: {sum.counts.search || 0} · Image views: {sum.counts.image_view || 0} · Plan page views: {sum.counts.plans_view || 0}</> : 'No activity recorded yet.'}
          </p>
          <div className="rank-grid">
            <Ranking title="Searches most" rows={searchRows(sum.top_searches)} empty="No searches yet." />
            <Ranking title="Views most" rows={imageRows(sum.top_images)} empty="No image views yet." />
          </div>
        </>
      )}
      <div style={{ width: 230 }}>
        <Select value={group} onChange={setGroup}>{GROUPS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</Select>
      </div>
      <EventList list={list} />
    </div>
  );
}
