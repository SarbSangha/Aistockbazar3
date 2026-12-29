import { useCallback, useEffect, useState } from 'react';
import { adminApi, api, authApi } from '../api';
import { GoogleButton, useAuth } from '../auth';
import { useStore } from '../store';
import Icon from './admin/AdminIcon';
import { ActivityPanel, OverviewPanel, PlansPanel, RequestsPanel, SalesPanel } from './admin/Business';
import BrowsingPanel from './admin/Browsing';
import CustomersPanel, { CustomerModal } from './admin/Customers';
import LibraryPanel from './admin/LibraryPanel';
import TeamPanel from './admin/Team';
import UploadPanel from './admin/UploadPanel';
import { ErrorNote } from './admin/ui';
import '../styles/admin.css';

const OWNER_TABS = [
  ['overview', 'Overview'], ['requests', 'Requests'], ['customers', 'Customers'], ['browsing', 'Browsing'], ['plans', 'Plans'], ['sales', 'Sales'],
  ['upload', 'Upload'], ['library', 'Library'], ['team', 'Team'], ['activity', 'Staff log'],
];
const CONTRIBUTOR_TABS = [['upload', 'Upload'], ['library', 'Library']];

export default function Admin() {
  const { notify } = useStore();
  const auth = useAuth();
  const [session, setSession] = useState(null); // null while checking
  const [checkError, setCheckError] = useState('');
  const [tab, setTab] = useState(null);
  const [categories, setCategories] = useState([]);
  const [plans, setPlans] = useState([]);
  const [refreshKey, setRefreshKey] = useState(0);
  const [customer, setCustomer] = useState(null); // { id, planId }
  const [changed, setChanged] = useState(0);

  const check = useCallback(async () => {
    setCheckError('');
    try { setSession(await adminApi.session()); } catch (e) { setSession({ ok: false }); setCheckError(e.message); }
  }, []);

  const isOwner = session?.ok && session.role === 'owner';
  const reloadCategories = useCallback(() => api.categories().then(setCategories).catch(() => {}), []);
  const reloadPlans = useCallback(() => adminApi.plans().then(setPlans).catch(() => {}), []);
  const refreshSession = useCallback(() => adminApi.session().then(setSession).catch(() => {}), []);

  useEffect(() => { check(); }, [check, auth.user?.id]);
  useEffect(() => { if (session?.ok) reloadCategories(); }, [session?.ok, reloadCategories]);
  useEffect(() => { if (isOwner) reloadPlans(); }, [isOwner, reloadPlans]);
  useEffect(() => {
    if (session?.ok && !tab) setTab(session.role === 'owner' ? 'overview' : 'upload');
  }, [session, tab]);
  useEffect(() => {
    document.title = 'Admin · AIStockBazar';
    return () => { document.title = 'AIStockBazar — Indian stock images'; };
  }, []);

  const signOut = useCallback(async () => { await auth.signOut(); setTab(null); check(); }, [auth, check]);
  const expired = useCallback(() => { setCheckError('Your admin session ended. Sign in again.'); setSession({ ok: false }); }, []);
  const openCustomer = useCallback((id, planId = null) => setCustomer({ id, planId }), []);
  const businessChanged = useCallback(() => { setChanged((n) => n + 1); refreshSession(); }, [refreshSession]);

  if (session === null) return <section className="wrap sec-pad"><p className="t-sm muted">Checking access…</p></section>;
  if (session.needs_setup && !session.user) {
    return <SetupForm needsToken={session.setup_needs_token} onDone={(u) => { auth.setUser(u); check(); }} />;
  }
  if (!session.ok) {
    return <StaffSignIn error={checkError} user={auth.user} googleClientId={auth.config.google_client_id}
      onSignedIn={(u) => { auth.setUser(u); check(); }} onSignOut={signOut} />;
  }

  const tabs = isOwner ? OWNER_TABS : CONTRIBUTOR_TABS;
  const who = session.user ? (session.user.name || session.user.email) : 'API token';
  const panel = (id, children, keep) => ((keep || tab === id) ? (
    <div role="tabpanel" id={`panel-${id}`} aria-labelledby={`tab-${id}`} hidden={tab !== id}>{children}</div>
  ) : null);

  return (
    <section className="wrap admin">
      <div className="row between g16 admin-head">
        <div>
          <p className="eyebrow">Admin · {isOwner ? 'Owner' : 'Contributor'}</p>
          <h1 className="t-h2">{isOwner ? <>Run the <em>bazar</em></> : <>Image <em>library</em></>}</h1>
        </div>
        <div className="row g8">
          <span className="t-sm muted">{who}</span>
          {session.user && <button type="button" className="btn btn-sm btn-ghost" onClick={signOut}>Sign out</button>}
        </div>
      </div>

      <div className="tabs" role="tablist" aria-label="Admin sections">
        {tabs.map(([id, label]) => (
          <button key={id} type="button" role="tab" id={`tab-${id}`} aria-selected={tab === id} aria-controls={`panel-${id}`}
            className={`tab ${tab === id ? 'is-active' : ''}`} onClick={() => setTab(id)}>
            {label}{id === 'requests' && session.pending_requests > 0 && <span className="badge b-accent">{session.pending_requests}</span>}
          </button>
        ))}
      </div>

      {isOwner && panel('overview', <OverviewPanel key={changed} go={setTab} />)}
      {isOwner && panel('requests', <RequestsPanel key={changed} openCustomer={openCustomer} onChanged={businessChanged} notify={notify} />)}
      {isOwner && panel('customers', <CustomersPanel key={changed} notify={notify} plans={plans} openCustomer={openCustomer} />)}
      {isOwner && panel('browsing', <BrowsingPanel plans={plans} openCustomer={openCustomer} />)}
      {isOwner && panel('plans', <PlansPanel plans={plans} reloadPlans={reloadPlans} notify={notify} />)}
      {isOwner && panel('sales', <SalesPanel key={changed} openCustomer={openCustomer} />)}
      {/* Upload and library stay mounted so switching tabs never loses a half-filled upload. */}
      {panel('upload', (
        <UploadPanel session={session} categories={categories} reloadCategories={reloadCategories} onUnauthorized={expired}
          onUploaded={(n) => { notify(`Uploaded ${n} image${n === 1 ? '' : 's'}`); setRefreshKey((k) => k + 1); reloadCategories(); }} />
      ), true)}
      {panel('library', (
        <LibraryPanel categories={categories} reloadCategories={reloadCategories} refreshKey={refreshKey}
          notify={notify} onUnauthorized={expired} />
      ), true)}
      {isOwner && panel('team', <TeamPanel notify={notify} />)}
      {isOwner && panel('activity', <ActivityPanel />)}

      {customer && (
        <CustomerModal id={customer.id} plans={plans} initialPlanId={customer.planId} notify={notify}
          onClose={() => setCustomer(null)} onChanged={businessChanged} />
      )}
    </section>
  );
}

