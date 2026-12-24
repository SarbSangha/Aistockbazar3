import { useState } from 'react';
import { adminApi, mediaUrl } from '../../api';
import Icon from './AdminIcon';
import { ErrorNote, LoadMore, METHODS, Modal, Select, fmtDate, fmtDateTime, inr, planLine, useLoad, usePaged } from './ui';

export function OverviewPanel({ go }) {
  const { data, error } = useLoad(() => adminApi.stats(), []);
  if (error) return <ErrorNote text={error} />;
  if (!data) return <p className="t-sm muted">Loading…</p>;
  const tiles = [
    ['Waiting for a plan', data.pending_requests, 'requests', data.pending_requests ? 'hot' : ''],
    ['Active subscriptions', data.active_subscriptions, 'customers'],
    ['Customers', data.customers, 'customers', '', `${data.new_customers_30d} new in 30 days`],
    ['Received this month', inr(data.revenue_month_inr), 'sales', '', `${inr(data.revenue_total_inr)} in total`],
    ['Licences this month', data.licences_month, 'sales', '', `${data.licences_total} in total`],
    ['Published images', data.images.toLocaleString('en-IN'), 'library'],
  ];
  return (
    <div className="stat-grid">
      {tiles.map(([label, value, tab, tone, sub]) => (
        <button type="button" key={label} className={`admin-card stat ${tone || ''}`} onClick={() => go(tab)}>
          <span className="t-label">{label}</span>
          <span className="stat-n mono">{value}</span>
          {sub && <span className="t-meta">{sub}</span>}
        </button>
      ))}
    </div>
  );
}

export function RequestsPanel({ openCustomer, onChanged, notify }) {
  const [status, setStatus] = useState('pending');
  const list = usePaged((page) => adminApi.requests({ status, page }), [status]);
  const decline = async (id) => {
    try { await adminApi.declineRequest(id); list.reload(); onChanged(); notify('Request declined'); } catch (e) { notify(e.message); }
  };
  return (
    <div className="col g16">
      <div className="row between g8">
        <p className="t-sm muted">Customers who asked for a plan. Once they’ve paid, activate it; the request closes by itself.</p>
        <Select value={status} onChange={setStatus}>
          <option value="pending">Waiting</option><option value="done">Activated</option>
          <option value="declined">Declined</option><option value="withdrawn">Withdrawn</option><option value="all">All</option>
        </Select>
      </div>
      <ErrorNote text={list.error} />
      {list.data.items.length > 0 && (
        <div className="admin-card lib-list">
          {list.data.items.map((r) => (
            <div className="lib-row" key={r.id}>
              <span className="avatar">{(r.customer.name || r.customer.email)[0].toUpperCase()}</span>
              <div className="grow">
                <p className="medium lib-title">{r.customer.name || r.customer.email} <span className="t-meta">· {r.customer.email}</span></p>
                <p className="t-meta">{r.plan.name} ({inr(r.plan.price_inr)}) · asked {fmtDateTime(r.created_at)}{r.message ? ` · “${r.message}”` : ''}</p>
              </div>
              {r.status === 'pending' ? (
                <div className="row g8 lib-actions">
                  <button type="button" className="btn btn-sm btn-ghost" onClick={() => decline(r.id)}>Decline</button>
                  <button type="button" className="btn btn-sm btn-primary" onClick={() => openCustomer(r.customer.id, r.plan.id)}>Activate…</button>
                </div>
              ) : <span className="badge b-neutral">{r.status}</span>}
            </div>
          ))}
        </div>
      )}
      {!list.loading && !list.data.items.length && <p className="t-sm muted">Nothing here.</p>}
      <LoadMore data={list.data} loading={list.loading} onMore={list.more} />
    </div>
  );
}

const EMPTY_PLAN = {
  name: '', kind: 'subscription', price_inr: 999, credits: 10, interval_months: 1, rollover_months: 1,
  validity_days: 365, description: '', active: true, featured: false, sort_order: 10,
};

