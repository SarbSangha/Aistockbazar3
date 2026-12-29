import { useEffect, useState } from 'react';
import { adminApi, mediaUrl } from '../../api';
import Icon from './AdminIcon';
import { CustomerActivity } from './Browsing';
import {
  ErrorNote, LoadMore, METHODS, Modal, Select, TempPassword, fmtDate, fmtDateTime, inr, per, planLine, useLoad, usePaged,
} from './ui';

export default function CustomersPanel({ notify, plans, openCustomer }) {
  const [q, setQ] = useState('');
  const [query, setQuery] = useState('');
  const [show, setShow] = useState('all');
  const [adding, setAdding] = useState(false);
  const list = usePaged((page) => adminApi.customers({ q: query, show, page, page_size: 25 }), [query, show]);

  return (
    <div className="col g16">
      <div className="row g8 lib-filters">
        <form className="grow row g8" role="search" onSubmit={(e) => { e.preventDefault(); setQuery(q.trim()); }}>
          <input className="input" type="search" placeholder="Search name or email" value={q} onChange={(e) => setQ(e.target.value)} />
          <button className="btn" type="submit"><Icon name="search" />Search</button>
        </form>
        <Select value={show} onChange={setShow}>
          <option value="all">All customers</option>
          <option value="subscribed">With a subscription</option>
          <option value="pending">Waiting for a plan</option>
          <option value="none">No subscription</option>
        </Select>
        <button type="button" className="btn btn-primary" onClick={() => setAdding(true)}><Icon name="plus" />Add customer</button>
      </div>
      <ErrorNote text={list.error} />
      <p className="t-sm muted">{list.data.total} customer{list.data.total === 1 ? '' : 's'}</p>
      {list.data.items.length > 0 && (
        <div className="admin-card lib-list">
          {list.data.items.map((c) => (
            <button type="button" key={c.id} className="lib-row row-btn" onClick={() => openCustomer(c.id)}>
              <span className="avatar">{(c.name || c.email)[0].toUpperCase()}</span>
              <span className="grow">
                <span className="medium lib-title">{c.name || c.email}</span>
                <span className="t-meta">{c.name ? `${c.email} · ` : ''}joined {fmtDate(c.created_at)}{c.last_seen ? ` · active ${fmtDateTime(c.last_seen)}` : ''}{c.google ? ' · Google' : ''}</span>
              </span>
              {c.status === 'disabled' && <span className="badge b-danger">Disabled</span>}
              {c.subscription ? <span className="badge b-accent">{c.subscription.plan.name}</span> : <span className="badge b-neutral">No plan</span>}
              <span className="lib-price mono">{c.credits} cr</span>
            </button>
          ))}
        </div>
      )}
      {!list.loading && !list.data.items.length && <p className="t-sm muted">No customers match.</p>}
      <LoadMore data={list.data} loading={list.loading} onMore={list.more} />
      {adding && <AddCustomer onClose={() => setAdding(false)} onAdded={(id) => { list.reload(); notify('Customer added'); openCustomer(id); }} plans={plans} />}
    </div>
  );
}

function AddCustomer({ onClose, onAdded }) {
  const [form, setForm] = useState({ email: '', name: '' });
  const [err, setErr] = useState('');
  const [made, setMade] = useState(null);
  const submit = async (e) => {
    e.preventDefault(); setErr('');
    try { setMade(await adminApi.createCustomer(form)); } catch (x) { setErr(x.message); }
  };
  return (
    <Modal title="Add a customer" onClose={onClose}>
      {made ? (
        <TempPassword email={made.customer.email} password={made.temporary_password}
          onDone={() => { onClose(); onAdded(made.customer.id); }} />
      ) : (
        <form className="col g12" onSubmit={submit}>
          <p className="t-sm muted">For someone who pays offline. They get a one-time password to sign in with.</p>
          <div className="field"><label className="t-label" htmlFor="nc-email">Email</label>
            <input id="nc-email" className="input" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
          <div className="field"><label className="t-label" htmlFor="nc-name">Name</label>
            <input id="nc-name" className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
          <ErrorNote text={err} />
          <button type="submit" className="btn btn-primary" style={{ alignSelf: 'flex-end' }}>Add customer</button>
        </form>
      )}
    </Modal>
  );
}

