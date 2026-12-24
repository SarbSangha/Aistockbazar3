import { mediaUrl } from './api';

/* ---------- catalogue facts the design relies on ---------- */

// The hero slides are fixed artwork (wide banners shipped with the site); each links to its catalogue image.
export const FEATURES = [
  { code: 'AB-rajasthan', src: '/hero/rajasthan.jpg', place: 'Thar Desert, Rajasthan', alt: 'A woman in an orange veil in the Thar Desert' },
  { code: 'AB-alleppey', src: '/hero/alleppey.jpg', place: 'Alappuzha, Kerala', alt: 'Dawn on the Kerala backwaters' },
  { code: 'AB-holi', src: '/hero/holi.jpg', place: 'Holi celebrations', alt: 'Friends celebrating Holi' },
];

// Where to crop the three wide banners so the subject stays in frame (the design's object-position).
const FOCUS = { 'AB-holi': '72% 44%', 'AB-alleppey': '73% 50%', 'AB-rajasthan': '74% 50%' };
export const focusOf = (item) => FOCUS[item?.code] || '50% 50%';

export const TRY_TERMS = ['Diwali', 'Indian family', 'Kerala', 'Chai'];
export const TYPES = ['All images', 'Photos', 'Illustrations'];
export const MOODS = ['Any', 'Warm', 'Calm', 'Bright'];
export const FORMATS = ['Any', 'Landscape', 'Portrait', 'Square'];
const KIND = { Photos: 'photo', Illustrations: 'illustration' };

// Style Match: three pairs of contrasting images (missing ones are replaced at random).
export const MATCH_ROUNDS = [['AB-0', 'AB-6'], ['AB-2', 'AB-7'], ['AB-5', 'AB-8']];
// Images in the "What catches your eye?" fan, the studio's first picks and the colour examples.
export const PROMO_FAN = ['AB-2', 'AB-0', 'AB-6'];
export const STUDIO_POOL = ['AB-rajasthan', 'AB-alleppey', 'AB-5', 'AB-7', 'AB-2'];
export const COLOUR_EXAMPLES = ['AB-0', 'AB-6', 'AB-8'];

/** API image → what the page uses. */
export function normalize(img) {
  return {
    ...img,
    src: mediaUrl(img.url), // 960 px: cards, studio, moodboard
    thumb: mediaUrl(img.thumb_url), // 480 px: small tiles
    preview: mediaUrl(img.preview_url), // 1600 px, watermarked: the preview dialog and its download
    typeLabel: img.kind === 'photo' ? 'Photo' : img.kind === 'vector' ? 'Vector' : 'Illustration',
  };
}

/* ---------- search state ---------- */

export const blank = () => ({
  q: '', cat: 'All', type: 'All images', mood: 'Any', format: 'Any',
  group: null, // { title, collection } from the server, or { title, items } for a fixed list
  favs: false,
  personal: null, // Style Match results (items)
});

/** Query parameters for /api/images. */
export function apiParams(s, categories) {
  return {
    q: s.q || undefined,
    category: s.cat === 'All' ? undefined : categories.find((c) => c.name === s.cat)?.slug,
    kind: KIND[s.type],
    mood: s.mood === 'Any' ? undefined : s.mood.toLowerCase(),
    orientation: s.format === 'Any' ? undefined : s.format.toLowerCase(),
    collection: s.group?.collection,
  };
}

/** The same filters, for fixed lists (saved images, Style Match, similar, colour matches). */
export function matches(item, s) {
  return (s.cat === 'All' || item.category === s.cat)
    && (s.type === 'All images' || item.kind === KIND[s.type])
    && (s.mood === 'Any' || item.moods.includes(s.mood.toLowerCase()))
    && (s.format === 'Any' || item.orientation === s.format.toLowerCase());
}

/* ---------- pictures on canvas ---------- */

const loaded = new Map();
/** Loads an image for drawing on a canvas (CORS-clean, so the canvas can be exported). */
export function loadImage(url) {
  if (!loaded.has(url)) {
    const pic = new Image();
    pic.crossOrigin = 'anonymous';
    pic.src = url;
    loaded.set(url, pic.decode().then(() => pic).catch((e) => { loaded.delete(url); throw e; }));
  }
  return loaded.get(url);
}

/** Cover-fit `pic` into the box, cropping around the image's focal point. */
export function paintImage(ctx, item, pic, x, y, w, h) {
  const scale = Math.max(w / pic.naturalWidth, h / pic.naturalHeight);
  const cw = w / scale;
  const ch = h / scale;
  const [px, py] = focusOf(item).split(' ').map(parseFloat);
  ctx.drawImage(pic, (pic.naturalWidth - cw) * px / 100, (pic.naturalHeight - ch) * py / 100, cw, ch, x, y, w, h);
}

/** Canvas → JPEG object URL (the caller revokes it). */
export function canvasUrl(canvas, quality = 0.93) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(URL.createObjectURL(blob)) : reject(new Error('Export failed'))), 'image/jpeg', quality);
  });
}

export function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

/**
 * Colour histogram for search by colour: the picture drawn on white at 56x56, counted into
 * 6x6x6 RGB bins. The server keeps the same measure for every image (backend/app/colour.py),
 * so only these 216 numbers are sent, never the file.
 */
export function histogram(pic) {
  const c = document.createElement('canvas');
  c.width = 56;
  c.height = 56;
  const ctx = c.getContext('2d', { willReadFrequently: true });
  ctx.fillStyle = 'white';
  ctx.fillRect(0, 0, 56, 56);
  ctx.drawImage(pic, 0, 0, 56, 56);
  const px = ctx.getImageData(0, 0, 56, 56).data;
  const bins = new Array(216).fill(0);
  for (let i = 0; i < px.length; i += 4) {
    bins[Math.floor(px[i] * 6 / 256) * 36 + Math.floor(px[i + 1] * 6 / 256) * 6 + Math.floor(px[i + 2] * 6 / 256)]++;
  }
  return bins;
}

export const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
export function jumpTo(id) {
  document.getElementById(id)?.scrollIntoView({ block: 'start', behavior: reduceMotion() ? 'instant' : 'smooth' });
}

export const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
