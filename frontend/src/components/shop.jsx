/** Design v3.2's cart, pricing, compare, share and full-screen dialogs, on the site's real plans and credits. */
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { authApi, formatINR } from '../api';
import { useAuth } from '../auth';
import Icon from '../icons';
import { fetchCodes, per, plural, saveBlob } from '../lib';
import { useHome } from '../pages/Home';
import { track } from '../track';
import { Img, Mini, SaveButton } from './Library';

const EXT = { 'image/png': '.png', 'image/webp': '.webp', 'image/jpeg': '.jpg' };
async function downloadOriginal(code) {
  const blob = await authApi.original(code);
  saveBlob(blob, `AIStockBazar-${code}${EXT[blob.type] || '.jpg'}`);
}

/* ---------- Pricing ---------- */

export function PricingDialog() {
  const h = useHome();
  const { user, account, offer, config, openSignIn, refreshAccount } = useAuth();
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState('');
  useEffect(() => { track('plans_view'); }, []);
  const pending = new Set((account?.requests || []).map((r) => r.plan.slug));
  const current = account?.subscription?.plan.slug;

  const request = async (plan) => {
    setBusy(plan.slug);
    setMsg('');
    try {
      await authApi.requestPlan(plan.slug);
      await refreshAccount();
      setMsg(`${plan.name} requested. ${config.payment_instructions}`);
    } catch (e) { setMsg(e.message); } finally { setBusy(''); }
  };
  const choose = (plan) => {
    if (user) { request(plan); return; }
    track('plan_choose', plan.slug);
    openSignIn({
      mode: 'signup', reason: `Create an account or sign in to request the ${plan.name} plan.`,
      then: (u) => (u.staff ? setMsg('You’re signed in with a team account. Plans are for customer accounts.') : request(plan)),
    });
  };

  return (
    <>
      <h2 id="dialogTitle">Pricing</h2>
      <p className="desc">Each credit licenses one image: the full-resolution original, without a watermark. Previews are always free.</p>
      {!offer ? <p className="desc">Loading…</p> : !offer.plans.length ? <p className="desc">Plans could not load, or none are on offer right now. Please try again later.</p> : (
        <div className="planGrid">
          {offer.plans.map((p) => (
            <section key={p.slug}>
              <strong>{p.name}</strong>
              <h3>{formatINR(p.price_inr)}</h3>
              <p>{p.kind === 'subscription' ? `Per ${per(p.interval_months)}, ${plural(p.credits, 'credit')}` : `${plural(p.credits, 'credit')}, paid once`}</p>
              <p>{p.description}</p>
              {user?.staff ? null : current === p.slug ? <p className="planState"><Icon name="check" />Your plan</p>
                : pending.has(p.slug) ? <p className="planState"><Icon name="check" />Requested</p>
                  : <button type="button" className="pill dark" disabled={!!busy || user === undefined} onClick={() => choose(p)}>{busy === p.slug ? 'Sending…' : 'Request plan'}</button>}
            </section>
          ))}
        </div>
      )}
      {msg && <p className="shopNote" role="status">{msg}</p>}
      <p className="desc">{user?.staff ? 'You’re signed in with a team account. Plans are for customer accounts.'
        : 'You aren’t charged on this page. Send a request and we’ll contact you about payment.'}</p>
      <div className="rowBtns">
        {h.cart.list.length > 0 && <button type="button" className="pill outline" onClick={h.openCart}><Icon name="cart" />Back to cart</button>}
        {user && <Link className="pill outline linkPill" to="/account">My dashboard</Link>}
      </div>
    </>
  );
}

/* ---------- Cart ---------- */