/** Everything about one customer, and the actions on their plan and credits. */
export function CustomerModal({ id, plans, initialPlanId, onClose, onChanged, notify }) {
  const { data, error, reload, setData } = useLoad(() => adminApi.customer(id), [id]);
  const [action, setAction] = useState(initialPlanId ? 'activate' : '');
  const [temp, setTemp] = useState(null);
  const [view, setView] = useState('account');
  const [err, setErr] = useState('');

  const act = async (fn, okText) => {
    setErr('');
    try {
      const next = await fn();
      if (next?.customer) setData(next);
      else await reload();
      setAction('');
      onChanged?.();
      if (okText) notify(okText);
      return true;
    } catch (x) { setErr(x.message); return false; }
  };

  if (!data) {
    return <Modal title="Customer" onClose={onClose} wide>{error ? <ErrorNote text={error} /> : <p className="t-sm muted">Loading…</p>}</Modal>;
  }
  const c = data.customer;
  const sub = data.subscription;

  return (
    <Modal title={c.name || c.email} onClose={onClose} wide>
      <div className="row g8" style={{ flexWrap: 'wrap' }}>
        <span className="t-sm">{c.email}</span>
        {c.google && <span className="badge b-neutral">Google</span>}
        {c.status === 'disabled' && <span className="badge b-danger">Disabled</span>}
        <span className="t-meta">Joined {fmtDate(c.created_at)} · last sign-in {fmtDateTime(c.last_login_at)}</span>
      </div>
      <ErrorNote text={err} />
      {temp && <TempPassword email={c.email} password={temp} onDone={() => setTemp(null)} />}

      <div className="row g8" role="group" aria-label="Show">
        {[['account', 'Plan and account'], ['activity', 'Browsing activity']].map(([k, label]) => (
          <button type="button" key={k} className={`chip${view === k ? ' is-active' : ''}`} aria-pressed={view === k} onClick={() => setView(k)}>{label}</button>
        ))}
      </div>
      {view === 'activity' ? <CustomerActivity id={id} /> : (<>

      <div className="cust-grid">
        <section className="admin-card col g8">
          <p className="t-label">Subscription</p>
          {sub ? (
            <>
              <p className="medium">{sub.plan.name}</p>
              <p className="t-meta">{planLine(sub.plan)}</p>
              <p className="t-sm">This period: {fmtDate(sub.current_period_start)} – {fmtDate(sub.current_period_end)}</p>
              <p className="t-sm">{sub.next_credits_at ? `Paid until ${fmtDate(sub.paid_until)}; next credits ${fmtDate(sub.next_credits_at)}` : `Ends ${fmtDate(sub.current_period_end)} (not renewing)`}</p>
              <div className="row g8" style={{ flexWrap: 'wrap' }}>
                <button type="button" className="btn btn-sm" onClick={() => setAction('extend')}>Extend (payment received)</button>
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setAction('cancel')}>Cancel…</button>
              </div>
            </>
          ) : (
            <>
              <p className="t-sm muted">No active subscription.</p>
              <button type="button" className="btn btn-sm btn-primary" style={{ alignSelf: 'flex-start' }} onClick={() => setAction('activate')}>Activate a plan or pack</button>
            </>
          )}
          {sub && <button type="button" className="btn btn-sm btn-ghost" style={{ alignSelf: 'flex-start' }} onClick={() => setAction('activate')}>Add a pack</button>}
        </section>
        <section className="admin-card col g8">
          <p className="t-label">Credits</p>
          <p className="acct-big mono">{data.credits}</p>
          <ul className="acct-list">
            {data.grants.map((g) => <li key={g.id}><span>{g.left}/{g.credits} · {g.plan || g.source}</span><span className="t-meta">until {fmtDate(g.expires_at)}</span></li>)}
          </ul>
          <button type="button" className="btn btn-sm btn-ghost" style={{ alignSelf: 'flex-start' }} onClick={() => setAction('credits')}>Adjust credits</button>
        </section>
      </div>

      {data.requests.length > 0 && (
        <div className="alert warn col g8" style={{ alignItems: 'stretch' }}>
          {data.requests.map((r) => (
            <div key={r.id} className="row g8">
              <span className="grow t-sm"><b>Requested {r.plan.name}</b> on {fmtDate(r.created_at)}{r.message ? `: “${r.message}”` : ''}</span>
              <button type="button" className="btn btn-sm btn-primary" onClick={() => setAction(`activate:${r.plan.id}`)}>Activate</button>
            </div>
          ))}
        </div>
      )}

      {action.startsWith('activate') && (
        <ActivateForm plans={plans} initial={Number(action.split(':')[1]) || initialPlanId} hasSub={!!sub}
          onCancel={() => setAction('')}
          onSubmit={(body) => act(() => adminApi.activate(id, body), 'Activated')} />
      )}
      {action === 'extend' && sub && (
        <ExtendForm plan={sub.plan} onCancel={() => setAction('')} onSubmit={(body) => act(() => adminApi.extend(id, body), 'Extended')} />
      )}
      {action === 'cancel' && sub && (
        <CancelForm sub={sub} onCancel={() => setAction('')} onSubmit={(body) => act(() => adminApi.cancel(id, body), 'Subscription cancelled')} />
      )}
      {action === 'credits' && (
        <CreditsForm onCancel={() => setAction('')} onSubmit={(body) => act(() => adminApi.adjustCredits(id, body), 'Credits updated')} />
      )}

      <section className="col g8">
        <p className="t-label">Payments</p>
        {data.payments.length ? (
          <div className="admin-card lib-list">
            {data.payments.map((p) => (
              <div className="lib-row" key={p.id}>
                <span className="grow t-sm">{p.plan || 'Payment'} · {METHODS.find(([k]) => k === p.method)?.[1] || p.method}{p.reference ? ` · ${p.reference}` : ''}{p.note ? ` · ${p.note}` : ''}</span>
                <span className="t-meta">{fmtDate(p.created_at)}</span>
                <span className="lib-price mono">{inr(p.amount_inr)}</span>
              </div>
            ))}
          </div>
        ) : <p className="t-sm muted">None recorded.</p>}
      </section>

      <section className="col g8">
        <p className="t-label">Recent licences ({data.licences})</p>
        {data.recent_licences.length ? (
          <div className="lic-strip">
            {data.recent_licences.map((l) => (
              <figure key={l.id} title={`${l.image.title} · ${fmtDate(l.created_at)}`}>
                <img src={mediaUrl(l.image.thumb_url)} alt="" style={{ backgroundColor: l.image.color }} />
                <figcaption className="t-meta">{l.image.code}</figcaption>
              </figure>
            ))}
          </div>
        ) : <p className="t-sm muted">None yet.</p>}
      </section>

      {data.history.length > 1 && (
        <section className="col g8">
          <p className="t-label">Subscription history</p>
          <ul className="acct-list">
            {data.history.map((s) => <li key={s.id}><span>{s.plan.name} · {s.status}</span><span className="t-meta">{fmtDate(s.started_at)} – {fmtDate(s.ended_at || s.paid_until)}</span></li>)}
          </ul>
        </section>
      )}

      <section className="col g8">
        <div className="row between g8">
          <p className="t-label">Signed-in devices ({data.sessions.length})</p>
          {data.sessions.length > 0 && (
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => act(() => adminApi.signOutCustomer(id), 'Signed out everywhere')}>Sign out everywhere</button>
          )}
        </div>
        {data.sessions.length ? (
          <ul className="acct-list">
            {data.sessions.map((s) => <li key={s.id}><span>{s.device}</span><span className="t-meta">since {fmtDateTime(s.signed_in_at)}</span></li>)}
          </ul>
        ) : <p className="t-sm muted">Not signed in anywhere.</p>}
      </section>

      <NotesAndAccess c={c} onSave={(body, text) => act(() => adminApi.updateCustomer(id, body), text)}
        onReset={async () => { setErr(''); try { setTemp((await adminApi.resetCustomerPassword(id)).temporary_password); } catch (x) { setErr(x.message); } }} />
      </>)}
    </Modal>
  );
}

