import { Link } from 'react-router-dom';
import { useAuth } from '../auth';
import Icon from '../icons';
import { jumpTo } from '../lib';
import { useHome } from '../pages/Home';
import { CollectionsDialog, MatchDialog } from './dialogs';

export function Brand() {
  return <><img src="/mark.svg" alt="" /><span><strong>AI</strong>StockBazar</span></>;
}

export default function Header() {
  const h = useHome();
  const { user, account, openSignIn } = useAuth();
  const credits = account?.credits;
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
          <button type="button" id="saved" aria-label="Saved images" onClick={() => h.change({ favs: true })}>
            <Icon name="heart" /><span>Saved</span><b hidden={!h.saved.length}>{h.saved.length}</b>
          </button>
          {user ? (
            <Link id="account" to="/account" aria-label={`Your account${credits != null ? `, ${credits} credits` : ''}`}>
              <Icon name="user" /><span>Account</span>{credits > 0 && <b>{credits}</b>}
            </Link>
          ) : (
            <button type="button" id="account" onClick={() => openSignIn()} disabled={user === undefined}>
              <Icon name="user" /><span>Sign in</span>
            </button>
          )}
          <button type="button" className="pill dark" onClick={() => h.openBox(MatchDialog, {}, 'wide')}><Icon name="spark" />Style Match</button>
        </div>
      </div>
    </header>
  );
}