export function CartDialog() {
  const h = useHome();
  const { list, remove } = h.cart;
  const { user, account, openSignIn, refreshAccount } = useAuth();
  const [items, setItems] = useState(null); // null = loading
  const [failed, setFailed] = useState(false);
  const [licensed, setLicensed] = useState(null); // codes already licensed; null = not known yet
  const [done, setDone] = useState([]); // licensed in this dialog, ready to download
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState('');
  const first = useRef(list);

  useEffect(() => {
    let live = true;
    const codes = first.current;
    fetchCodes(codes).then((r) => {
      if (!live) return;
      setItems(r);
      const gone = codes.filter((c) => !r.some((i) => i.code === c));
      if (gone.length) remove(...gone); // no longer in the catalogue
    }).catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [remove]);

  useEffect(() => {
    setLicensed(null);
    if (!user || user.staff) return undefined;
    let live = true;
    const codes = first.current;
    if (!codes.length) { setLicensed(new Set()); return undefined; }
    authApi.licences({ codes: codes.join(','), page_size: 100 })
      .then((r) => live && setLicensed(new Set(r.items.map((l) => l.image.code))))
      .catch((e) => live && setMsg(e.message));
    return () => { live = false; };
  }, [user]);

  const inCart = (items || []).filter((i) => list.includes(i.code));
  const need = inCart.filter((i) => !licensed?.has(i.code)).length;
  const credits = account?.credits ?? 0;

  const licenseAll = async () => {
    setBusy('all');
    setMsg('');
    let left = credits;
    let count = 0;
    try {
      for (const item of inCart) { // one at a time: if one fails, the rest stay in the cart
        const r = await authApi.license(item.code);
        left = r.credits;
        if (r.spent) count += 1;
        setDone((d) => [...d, item]);
        remove(item.code);
      }
      setMsg(`${count ? `Licensed ${plural(count, 'image')}. ` : ''}${plural(left, 'credit')} left.`);
    } catch (e) {
      setMsg(`${count ? `Licensed ${plural(count, 'image')}, then stopped: ` : ''}${e.message}`);
    } finally {
      setBusy('');
      refreshAccount().catch(() => {});
    }
  };
  const fetchOne = async (code) => {
    setBusy(code);
    try { await downloadOriginal(code); } catch (e) { setMsg(e.message); } finally { setBusy(''); }
  };

  let sum = null;
  let action = null;
  if (inCart.length) {
    if (!user) {
      sum = 'Each image uses one download credit. Sign in to use your credits or choose a plan.';
      action = <button type="button" className="pill dark" disabled={user === undefined} onClick={() => openSignIn({ reason: 'Sign in to license the images in your cart.' })}><Icon name="user" />Sign in to license</button>;
    } else if (user.staff) {
      sum = 'You’re signed in with a team account. Licensing is for customer accounts.';
    } else if (!licensed || !account) {
      sum = 'Checking your credits…';
    } else if (credits >= need) {
      sum = need ? `You have ${plural(credits, 'credit')}. This uses ${need}.` : 'You’ve already licensed these images.';
      action = <button type="button" className="pill dark" disabled={!!busy} onClick={licenseAll}>{busy === 'all' ? 'Licensing…' : need ? `License ${plural(need, 'image')} · ${plural(need, 'credit')}` : 'Get originals'}</button>;
    } else {
      sum = `You need ${plural(need, 'credit')} and have ${credits}. Choose a plan, or remove some images.`;
    }
  }

  return (
    <>
      <h2 id="dialogTitle">Shopping cart</h2>
      <p className="desc">{failed ? 'Your cart could not load. Check your connection and open it again.'
        : items === null ? 'Loading…' : inCart.length ? `${plural(inCart.length, 'image')} to license` : done.length ? 'Your images are ready.' : 'Your cart is empty. Open an image and choose Add to cart.'}</p>
      {inCart.map((i) => (
        <div className="item" key={i.code}>
          <Img item={i} />
          <div className="grow">
            <button type="button" className="textLink" onClick={() => h.preview(i)}>{i.title}</button>
            <p>{i.code} · {licensed?.has(i.code) ? 'Already licensed' : '1 credit'}</p>
          </div>
          <Mini icon="x" label={`Remove ${i.title} from cart`} title="Remove from cart" onClick={() => { remove(i.code); track('cart_remove', i.code); }} />
        </div>
      ))}
      {done.map((i) => (
        <div className="item" key={i.code}>
          <Img item={i} />
          <div className="grow"><strong>{i.title}</strong><p>{i.code} · Licensed</p></div>
          <button type="button" className="pill outline" disabled={!!busy} onClick={() => fetchOne(i.code)}><Icon name="download" />{busy === i.code ? 'Downloading…' : 'Download original'}</button>
        </div>
      ))}
      {sum && <p className="desc">{sum}</p>}
      {msg && <p className="shopNote" role="status">{msg}</p>}
      <div className="rowBtns">
        {inCart.length || done.length ? null : <button type="button" className="pill dark" onClick={() => h.change()}>Explore images</button>}
        {!user?.staff && <button type="button" className={`pill ${action || !inCart.length ? 'outline' : 'dark'}`} onClick={() => h.openBox(PricingDialog, {}, 'wide')}>See pricing</button>}
        {done.length > 0 && <Link className="pill outline linkPill" to="/account">All my licensed images</Link>}
        {action}
      </div>
    </>
  );
}

/* ---------- Compare ---------- */

export function CompareDialog() {
  const h = useHome();
  const { list, remove } = h.compare;
  const [items, setItems] = useState(null);
  const first = useRef(list);
  useEffect(() => { fetchCodes(first.current).then(setItems).catch(() => setItems([])); }, []);
  const { closeBox } = h;
  useEffect(() => { if (!list.length) closeBox(); }, [list.length, closeBox]);
  return (
    <>
      <h2 id="dialogTitle">Compare images</h2>
      <p className="desc">Select an image to see its details.</p>
      <div className="comparisons">
        {(items || []).filter((i) => list.includes(i.code)).map((i) => (
          <div key={i.code}>
            <button type="button" className="thumbBtn" onClick={() => h.preview(i)}><Img item={i} /><span>{i.title}</span></button>
            <p>{i.code} · {i.typeLabel}</p>
            <p>{i.width} × {i.height} px · {i.orientation}</p>
            <p>{i.category}{i.moods.length > 0 && ` · ${i.moods.join(', ')} tones`}</p>
            <div className="rowBtns">
              <SaveButton item={i} full />
              <button type="button" className="pill outline" onClick={() => remove(i.code)}>Remove</button>
            </div>
          </div>
        ))}
      </div>
      {items && !items.length && <p className="desc">These images could not load. Try again.</p>}
      <div className="rowBtns"><button type="button" className="pill outline" onClick={closeBox}>Continue browsing</button></div>
    </>
  );
}

/* ---------- Share ---------- */

export function ShareDialog({ codes, title }) {
  const h = useHome();
  const link = useRef(null);
  const one = codes.length === 1;
  const url = `${window.location.origin}/#${one ? 'image' : 'set'}=${codes.join(',')}`;
  const copy = async () => {
    link.current.select();
    try { await navigator.clipboard.writeText(url); h.notify('Link copied'); } catch { h.notify('Press Ctrl or Cmd + C to copy'); }
  };
  return (
    <>
      <h2 id="dialogTitle">{one ? 'Share image' : 'Share shortlist'}</h2>
      <p className="desc">{one ? `Anyone with this link can open ${title ? `“${title}”` : 'this image'}.` : `Anyone with this link can open these ${codes.length} images.`}</p>
      <label className="field">Link<input ref={link} readOnly value={url} onFocus={(e) => e.target.select()} /></label>
      <div className="rowBtns"><button type="button" className="pill dark" onClick={copy}>Copy link</button></div>
    </>
  );
}

/* ---------- Full screen ---------- */

export function ZoomDialog({ item }) {
  const h = useHome();
  return (
    <div className="zoomStage">
      <img src={item.preview} alt={item.title} />
      <div id="dialogTitle">{item.title} · {item.code}</div>
      <button type="button" className="pill outline" onClick={() => h.preview(item)}>Image details</button>
    </div>
  );
}