function PaymentFields({ value, onChange, defaultAmount }) {
  const set = (k) => (v) => onChange({ ...value, [k]: v });
  return (
    <div className="form-grid">
      <div className="field"><label className="t-label" htmlFor="pay-method">Paid by</label>
        <Select id="pay-method" value={value.method} onChange={set('method')}>
          {METHODS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </Select></div>
      <div className="field"><label className="t-label" htmlFor="pay-amount">Amount received (₹)</label>
        <input id="pay-amount" className="input mono" type="number" min="0" step="1" disabled={value.method === 'free'}
          placeholder={String(defaultAmount)} value={value.method === 'free' ? 0 : value.amount_inr}
          onChange={(e) => set('amount_inr')(e.target.value)} />
        <p className="help">Leave empty for {inr(defaultAmount)}, the plan price.</p></div>
      <div className="field"><label className="t-label" htmlFor="pay-ref">Reference</label>
        <input id="pay-ref" className="input" placeholder="UTR, invoice no." maxLength={120} value={value.reference} onChange={(e) => set('reference')(e.target.value)} /></div>
      <div className="field"><label className="t-label" htmlFor="pay-note">Note</label>
        <input id="pay-note" className="input" maxLength={300} value={value.note} onChange={(e) => set('note')(e.target.value)} /></div>
    </div>
  );
}

const paymentBody = (pay) => ({
  method: pay.method, reference: pay.reference.trim(), note: pay.note.trim(),
  ...(pay.amount_inr !== '' && pay.method !== 'free' ? { amount_inr: Number(pay.amount_inr) } : {}),
});
const EMPTY_PAY = { method: 'upi', amount_inr: '', reference: '', note: '' };

function ActivateForm({ plans, initial, hasSub, onCancel, onSubmit }) {
  const usable = plans.filter((p) => p.active || p.id === initial);
  const [planId, setPlanId] = useState(String(initial || usable[0]?.id || ''));
  const [periods, setPeriods] = useState(1);
  const [pay, setPay] = useState(EMPTY_PAY);
  const [busy, setBusy] = useState(false);
  const plan = plans.find((p) => String(p.id) === planId);
  useEffect(() => { if (initial) setPlanId(String(initial)); }, [initial]);
  if (!plan) return <p className="t-sm muted">Create a plan first, in the Plans tab.</p>;
  const sub = plan.kind === 'subscription';
  const submit = async (e) => {
    e.preventDefault(); setBusy(true);
    await onSubmit({ plan_id: plan.id, periods: Number(periods), ...paymentBody(pay) });
    setBusy(false);
  };
  return (
    <form className="admin-card col g12 action-card" onSubmit={submit}>
      <p className="medium">Activate after payment</p>
      <div className="form-grid">
        <div className="field"><label className="t-label" htmlFor="act-plan">Plan</label>
          <Select id="act-plan" value={planId} onChange={setPlanId}>
            {usable.map((p) => <option key={p.id} value={p.id} disabled={hasSub && p.kind === 'subscription' && p.id !== initial}>{p.name}{p.active ? '' : ' (hidden)'}</option>)}
          </Select>
          <p className="help">{planLine(plan)}</p></div>
        <div className="field"><label className="t-label" htmlFor="act-n">{sub ? `How many ${per(plan.interval_months)}s paid` : 'How many packs'}</label>
          <input id="act-n" className="input mono" type="number" min="1" max="36" value={periods} onChange={(e) => setPeriods(e.target.value)} /></div>
      </div>
      <PaymentFields value={pay} onChange={setPay} defaultAmount={plan.price_inr * (Number(periods) || 1)} />
      <div className="row g8" style={{ justifyContent: 'flex-end' }}>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'Activating…' : sub ? 'Activate subscription' : 'Add credits'}</button>
      </div>
    </form>
  );
}

