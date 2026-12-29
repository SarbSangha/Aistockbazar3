import { Link } from 'react-router-dom';
import { useAuth } from '../auth';
import Icon from '../icons';
import { jumpTo, plural } from '../lib';
import { useHome } from '../pages/Home';
import { CollectionsDialog, MatchDialog } from './dialogs';
import { PricingDialog } from './shop';

export function Brand() {
  return <><img src="/mark.svg" alt="" /><span><strong>AI</strong>StockBazar</span></>;
}

export default function Header() {
  const h = useHome();
  const { user, openSignIn } = useAuth();
  const inCart = h.cart.list.length;
  return (
    <header>
      <div className="container bar">
        <a className="brand" href="/" onClick={(e) => { e.preventDefault(); h.change({}, false); window.scrollTo({ top: 0 }); }}><Brand /></a>
        <nav>
          <button type="button" id="browse" className="active" onClick={() => h.change()}>Explore</button>
          <button type="button" id="collections" aria-label="Collections" onClick={() => h.openBox(CollectionsDialog, {}, 'wide')}>
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeLinejoin="round" strokeWidth="1.8">
              <path d="M2 8h20v13H2zM4 5h16M6 2h12M3 18l6-5 5 4 3-3 5 4" />
            </svg>Collections
          </button>
          <button type="button" className="navStudio" onClick={() => jumpTo('studio')}>Layout studio</button>
          <button type="button" className="navGuide" onClick={() => jumpTo('guide')}>Usage guide</button>
        </nav>
        <div className="actions">
          <button type="button" className="navPricing" aria-haspopup="dialog" aria-controls="box" onClick={() => h.openBox(PricingDialog, {}, 'wide')}>Pricing</button>
          <span className="barRule" aria-hidden="true" />
          <div className="barIcons">
            <button type="button" id="saved" className="iconBtn" title="Saved images" aria-label={`Saved images, ${h.saved.length}`} onClick={() => h.change({ favs: true })}>
              <Icon name="heart" /><b hidden={!h.saved.length}>{h.saved.length}</b>
            </button>
            <button type="button" id="cartBtn" className="iconBtn" title="Shopping cart" aria-label={`Shopping cart, ${plural(inCart, 'image')}`} onClick={h.openCart}>
              <Icon name="cart" /><b hidden={!inCart}>{inCart}</b>
            </button>
            {user ? (
              <Link id="me" className="iconBtn" to="/account" title="My dashboard" aria-label="My dashboard"><Icon name="user" /></Link>
            ) : (
              <button type="button" id="me" className="iconBtn" title="Sign in" aria-label="Sign in" onClick={() => openSignIn()} disabled={user === undefined}><Icon name="user" /></button>
            )}
          </div>
          <button type="button" id="matchBtn" className="pill dark" aria-label="Style Match" title="Style Match" onClick={() => h.openBox(MatchDialog, {}, 'wide')}>
            <Icon name="spark" /><span>Style Match</span>
          </button>
        </div>
      </div>
    </header>
  );
}
