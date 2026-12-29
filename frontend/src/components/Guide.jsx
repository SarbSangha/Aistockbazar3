import { useEffect, useRef } from 'react';

// The design's usage guide, with the licence answer updated: this site sells licences through plans.
const ANSWERS = [
  ['Can I use the images in an ad?',
    'Previews are watermarked and meant for testing layouts and sharing concepts internally. For a campaign, sign in and license the image: a plan or image pack gives you download credits, and each credit unlocks the full-resolution original without a watermark.'],
  ['How can I share my shortlist?',
    'Select the heart on each image, then open Saved. Choose Export moodboard for one labelled JPEG, or Share for a link that opens the same shortlist. Your favourites stay in this browser.'],
  ['How do I find images that match my brand?',
    'Use the camera icon in search to match the colours of a reference image. The file stays on your device: only a summary of its colours is compared. Or try Style Match and pick three images to get a personalised selection.'],
  ['Are these all camera photographs?',
    'The catalogue includes AI-generated scenes and illustrations. The Photos filter describes the visual style. These images should not be used as documentary evidence.'],
];

export default function Guide() {
  const ref = useRef(null);
  // Printing opens every answer, then restores them (as the design's single-file version does).
  useEffect(() => {
    let opened = [];
    const before = () => { opened = [...ref.current.querySelectorAll('details:not([open])')]; opened.forEach((d) => { d.open = true; }); };
    const after = () => opened.forEach((d) => { d.open = false; });
    window.addEventListener('beforeprint', before);
    window.addEventListener('afterprint', after);
    return () => { window.removeEventListener('beforeprint', before); window.removeEventListener('afterprint', after); };
  }, []);
  return (
    <section id="guide" className="container questions" aria-labelledby="usageTitle" ref={ref}>
      <div>
        <h2 id="usageTitle">Using AIStockBazar</h2>
        <p className="desc">A quick guide to saving, sharing and licensing images.</p>
      </div>
      <div className="answers">
        {ANSWERS.map(([q, a]) => <details key={q}><summary>{q}</summary><p>{a}</p></details>)}
      </div>
    </section>
  );
}
