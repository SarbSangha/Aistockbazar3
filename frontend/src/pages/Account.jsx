import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { authApi, formatINR, mediaUrl } from '../api';
import { useAuth } from '../auth';
import { useStore } from '../store';
import { track } from '../track';
import Icon from './admin/AdminIcon';
import '../styles/admin.css';

export const fmtDate = (d) => (d ? new Date(d).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '—');
const per = (m) => (m === 12 ? 'year' : m === 1 ? 'month' : `${m} months`);

export default function Account() {
  const { user, account, openSignIn, signOut, refreshAccount, config, offer } = useAuth();
  const { notify } = useStore();
  const navigate = useNavigate();

  useEffect(() => {
    document.title = 'Your account · AIStockBazar';
    return () => { document.title = 'AIStockBazar — Indian stock images'; };
  }, []);
  useEffect(() => { if (user) refreshAccount().catch(() => {}); }, [user, refreshAccount]);
  // "See plans" links here with #plans: scroll to them once they have loaded.
  const hasPlans = !!offer?.plans?.length && user !== undefined;
  useEffect(() => {
    if (hasPlans && window.location.hash === '#plans') document.getElementById('plans')?.scrollIntoView({ block: 'start' });
  }, [hasPlans]);
  useEffect(() => { if (hasPlans) track('plans_view'); }, [hasPlans]);

  if (user === undefined) return <section className="wrap sec-pad"><p className="t-sm muted">Loading…</p></section>;
  if (!user) {
    return (
      <section className="wrap sec-pad">
        <div className="admin-card signin col g16">
          <p className="eyebrow">Account</p>
          <h1 className="t-h2">Sign <em>in</em></h1>
          <p className="t-sm muted">Sign in to see your plan, credits and licensed images, or to choose a plan.</p>
          <button type="button" className="btn btn-primary" onClick={() => openSignIn()}>Sign in</button>
          <button type="button" className="btn" onClick={() => openSignIn({ mode: 'signup' })}>Create an account</button>
        </div>
        {offer?.plans?.length > 0 && (
          <section className="col g12 acct-offer" id="plans">
            <h2 className="t-h3">Plans</h2>
            <div className="acct-plans">
              {offer.plans.map((p) => (
                <div key={p.slug} className={`admin-card col g8${p.featured ? ' featured' : ''}`}>
                  <p className="medium">{p.name}</p>
                  <p className="t-sm">{formatINR(p.price_inr)} {p.kind === 'subscription' ? `per ${per(p.interval_months)}` : `for ${p.credits} images`}</p>
                  <p className="t-meta">{p.description}</p>
                  <button type="button" className="btn btn-sm" onClick={() => { track('plan_choose', p.slug); openSignIn({ mode: 'signup', reason: `Create an account to request the ${p.name} plan.` }); }}>Choose</button>
                </div>
              ))}
            </div>
          </section>
        )}
      </section>
    );
  }

  const sub = account?.subscription;
  const withdraw = async (id) => {
    try { await authApi.withdrawRequest(id); await refreshAccount(); notify('Request withdrawn'); } catch (e) { notify(e.message); }
  };
  const ask = async (slug) => {
    try { await authApi.requestPlan(slug); await refreshAccount(); notify('Request sent. We’ll be in touch about payment.', 3500); } catch (e) { notify(e.message); }
  };
  const pendingSlugs = new Set((account?.requests || []).map((r) => r.plan.slug));

  return (
    <section className="wrap admin col g24">
      <div className="row between g16 admin-head">
        <div>
          <p className="eyebrow">Account</p>
          <h1 className="t-h2">Hello{user.name ? <>, <em>{user.name.split(' ')[0]}</em></> : ''}</h1>
          <p className="t-sm muted">{user.email}</p>
        </div>
        <div className="row g8">
          {user.staff && <Link className="btn btn-sm" to="/admin">Admin</Link>}
          <button type="button" className="btn btn-sm btn-ghost" onClick={async () => { await signOut(); navigate('/'); }}>Sign out</button>
        </div>
      </div>

      {user.staff ? (
        <div className="admin-card col g12" style={{ alignItems: 'flex-start' }}>
          <p className="medium">You’re signed in as {user.role === 'owner' ? 'the owner' : 'a contributor'}</p>
          <p className="t-sm muted">Plans, credits and licences are for customer accounts. {user.role === 'owner'
            ? 'Manage customers, plans and the catalogue in admin.' : 'Upload and manage images in admin.'}</p>
          <Link className="btn btn-sm btn-primary" to="/admin">Open admin</Link>
        </div>
      ) : (<>
      <div className="acct-grid">
        <div className="admin-card col g8">
          <p className="t-label">Plan</p>
          {sub ? (
            <>
              <p className="t-h3">{sub.plan.name}</p>
              <p className="t-sm">{formatINR(sub.plan.price_inr)} per {per(sub.plan.interval_months)} · {sub.plan.credits} downloads each {per(sub.plan.interval_months)}</p>
              <p className="t-meta">
                {sub.next_credits_at ? `Next ${sub.plan.credits} credits on ${fmtDate(sub.next_credits_at)}. Paid until ${fmtDate(sub.paid_until)}.`
                  : `Ends on ${fmtDate(sub.current_period_end)}.`}
              </p>
            </>
          ) : <p className="t-sm muted">No subscription. Choose a plan below.</p>}
        </div>
        <div className="admin-card col g8">
          <p className="t-label">Download credits</p>
          <p className="acct-big mono">{account ? account.credits : '…'}</p>
          {account?.grants?.length > 0 && (
            <ul className="acct-list">
              {account.grants.map((g) => (
                <li key={g.id}><span>{g.left} from {g.plan || 'a bonus'}</span><span className="t-meta">until {fmtDate(g.expires_at)}</span></li>
              ))}
            </ul>
          )}
        </div>
        <div className="admin-card col g8">
          <p className="t-label">Licensed images</p>
          <p className="acct-big mono">{account ? account.licences : '…'}</p>
          <p className="t-meta">Download them again any time, from any device.</p>
        </div>
      </div>

      {account?.requests?.length > 0 && (
        <div className="alert warn col g8" role="note" style={{ alignItems: 'flex-start' }}>
          {account.requests.map((r) => (
            <div key={r.id} className="row g12" style={{ width: '100%', flexWrap: 'wrap' }}>
              <span className="grow"><b>{r.plan.name}</b> requested on {fmtDate(r.created_at)}. {config.payment_instructions}</span>
              <button type="button" className="btn btn-sm btn-ghost" onClick={() => withdraw(r.id)}>Withdraw</button>
            </div>
          ))}
        </div>
      )}

      {offer?.plans?.length > 0 && (
        <section className="col g12" id="plans">
          <h2 className="t-h3">Plans</h2>
          <div className="acct-plans">
            {offer.plans.map((p) => (
              <div key={p.slug} className="admin-card col g8">
                <p className="medium">{p.name}</p>
                <p className="t-sm">{formatINR(p.price_inr)} {p.kind === 'subscription' ? `per ${per(p.interval_months)}` : `for ${p.credits} images`}</p>
                <p className="t-meta">{p.description}</p>
                {sub?.plan.slug === p.slug ? <span className="badge b-accent">Your plan</span>
                  : pendingSlugs.has(p.slug) ? <span className="badge b-neutral">Requested</span>
                    : <button type="button" className="btn btn-sm" onClick={() => ask(p.slug)}>Request</button>}
              </div>
            ))}
          </div>
        </section>
      )}
      </>)}

      {/* Someone who was a customer before joining the team keeps what they licensed. */}
      {(!user.staff || account?.licences > 0) && <Licences />}
      <PasswordForm hasPassword={user.has_password} />
    </section>
  );
}

