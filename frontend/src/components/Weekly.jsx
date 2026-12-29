import { useEffect, useState } from 'react';
import Icon from '../icons';
import { fetchCodes, weeklyPicks } from '../lib';
import { useHome } from '../pages/Home';
import { Img } from './Library';

/** The design's weekly feature. Every preview is free, so it is called "Image of the week", not a free licence. */
export default function Weekly() {
  const h = useHome();
  const [item, setItem] = useState(null);
  useEffect(() => { fetchCodes(weeklyPicks()).then((r) => setItem(r[0] || null)).catch(() => {}); }, []);
  if (!item) return null;
  return (
    <section className="container shelf" id="special" aria-labelledby="weeklyTitle">
      <div className="weekly">
        <Img item={item} lazy />
        <div>
          <div className="kicker"><Icon name="spark" />Image of the week</div>
          <h2 id="weeklyTitle">{item.title}</h2>
          <p className="desc">A new pick every week. Save a free watermarked preview for your next moodboard.</p>
          <div className="rowBtns">
            <button type="button" className="pill dark" onClick={() => h.downloadPreview(item)}><Icon name="download" />Free preview</button>
            <button type="button" className="pill outline" onClick={() => h.preview(item)}>View image</button>
          </div>
        </div>
      </div>
    </section>
  );
}
