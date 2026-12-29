import { Link } from 'react-router-dom';
import { jumpTo } from '../lib';
import { useHome } from '../pages/Home';
import { AboutDialog, CollectionsDialog } from './dialogs';
import { Brand } from './Header';
import { PricingDialog } from './shop';

export default function Footer() {
  const h = useHome();
  return (
    <footer>
      <div className="container">
        <a className="brand" href="/" onClick={(e) => { e.preventDefault(); h.change({}, false); window.scrollTo({ top: 0 }); }}><Brand /></a>
        <span className="footerNote">Indian stock images</span>
        <button type="button" onClick={() => jumpTo('studio')}>Layout studio</button>
        <button type="button" onClick={() => jumpTo('guide')}>Usage guide</button>
        <button type="button" id="footerSets" onClick={() => h.openBox(CollectionsDialog, {}, 'wide')}>Collections</button>
        <button type="button" aria-haspopup="dialog" onClick={() => h.openBox(PricingDialog, {}, 'wide')}>Pricing</button>
        <button type="button" onClick={h.openCart}>Cart{h.cart.list.length > 0 && ` (${h.cart.list.length})`}</button>
        <Link className="footerLink" to="/account">My dashboard</Link>
        <button type="button" id="info" onClick={() => h.openBox(AboutDialog)}>About</button>
      </div>
    </footer>
  );
}