function SetupForm({ needsToken, onDone }) {
  const [form, setForm] = useState({ email: '', name: '', password: '', token: '' });
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const submit = async (e) => {
    e.preventDefault(); setErr(''); setBusy(true);
    try { onDone((await adminApi.setup(form)).user); } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  return (
    <section className="wrap sec-pad">
      <form className="admin-card signin col g16" onSubmit={submit}>
        <p className="eyebrow">Admin setup</p>
        <h1 className="t-h2">Create the <em>owner</em></h1>
        <p className="t-sm muted">This is a one-time step. The owner can then add the rest of the team, each with their own sign-in.</p>
        <div className="field"><label className="t-label" htmlFor="su-email">Email</label>
          <input id="su-email" className="input" type="email" autoComplete="username" required value={form.email} onChange={set('email')} autoFocus /></div>
        <div className="field"><label className="t-label" htmlFor="su-name">Name</label>
          <input id="su-name" className="input" autoComplete="name" value={form.name} onChange={set('name')} /></div>
        <div className="field"><label className="t-label" htmlFor="su-pw">Password</label>
          <input id="su-pw" className="input" type="password" autoComplete="new-password" required minLength={10} value={form.password} onChange={set('password')} />
          <p className="help">At least 10 characters.</p></div>
        {needsToken && (
          <div className="field"><label className="t-label" htmlFor="su-token">Setup token</label>
            <input id="su-token" className="input" type="password" autoComplete="off" required value={form.token} onChange={set('token')} />
            <p className="help">The server’s <code>ADMIN_TOKEN</code> (on Render: Environment). It proves you run this site.</p></div>
        )}
        <ErrorNote text={err} />
        <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'Creating…' : 'Create owner account'}</button>
      </form>
    </section>
  );
}

function StaffSignIn({ error, user, googleClientId, onSignedIn, onSignOut }) {
  const [form, setForm] = useState({ email: '', password: '' });
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setErr(''); setBusy(true);
    try { onSignedIn((await authApi.login(form)).user); } catch (x) { setErr(x.message); } finally { setBusy(false); }
  };
  const google = async (credential) => {
    setErr('');
    try { onSignedIn((await authApi.google(credential)).user); } catch (x) { setErr(x.message); }
  };
  if (user) {
    return (
      <section className="wrap sec-pad">
        <div className="admin-card signin col g16">
          <p className="eyebrow">Admin</p>
          <h1 className="t-h2">Staff <em>only</em></h1>
          <p className="t-sm muted">You’re signed in as {user.email}, which isn’t a team account. Ask an owner to add you under Team, or sign out and use your staff sign-in.</p>
          <button type="button" className="btn btn-primary" onClick={onSignOut}>Sign out</button>
        </div>
      </section>
    );
  }
  return (
    <section className="wrap sec-pad">
      <form className="admin-card signin col g16" onSubmit={submit}>
        <p className="eyebrow">Admin</p>
        <h1 className="t-h2">Staff <em>sign in</em></h1>
        <div className="field"><label className="t-label" htmlFor="ad-email">Email</label>
          <input id="ad-email" className="input" type="email" autoComplete="username" required value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })} autoFocus /></div>
        <div className="field"><label className="t-label" htmlFor="ad-pw">Password</label>
          <input id="ad-pw" className="input" type="password" autoComplete="current-password" required value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })} /></div>
        <ErrorNote text={err || error} />
        <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        {googleClientId && <div className="row" style={{ justifyContent: 'center' }}><GoogleButton clientId={googleClientId} onCredential={google} /></div>}
      </form>
    </section>
  );
}
