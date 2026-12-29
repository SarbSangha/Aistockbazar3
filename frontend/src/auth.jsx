import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { authApi } from './api';
import { useDialog } from './components/useDialog';
import Icon from './icons';

const AuthContext = createContext(null);

/**
 * Who is signed in, their plan and credits, the plans on offer, and the sign-in dialog.
 * `user` is undefined while checking, null when signed out.
 */
export function AuthProvider({ children }) {
  const [user, setUser] = useState(undefined);
  const [config, setConfig] = useState({ google_client_id: null, payment_instructions: '' });
  const [account, setAccount] = useState(null);
  const [offer, setOffer] = useState(null); // { plans, single_from_inr }
  const [dialog, setDialog] = useState(null); // { mode, reason }
  const after = useRef(null);

  useEffect(() => {
    authApi.me().then((r) => setUser(r.user)).catch(() => setUser(null));
    authApi.config().then(setConfig).catch(() => {});
    authApi.plans().then(setOffer).catch(() => setOffer({ plans: [], single_from_inr: null }));
  }, []);

  const refreshAccount = useCallback(async () => {
    try {
      const a = await authApi.account();
      setAccount(a);
      return a;
    } catch (e) {
      if (e.status === 401) { setUser(null); setAccount(null); }
      throw e;
    }
  }, []);

  useEffect(() => {
    if (user) refreshAccount().catch(() => {});
    else setAccount(null);
  }, [user, refreshAccount]);

  /** Opens the sign-in dialog; `then` runs once the visitor is signed in. */
  const openSignIn = useCallback((opts = {}) => {
    after.current = opts.then || null;
    setDialog({ mode: opts.mode || 'signin', reason: opts.reason || '' });
  }, []);

  /** Runs `fn` now if signed in, otherwise after signing in. */
  const requireUser = useCallback((fn, reason) => {
    if (user) fn(user);
    else openSignIn({ reason, then: fn });
  }, [user, openSignIn]);

  const signedIn = useCallback((u) => {
    setUser(u);
    setDialog(null);
    const fn = after.current;
    after.current = null;
    if (fn) setTimeout(() => fn(u), 0);
  }, []);

  const signOut = useCallback(async () => {
    try { await authApi.logout(); } finally { setUser(null); setAccount(null); }
  }, []);

  const value = useMemo(() => ({
    user, config, account, offer, refreshAccount, openSignIn, requireUser, signOut, setUser: signedIn,
  }), [user, config, account, offer, refreshAccount, openSignIn, requireUser, signOut, signedIn]);

  return (
    <AuthContext.Provider value={value}>
      {children}
      <SignInDialog state={dialog} onClose={() => { setDialog(null); after.current = null; }} onDone={signedIn}
        googleClientId={config.google_client_id} />
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}

function SignInDialog({ state, onClose, onDone, googleClientId }) {
  const ref = useDialog(!!state, onClose);
  const [mode, setMode] = useState('signin');
  const [form, setForm] = useState({ name: '', email: '', password: '' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (state) { setMode(state.mode); setError(''); setForm((f) => ({ ...f, password: '' })); }
  }, [state]);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError('');
    try {
      const body = { email: form.email.trim(), password: form.password };
      const r = mode === 'signup' ? await authApi.signup({ ...body, name: form.name.trim() }) : await authApi.login(body);
      onDone(r.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };
  const google = useCallback(async (credential) => {
    setError('');
    try { onDone((await authApi.google(credential)).user); } catch (err) { setError(err.message); }
  }, [onDone]);

  const signup = mode === 'signup';
  return (
    <dialog className="auth-dialog" ref={ref} aria-labelledby="auth-title">
      <button type="button" className="auth-x" aria-label="Close" onClick={onClose}><Icon name="close" /></button>
      <h2 id="auth-title">{signup ? 'Create your account' : 'Sign in'}</h2>
      {state?.reason && <p className="auth-reason">{state.reason}</p>}
      {googleClientId && state && (
        <>
          <GoogleButton clientId={googleClientId} onCredential={google} text={signup ? 'signup_with' : 'signin_with'} />
          <p className="auth-or"><span>or with email</span></p>
        </>
      )}
      <form onSubmit={submit} className="auth-form">
        {signup && (
          <label>Name<input value={form.name} onChange={set('name')} autoComplete="name" maxLength={120} /></label>
        )}
        <label>Email<input type="email" required value={form.email} onChange={set('email')} autoComplete="email" maxLength={254} /></label>
        <label>Password
          <input type="password" required minLength={signup ? 8 : undefined} value={form.password} onChange={set('password')}
            autoComplete={signup ? 'new-password' : 'current-password'} maxLength={200} />
        </label>
        {signup && <small>At least 8 characters. While you’re signed in, we keep a record of what you search, view and download with your account.</small>}
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button type="submit" className="pill dark" disabled={busy}>{busy ? 'Please wait…' : signup ? 'Create account' : 'Sign in'}</button>
      </form>
      <p className="auth-switch">
        {signup ? 'Already have an account?' : 'New to AIStockBazar?'}{' '}
        <button type="button" onClick={() => { setMode(signup ? 'signin' : 'signup'); setError(''); }}>
          {signup ? 'Sign in' : 'Create an account'}
        </button>
      </p>
      {!signup && <p className="auth-fine">Forgot your password? Write to us and we’ll reset it.</p>}
    </dialog>
  );
}

let gsiLoading = null;
function loadGoogle() {
  if (window.google?.accounts?.id) return Promise.resolve();
  gsiLoading ??= new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = 'https://accounts.google.com/gsi/client';
    s.async = true;
    s.onload = resolve;
    s.onerror = () => { gsiLoading = null; reject(new Error('Google sign-in could not load')); };
    document.head.append(s);
  });
  return gsiLoading;
}

/** Google's own "Sign in with Google" button (Google Identity Services). */
export function GoogleButton({ clientId, onCredential, text = 'signin_with' }) {
  const box = useRef(null);
  const cb = useRef(onCredential);
  cb.current = onCredential;
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    loadGoogle().then(() => {
      if (!live || !box.current) return;
      window.google.accounts.id.initialize({ client_id: clientId, callback: (r) => cb.current(r.credential) });
      window.google.accounts.id.renderButton(box.current, { theme: 'outline', size: 'large', text, width: 320, shape: 'pill' });
    }).catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [clientId, text]);
  if (failed) return <p className="auth-fine">Google sign-in is unavailable right now. Use email instead.</p>;
  return <div className="auth-google" ref={box} />;
}
