import { mediaUrl } from '../api';
import { useHome } from '../pages/Home';
import { CollectionsDialog } from './dialogs';

/** "Handpicked collections": the featured collections (up to three), each as a three-picture mosaic. */
export default function Shelf() {
  const h = useHome();
  const featured = h.collections.filter((c) => c.featured && c.count);
  const shown = (featured.length ? featured : h.collections.filter((c) => c.count)).slice(0, 3);
  if (!shown.length) return null;
  return (
    <section className="container shelf" id="themes" aria-labelledby="curated">
      <div className="sectionTitle">
        <h2 id="curated">Handpicked collections</h2>
        <button type="button" className="pill outline" id="seeSets" onClick={() => h.openBox(CollectionsDialog, {}, 'wide')}>View all</button>
      </div>
      <div className="triptych">
        {shown.map((c) => (
          <button type="button" key={c.slug} className="collection" onClick={() => h.change({ group: { title: c.name, collection: c.slug } })}>
            <div className="mosaic">
              {(c.preview_urls.length ? c.preview_urls : [c.cover_url]).filter(Boolean).slice(0, 3)
                .map((u) => <img key={u} src={mediaUrl(u)} alt="" loading="lazy" />)}
            </div>
            <div className="setLabel"><strong>{c.name}</strong><span>{c.count} images</span></div>
          </button>
        ))}
      </div>
    </section>
  );
}