function ExtendForm({ plan, onCancel, onSubmit }) {
  const [periods, setPeriods] = useState(1);
  const [pay, setPay] = useState(EMPTY_PAY);
  return (
    <form className="admin-card col g12 action-card" onSubmit={(e) => { e.preventDefault(); onSubmit({ periods: Number(periods), ...paymentBody(pay) }); }}>
      <p className="medium">Extend {plan.name}</p>
      <div className="field" style={{ maxWidth: 220 }}><label className="t-label" htmlFor="ext-n">{per(plan.interval_months)}s paid</label>
        <input id="ext-n" className="input mono" type="number" min="1" max="36" value={periods} onChange={(e) => setPeriods(e.target.value)} /></div>
      <PaymentFields value={pay} onChange={setPay} defaultAmount={plan.price_inr * (Number(periods) || 1)} />
      <div className="row g8" style={{ justifyContent: 'flex-end' }}>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn btn-primary">Extend</button>
      </div>
    </form>
  );
}

function CancelForm({ sub, onCancel, onSubmit }) {
  const [when, setWhen] = useState('period_end');
  const [reason, setReason] = useState('');
  return (
    <form className="admin-card col g12 action-card" onSubmit={(e) => { e.preventDefault(); onSubmit({ when, reason }); }}>
      <p className="medium">Cancel {sub.plan.name}</p>
      <label className="checkrow"><input type="radio" name="when" checked={when === 'period_end'} onChange={() => setWhen('period_end')} />
        <span>At the end of this period ({fmtDate(sub.current_period_end)}). Credits already given stay until they expire.</span></label>
      <label className="checkrow"><input type="radio" name="when" checked={when === 'now'} onChange={() => setWhen('now')} />
        <span>Now. Unused credits from this subscription are removed. Credits from packs stay.</span></label>
      <div className="field"><label className="t-label" htmlFor="cx-reason">Reason (for the activity log)</label>
        <input id="cx-reason" className="input" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></div>
      <p className="help">Any refund is handled outside this system.</p>
      <div className="row g8" style={{ justifyContent: 'flex-end' }}>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>Keep it</button>
        <button type="submit" className="btn btn-danger">Cancel subscription</button>
      </div>
    </form>
  );
}

