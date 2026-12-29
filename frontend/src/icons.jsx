// Line icons from the design (24 px grid, 1.8 stroke), plus a few for accounts.
const PATHS = {
  camera: 'M4 7h3l2-3h6l2 3h3q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V9q0-2 2-2ZM16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0Z',
  layout: 'M3 4h18v16H3zM3 10h18M10 10v10',
  align: 'M4 5h16M4 10h10M4 15h16M4 20h8',
  heart: 'M20.6 5.7A5.3 5.3 0 0 0 12 7a5.3 5.3 0 0 0-8.6-1.3C-.6 10.3 5.1 16.5 12 21c6.9-4.5 12.6-10.7 8.6-15.3Z',
  spark: 'M10 4q1.4 7.5 8.5 8.5Q11.4 14 10 21q-1.3-7-8.5-8.5Q8.6 11.5 10 4ZM18.5 2v6M15.5 5h6M20 16.5v4M18 18.5h4',
  left: 'm14.5 6-6 6 6 6',
  right: 'm9.5 6 6 6-6 6',
  down: 'm6 9 6 6 6-6',
  x: 'm6 6 12 12M6 18 18 6',
  picture: 'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 17l5-5 4 4 4-5 5 5M16 8a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0',
  search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Zm-2 5.2 5 5.3',
  pin: 'M20 10c0 5.4-8 12-8 12S4 15.4 4 10a8 8 0 1 1 16 0ZM15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
  All: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  People: 'M13 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM2 20v-1q0-5 7-5t7 5v1M16 4a4 4 0 0 1 0 8M18 15q4 .5 4 5',
  Travel: 'M3 9 21 2 14 21l-3-9zM11 12 21 2',
  Festivals: 'M3 21l4-13 9 9zM12 7l2-4m4 9 4-2M16 8q0-4 5-4M9 2v1M21 16l1 1M6 13l5 5',
  Business: 'M4 7h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V9q0-2 2-2Zm4 0V5q0-2 2-2h4q2 0 2 2v2M2 12q10 5 20 0M12 13v3',
  Food: 'M4 3v6q0 3 3 3t3-3V3M7 3v18M19 3q-5 2-5 10h5m0-10v18',
  Lifestyle: 'M2 11 12 3l10 8M5 9v12h14V9M10 21v-7h4v7',
  filter: 'M3 7h4m5 0h9M3 17h10m5 0h3M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Zm6 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z',
  download: 'M12 3v12m-5-5 5 5 5-5M3 16v3q0 2 2 2h14q2 0 2-2v-3',
  zoom: 'M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5',
  // Design v3.2: header, quick actions and search suggestions
  cart: 'M2 3h3l3 13h11l3-10H6M11 20a1 1 0 1 1-2 0 1 1 0 1 1 2 0M20 20a1 1 0 1 1-2 0 1 1 0 1 1 2 0',
  user: 'M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0M4 21v-2c0-7 16-7 16 0v2Z',
  share: 'M7 11l10-6M7 13l10 6M8 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0M22 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0M22 19a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  compare: 'M2 4h8v16H2zM14 4h8v16h-8z',
  // Accounts and licences
  lock: 'M6 10h12q2 0 2 2v7q0 2-2 2H6q-2 0-2-2v-7q0-2 2-2Zm2 0V7a4 4 0 0 1 8 0v3',
  check: 'm5 12.5 4.5 4.5L19 7.5',
  arrow: 'M5 12h14m-5-5 5 5-5 5',
};
const ALIAS = { close: 'x' };

/** The design's inline icon. Unknown names (new categories) fall back to the grid icon. */
export default function Icon({ name, className }) {
  const d = PATHS[ALIAS[name] || name] || PATHS.All;
  return (
    <svg className={className} viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor"
      strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8">
      <path d={d} />
    </svg>
  );
}