export function PlansPanel({ plans, reloadPlans, notify }) {
  const [editing, setEditing] = useState(null); // plan or 'new'
  return (
    <div className="col g16">
      <div className="row between g8">
        <p className="t-sm muted">What customers can buy. Hidden plans stay valid for people who already have them.</p>
        <button type="button" className="btn btn-primary" onClick={() => setEditing('new')}><Icon name="plus" />New plan</button>
      </div>
      <div className="admin-card lib-list">
        {plans.map((p) => (
          <div className="lib-row" key={p.id}>
            <div className="grow">
              <p className="medium lib-title">{p.name} {p.featured && <span className="badge b-accent">Featured</span>} {!p.active && <span className="badge b-neutral">Hidden</span>}</p>
              <p className="t-meta">{planLine(p)}{p.kind === 'subscription' && p.rollover_months ? ` · rolls over ${p.rollover_months} month${p.rollover_months > 1 ? 's' : ''}` : ''}</p>
            </div>
            {p.kind === 'subscription' && <span className="t-meta">{p.subscribers} active</span>}
            <button type="button" className="btn btn-sm" onClick={() => setEditing(p)}><Icon name="edit" />Edit</button>
          </div>
        ))}
      </div>
      {editing && (
        <PlanModal plan={editing === 'new' ? null : editing} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); reloadPlans(); notify('Plan saved'); }} />
      )}
    </div>
  );
}

function PlanModal({ plan, onClose, onSaved }) {
  const [f, setF] = useState(plan ? { ...plan } : EMPTY_PLAN);
  const [err, setErr] = useState('');
  const set = (k, num) => (e) => {
    const v = e.target.type === 'checkbox' ? e.target.checked : num ? (e.target.value === '' ? '' : Number(e.target.value)) : e.target.value;
    setF((x) => ({ ...x, [k]: v }));
  };
  const save = async (e) => {
    e.preventDefault(); setErr('');
    const body = {
      name: f.name.trim(), price_inr: f.price_inr, credits: f.credits, interval_months: Number(f.interval_months),
      rollover_months: f.rollover_months, validity_days: f.validity_days, description: f.description.trim(),
      active: f.active, featured: f.featured, sort_order: f.sort_order,
    };
    try {
      if (plan) await adminApi.updatePlan(plan.id, body);
      else await adminApi.createPlan({ ...body, kind: f.kind });
      onSaved();
    } catch (x) { setErr(x.message); }
  };
  const sub = f.kind === 'subscription';
  return (
    <Modal title={plan ? `Edit ${plan.name}` : 'New plan'} onClose={onClose}>
      <form className="col g12" onSubmit={save}>
        <div className="form-grid">
          <div className="field"><label className="t-label" htmlFor="pl-name">Name</label>
            <input id="pl-name" className="input" required minLength={2} maxLength={80} value={f.name} onChange={set('name')} /></div>
          <div className="field"><label className="t-label" htmlFor="pl-kind">Type</label>
            <Select id="pl-kind" value={f.kind} disabled={!!plan} onChange={(v) => setF((x) => ({ ...x, kind: v }))}>
              <option value="subscription">Subscription (recurring)</option><option value="pack">Image pack (one-off)</option>
            </Select>{plan && <p className="help">The type can’t change once created.</p>}</div>
          <div className="field"><label className="t-label" htmlFor="pl-price">Price (₹, before GST)</label>
            <input id="pl-price" className="input mono" type="number" min="0" required value={f.price_inr} onChange={set('price_inr', true)} /></div>
          <div className="field"><label className="t-label" htmlFor="pl-credits">{sub ? 'Downloads per period' : 'Downloads in the pack'}</label>
            <input id="pl-credits" className="input mono" type="number" min="1" required value={f.credits} onChange={set('credits', true)} /></div>
          {sub ? (
            <>
              <div className="field"><label className="t-label" htmlFor="pl-int">Billing period</label>
                <Select id="pl-int" value={String(f.interval_months)} onChange={(v) => setF((x) => ({ ...x, interval_months: Number(v) }))}>
                  <option value="1">Monthly</option><option value="3">Every 3 months</option><option value="6">Every 6 months</option><option value="12">Yearly</option>
                </Select></div>
              <div className="field"><label className="t-label" htmlFor="pl-roll">Unused credits roll over (months)</label>
                <input id="pl-roll" className="input mono" type="number" min="0" max="12" value={f.rollover_months} onChange={set('rollover_months', true)} /></div>
            </>
          ) : (
            <div className="field"><label className="t-label" htmlFor="pl-valid">Credits valid for (days)</label>
              <input id="pl-valid" className="input mono" type="number" min="1" max="3650" value={f.validity_days} onChange={set('validity_days', true)} /></div>
          )}
          <div className="field"><label className="t-label" htmlFor="pl-order">Order on the page</label>
            <input id="pl-order" className="input mono" type="number" min="0" max="1000" value={f.sort_order} onChange={set('sort_order', true)} /></div>
        </div>
        <div className="field"><label className="t-label" htmlFor="pl-desc">Description on the pricing page</label>
          <textarea id="pl-desc" className="input" rows={2} maxLength={500} value={f.description} onChange={set('description')} /></div>
        <label className="checkrow"><input type="checkbox" checked={f.active} onChange={set('active')} /><span>Offered to customers</span></label>
        <label className="checkrow"><input type="checkbox" checked={f.featured} onChange={set('featured')} /><span>Highlight on the pricing page</span></label>
        {plan && <p className="help">Price and credit changes apply to new periods and new activations, not to credits already given.</p>}
        <ErrorNote text={err} />
        <div className="row g8" style={{ justifyContent: 'flex-end' }}>
          <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary">Save plan</button>
        </div>
      </form>
    </Modal>
  );
}