function Licences() {
  const [data, setData] = useState({ items: [], page: 0, has_more: false, total: 0 });
  const [state, setState] = useState('loading');
  const [busy, setBusy] = useState('');
  const { notify } = useStore();

  const load = useCallback(async (page = 1) => {
    setState('loading');
    try {
      const r = await authApi.licences({ page, page_size: 24 });
      setData((d) => ({ ...r, items: page === 1 ? r.items : [...d.items, ...r.items] }));
      setState('ready');
    } catch { setState('error'); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const download = async (code) => {
    setBusy(code);
    try {
      const blob = await authApi.original(code);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = `AIStockBazar-${code}${blob.type === 'image/png' ? '.png' : blob.type === 'image/webp' ? '.webp' : '.jpg'}`;
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
    } catch (e) { notify(e.message); } finally { setBusy(''); }
  };

  return (
    <section className="col g12">
      <h2 className="t-h3">Your licensed images</h2>
      {state === 'error' && <p className="t-sm muted">Couldn’t load your licences. Reload to try again.</p>}
      {state !== 'error' && !data.items.length && state === 'ready' && (
        <p className="t-sm muted">None yet. Open any image on the <Link to="/">home page</Link> and choose License and download.</p>
      )}
      {data.items.length > 0 && (
        <div className="admin-card lib-list">
          {data.items.map((l) => (
            <div className="lib-row" key={l.id}>
              <img className="lib-thumb" src={mediaUrl(l.image.thumb_url)} alt="" style={{ backgroundColor: l.image.color }} />
              <div className="grow">
                <p className="medium lib-title">{l.image.title}</p>
                <p className="t-meta">{l.image.code} · {l.licence} licence · {fmtDate(l.created_at)}</p>
              </div>
              <button type="button" className="btn btn-sm" disabled={busy === l.image.code} onClick={() => download(l.image.code)}>
                <Icon name="arrow" />{busy === l.image.code ? 'Downloading…' : 'Download'}
              </button>
            </div>
          ))}
        </div>
      )}
      {data.has_more && <button type="button" className="btn" style={{ alignSelf: 'center' }} onClick={() => load(data.page + 1)}>Load more</button>}
    </section>
  );
}

function PasswordForm({ hasPassword }) {
  const [form, setForm] = useState({ current: '', new: '' });
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const submit = async (e) => {
    e.preventDefault();
    setMsg(''); setErr('');
    try {
      await authApi.changePassword(form);
      setForm({ current: '', new: '' });
      setMsg('Password saved. Other devices were signed out.');
    } catch (x) { setErr(x.message); }
  };
  return (
    <details className="admin-card">
      <summary className="t-sm">{hasPassword ? 'Change password' : 'Set a password'}</summary>
      <form className="col g12" style={{ marginTop: 14, maxWidth: 420 }} onSubmit={submit}>
        {hasPassword && (
          <div className="field">
            <label className="t-label" htmlFor="pw-cur">Current password</label>
            <input id="pw-cur" className="input" type="password" autoComplete="current-password" required
              value={form.current} onChange={(e) => setForm({ ...form, current: e.target.value })} />
          </div>
        )}
        <div className="field">
          <label className="t-label" htmlFor="pw-new">New password</label>
          <input id="pw-new" className="input" type="password" autoComplete="new-password" minLength={8} required
            value={form.new} onChange={(e) => setForm({ ...form, new: e.target.value })} />
          <p className="help">At least 8 characters.</p>
        </div>
        {err && <p className="help err">{err}</p>}
        {msg && <p className="help">{msg}</p>}
        <button type="submit" className="btn btn-primary" style={{ alignSelf: 'flex-start' }}>Save password</button>
      </form>
    </details>
  );
}
