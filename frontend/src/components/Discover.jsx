import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { EDITORS_PICKS, fetchCodes, festivalCodes, FOR_YOU_START, isUpload, KITES, normalize, STUDIO_EXCLUSIVES, TRENDING_PICKS } from '../lib';
import { useHome } from '../pages/Home';
import { useStore } from '../store';
import { Card } from './Library';

const unique = (items) => [...new Map(items.map((i) => [i.code, i])).values()];

// [name, caption (text, or a function of the images), loader]
const SHELVES = [
  ['Fresh arrivals',
    (items) => (items.some(isUpload) ? 'The newest images in the catalogue.' : 'A rooftop celebration in Ahmedabad. Four new images from our Uttarayan series.'),
    // Your newest uploads come first; until there are four, the Uttarayan series fills the row.
    async () => {
      const [r, kites] = await Promise.all([api.images({ sort: 'newest', page_size: 12 }), fetchCodes(KITES)]);
      return unique([...r.items.map(normalize).filter(isUpload), ...kites]).slice(0, 12);
    }],
  ['Editor’s picks', 'Portraits, street food and city life selected by the studio.', () => fetchCodes(EDITORS_PICKS)],
  ['Trending now', 'The most downloaded images, with a selection from our editors.', async () => {
    const [r, picks] = await Promise.all([api.images({ sort: 'popular', page_size: 12 }), fetchCodes(TRENDING_PICKS)]);
    return unique([...r.items.filter((i) => i.downloads > 0).map(normalize), ...picks]).slice(0, 12);
  }],
  ['Upcoming festivals', 'Seasonal collections for Uttarayan, Holi and Diwali.', () => fetchCodes(festivalCodes())],
  ['Studio exclusives', 'Original AIStockBazar artwork.', () => fetchCodes(STUDIO_EXCLUSIVES)],
  ['Recently viewed', 'Images you’ve opened on this device.', ({ viewed }) => fetchCodes(viewed)],
  ['For you', 'Suggestions based on your saved images and recent views.', async ({ viewed, saved }) => {
    const likes = [...new Set([...saved.slice(0, 20), ...viewed.slice(0, 4)])];
    const items = likes.length ? (await api.recommend(likes, 12)).map(normalize) : [];
    return items.length ? items : fetchCodes(FOR_YOU_START);
  }],
];
const VIEWED = 5;

/** "More to explore" (design v3.2): seven shelves of four images, one at a time. */
export default function Discover() {
  const h = useHome();
  const { viewed, saved } = useStore();
  const [n, setN] = useState(0);
  const [shelf, setShelf] = useState({ n: -1, items: [], error: false });
  const taste = useRef(null);
  taste.current = { viewed: viewed.list, saved };
  const [name, caption, load] = SHELVES[n];

  // "Recently viewed" follows along; the others are read when picked, so cards don't move as you save them.
  const follow = n === VIEWED ? viewed.list.join(',') : '';
  useEffect(() => {
    let live = true;
    SHELVES[n][2](taste.current)
      .then((items) => live && setShelf({ n, items, error: false }))
      .catch(() => live && setShelf({ n, items: [], error: true }));
    return () => { live = false; };
  }, [n, follow]);

  const ready = shelf.n === n;
  const items = ready ? shelf.items : [];
  return (
    <section className="container shelf" id="discover" aria-labelledby="discoverTitle">
      <div className="sectionTitle">
        <h2 id="discoverTitle">More to explore</h2>
        <button type="button" className="pill outline" hidden={ready && !items.length} disabled={!ready}
          onClick={() => h.change({ group: { title: name, items } })}>View all</button>
      </div>
      <div id="shelfMenu" aria-label="Choose a selection">
        {SHELVES.map(([label], i) => (
          <button type="button" className="pick" key={label} aria-pressed={i === n}
            onClick={(e) => { setN(i); e.currentTarget.scrollIntoView({ block: 'nearest', inline: 'nearest' }); }}>{label}</button>
        ))}
      </div>
      <p id="shelfCaption">{typeof caption === 'string' ? caption : caption(items)}</p>
      <div id="shelfGrid" aria-busy={!ready}>
        {!ready && [0, 1, 2, 3].map((i) => <article className="card loading" key={i} aria-hidden="true" />)}
        {items.slice(0, 4).map((item) => <Card key={item.code} item={item} index={10} />)}
        {ready && !items.length && <p className="desc">{shelf.error ? 'These images could not load. Choose another selection or reload the page.' : n === VIEWED ? 'Open an image to see it here.' : 'Nothing here yet.'}</p>}
      </div>
    </section>
  );
}