function CreditsForm({ onCancel, onSubmit }) {
  const [delta, setDelta] = useState(1);
  const [note, setNote] = useState('');
  const [days, setDays] = useState(365);
  return (
    <form className="admin-card col g12 action-card" onSubmit={(e) => { e.preventDefault(); onSubmit({ delta: Number(delta), note, days: Number(days) }); }}>
      <p className="medium">Adjust credits</p>
      <div className="form-grid">
        <div className="field"><label className="t-label" htmlFor="cr-d">Change</label>
          <input id="cr-d" className="input mono" type="number" min="-10000" max="10000" value={delta} onChange={(e) => setDelta(e.target.value)} />
          <p className="help">Negative takes credits away (soonest-expiring first).</p></div>
        <div className="field"><label className="t-label" htmlFor="cr-days">Added credits last (days)</label>
          <input id="cr-days" className="input mono" type="number" min="1" max="3650" value={days} onChange={(e) => setDays(e.target.value)} /></div>
      </div>
      <div className="field"><label className="t-label" htmlFor="cr-note">Reason</label>
        <input id="cr-note" className="input" maxLength={200} placeholder="Goodwill, correction…" value={note} onChange={(e) => setNote(e.target.value)} /></div>
      <div className="row g8" style={{ justifyContent: 'flex-end' }}>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn btn-primary">Save</button>
      </div>
    </form>
  );
}

function NotesAndAccess({ c, onSave, onReset }) {
  const [notes, setNotes] = useState(c.notes || '');
  useEffect(() => setNotes(c.notes || ''), [c.notes]);
  return (
    <details className="admin-card">
      <summary className="t-sm">Notes and access</summary>
      <div className="col g12" style={{ marginTop: 12 }}>
        <div className="field"><label className="t-label" htmlFor="cust-notes">Private notes (only staff see these)</label>
          <textarea id="cust-notes" className="input" rows={3} maxLength={4000} value={notes} onChange={(e) => setNotes(e.target.value)} /></div>
        <div className="row g8" style={{ flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-sm" onClick={() => onSave({ notes }, 'Notes saved')}>Save notes</button>
          <button type="button" className="btn btn-sm btn-ghost" onClick={onReset}>Reset password</button>
          {c.status === 'active'
            ? <button type="button" className="btn btn-sm btn-ghost" onClick={() => onSave({ status: 'disabled' }, 'Account disabled')}>Disable account</button>
            : <button type="button" className="btn btn-sm btn-ghost" onClick={() => onSave({ status: 'active' }, 'Account enabled')}>Enable account</button>}
        </div>
      </div>
    </details>
  );
}