export function SalesPanel({ openCustomer }) {
  const [view, setView] = useState('payments');
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const payments = usePaged((page) => (view === 'payments' ? adminApi.payments({ page }) : Promise.resolve({ items: [], page: 0 })), [view]);
  const licences = usePaged((page) => (view === 'licences' ? adminApi.licences({ q: query, page }) : Promise.resolve({ items: [], page: 0 })), [view, query]);
  return (
    <div className="col g16">
      <div className="row g8">
        <button type="button" className={`chip ${view === 'payments' ? 'is-active' : ''}`} onClick={() => setView('payments')}>Payments</button>
        <button type="button" className={`chip ${view === 'licences' ? 'is-active' : ''}`} onClick={() => setView('licences')}>Licences</button>
      </div>
      {view === 'payments' && (
        <>
          <ErrorNote text={payments.error} />
          {payments.data.items.length > 0 ? (
            <div className="admin-card lib-list">
              {payments.data.items.map((p) => (
                <button type="button" className="lib-row row-btn" key={p.id} onClick={() => openCustomer(p.user_id)}>
                  <span className="grow">
                    <span className="medium lib-title">{p.email}</span>
                    <span className="t-meta">{p.plan || 'Payment'} · {METHODS.find(([k]) => k === p.method)?.[1] || p.method}{p.reference ? ` · ${p.reference}` : ''} · {fmtDateTime(p.created_at)}</span>
                  </span>
                  <span className="lib-price mono">{inr(p.amount_inr)}</span>
                </button>
              ))}
            </div>
          ) : !payments.loading && <p className="t-sm muted">No payments recorded yet.</p>}
          <LoadMore data={payments.data} loading={payments.loading} onMore={payments.more} />
        </>
      )}
      {view === 'licences' && (
        <>
          <form className="row g8" role="search" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); }}>
            <input className="input" type="search" placeholder="Customer email, image code or title" value={q} onChange={(e) => setQ(e.target.value)} />
            <button className="btn" type="submit"><Icon name="search" />Search</button>
          </form>
          <ErrorNote text={licences.error} />
          <p className="t-sm muted">{licences.data.total ?? 0} licence{licences.data.total === 1 ? '' : 's'}. This is your record of who may use which image.</p>
          {licences.data.items.length > 0 && (
            <div className="admin-card lib-list">
              {licences.data.items.map((l) => (
                <button type="button" className="lib-row row-btn" key={l.id} onClick={() => openCustomer(l.customer.id)}>
                  <img className="lib-thumb" src={mediaUrl(l.image.thumb_url)} alt="" />
                  <span className="grow">
                    <span className="medium lib-title">{l.image.title}</span>
                    <span className="t-meta">{l.image.code} · {l.licence} · {l.customer.email} · {fmtDateTime(l.created_at)} · {l.downloads} download{l.downloads === 1 ? '' : 's'}</span>
                  </span>
                </button>
              ))}
            </div>
          )}
          <LoadMore data={licences.data} loading={licences.loading} onMore={licences.more} />
        </>
      )}
    </div>
  );
}

export function ActivityPanel() {
  const list = usePaged((page) => adminApi.activity({ page }), []);
  return (
    <div className="col g16">
      <p className="t-sm muted">Every change made in admin, and who made it. Entries can’t be edited or deleted.</p>
      <ErrorNote text={list.error} />
      <div className="admin-card lib-list">
        {list.data.items.map((e) => (
          <div className="lib-row" key={e.id}>
            <div className="grow">
              <p className="t-sm"><b>{e.actor}</b> · <span className="mono">{e.action}</span>{e.target ? ` · ${e.target}` : ''}</p>
              {e.detail && <p className="t-meta">{e.detail}</p>}
            </div>
            <span className="t-meta">{fmtDateTime(e.created_at)}</span>
          </div>
        ))}
        {!list.loading && !list.data.items.length && <p className="t-sm muted" style={{ padding: 16 }}>Nothing yet.</p>}
      </div>
      <LoadMore data={list.data} loading={list.loading} onMore={list.more} />
    </div>
  );
}
