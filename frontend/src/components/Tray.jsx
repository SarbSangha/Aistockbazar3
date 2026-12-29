import { useEffect, useState } from 'react';
import Icon from '../icons';
import { fetchCodes } from '../lib';
import { useHome } from '../pages/Home';
import { Img, Mini } from './Library';
import { CompareDialog } from './shop';

/** Images picked for comparison, at the bottom of the page. */
export default function Tray() {
  const h = useHome();
  const { list, remove } = h.compare;
  const [items, setItems] = useState([]);
  const key = list.join(',');
  useEffect(() => {
    let live = true;
    const codes = key ? key.split(',') : [];
    fetchCodes(codes).then((r) => {
      if (!live) return;
      setItems(r);
      const gone = codes.filter((c) => !r.some((i) => i.code === c));
      if (gone.length) remove(...gone);
    }).catch(() => {});
    return () => { live = false; };
  }, [key, remove]);
  if (!list.length) return null;
  return (
    <aside id="tray" aria-label="Images to compare">
      {items.filter((i) => list.includes(i.code)).map((i) => (
        <button type="button" className="trayItem" key={i.code} aria-label={`Remove ${i.title} from comparison`} onClick={() => remove(i.code)}>
          <Img item={i} /><Icon name="x" />
        </button>
      ))}
      <button type="button" className="pill dark" onClick={() => h.openBox(CompareDialog, {}, 'wide comparing')}>Compare ({list.length})</button>
      <Mini icon="x" label="Clear comparison" onClick={() => remove(...list)} />
    </aside>
  );
}
