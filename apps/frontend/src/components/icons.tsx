/** Original 24px line icons drawn for this product; inline so nothing is fetched. */

const PATHS = {
  formula: 'M3 19c5 3 5-3 6-8l1-5q1-5 6-2M5 9h9m0 3 7 7m-7 0 7-7',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  close: 'M6 6l12 12M18 6 6 18',
  attach: 'M8 12.5l6-6a3 3 0 0 1 4.2 4.2l-7.4 7.4a5 5 0 0 1-7-7l7-7',
  stop: 'M7 7h10v10H7z',
  home: 'M4 11 12 4l8 7M6 10v10h12V10M10 20v-6h4v6',
  recent: 'M12 7v5l3 2M4 12a8 8 0 1 0 2.5-5.8M4 4v4h4',
  templates: 'M4 4h7v7H4zM13 4h7v4h-7zM13 11h7v9h-7zM4 14h7v6H4z',
  tools: 'M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4',
  ai: 'M12 4l1.8 5.2L19 11l-5.2 1.8L12 18l-1.8-5.2L5 11l5.2-1.8zM18 17v4M16 19h4',
  jobs: 'M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1',
  settings: 'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1',
  file: 'M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6',
  scan: 'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 9h8M8 12h8M8 15h5',
  image: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h1',
  draw: 'M4 20l4-1L19 8l-3-3L5 16zM14 7l3 3',
  lock: 'M6 11h12v9H6zM9 11V8a3 3 0 0 1 6 0v3M12 15v2',
  stack: 'M12 4l8 4-8 4-8-4zM4 12l8 4 8-4M4 16l8 4 8-4',
  translate: 'M4 6h9M8.5 4v2M11 6c-1 4-4 7-7 8M6 9c1 2 3 4 5 5M13 20l3.5-9 3.5 9M14.5 17h4',
  voice: 'M12 4a3 3 0 0 0-3 3v4a3 3 0 0 0 6 0V7a3 3 0 0 0-3-3M6 11a6 6 0 0 0 12 0M12 17v3M9 20h6',
  spark: 'M5 19 15 9M14 4v3M12.5 5.5h3M19 10v4M17 12h4M13 11l2-2',
  chat: 'M4 5h16v11H10l-4 4v-4H4zM8 9h8M8 12h5',
  writer: 'M6 3h8l4 4v14H6zM14 3v4h4M9 11h6M9 14h6M9 17h4',
  sheets: 'M5 4h14v16H5zM5 9h14M5 14h14M11 9v11',
  slides: 'M3 5h18v11H3zM12 16v4M8 20h8M7 12l3-3 2 2 4-4',
  pdf: 'M6 3h8l4 4v14H6zM14 3v4h4M9 17v-6h2a1.8 1.8 0 0 1 0 3.600000H9',
  recovery: 'M12 4a8 8 0 1 0 8 8M12 4V1.5M12 4l3 2.5M12 8v4l3 2',
  macros: 'M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 5l-3 14',
  search: 'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13M15.5 15.5 20 20',
  plus: 'M12 5v14M5 12h14',
  shield: 'M12 3l7 3v5c0 4.500000-3 8-7 10-4-2-7-5.500000-7-10V6zM9 12l2 2 4-4',
  collapse: 'M14 7l-5 5 5 5M5 4v16',
  expand: 'M10 7l5 5-5 5M5 4v16',
  open: 'M3 7h6l2 2h10v10H3z',
  merge: 'M6 4v5l6 5v6M18 4v5l-6 5',
  split: 'M12 4v6l-6 5v5M12 10l6 5v5',
  rotate: 'M19 12a7 7 0 1 1-2.500000-5.400000M17 3v4h-4',
  pages: 'M8 3h11v14M5 7h11v14H5zM8 12h5M8 16h5',
  text: 'M5 6h14M12 6v14M8.500000 20h7',
  compress: 'M12 3v6M9 7l3 3 3-3M12 21v-6M9 17l3-3 3 3M5 12h14',
  warning: 'M12 4 2.500000 20h19zM12 10v4M12 17v.500000',
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, className = 'size-5' }: { name: IconName; className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={PATHS[name]} />
    </svg>
  );
}

/** The broken rings of the company logo: the one decorative element of the product. */
export function Orbit() {
  return (
    <svg className="orbit" viewBox="0 0 200 200" aria-hidden="true" focusable="false">
      <g className="turn">
        <circle cx="100" cy="100" r="96" strokeWidth="0.7" strokeDasharray="3 6" opacity="0.6" />
        <circle cx="100" cy="100" r="84" strokeWidth="2.5" strokeDasharray="130 60 40 300" opacity="0.85" />
        <circle cx="100" cy="100" r="72" strokeWidth="1.2" strokeDasharray="0.1 7" opacity="0.8" />
        <circle cx="100" cy="100" r="60" strokeWidth="5" strokeDasharray="96 80 60 141" />
        <circle cx="100" cy="100" r="46" strokeWidth="9" opacity="0.22" />
      </g>
    </svg>
  );
}

/** Static aurora-inspired curves for the Home banner: plain strokes, nothing animated, nothing rendered live. */
export function AuroraArcs() {
  return (
    <svg className="aurora-arcs" viewBox="0 0 420 160" preserveAspectRatio="xMaxYMid slice" aria-hidden="true" focusable="false">
      <path d="M-20 140 C 90 20, 210 20, 320 90 S 430 150, 470 60" strokeWidth="1.5" opacity="0.5" />
      <path d="M-20 160 C 110 50, 230 50, 340 115 S 440 160, 480 90" strokeWidth="1" opacity="0.35" />
      <path d="M40 160 C 140 70, 250 80, 350 40 S 430 30, 470 0" strokeWidth="2.5" opacity="0.28" />
      <path d="M120 160 C 200 100, 290 110, 380 70" strokeWidth="1" opacity="0.4" />
    </svg>
  );
}

/** A miniature page that shows the structure of each document type. */
export function PageArt({ type }: { type: 'writer' | 'sheets' | 'slides' }) {
  return (
    <svg className="page-art" viewBox="0 0 96 120" aria-hidden="true" focusable="false">
      <path className="page-sheet" d="M1 1h72l22 22v96H1z" />
      <path className="page-fold" d="M73 1v22h22z" />
      {type === 'writer' && (
        <>
          <path className="page-solid" d="M14 30h44v6H14z" />
          <path className="page-lines" d="M14 50h68M14 61h68M14 72h60M14 83h68M14 94h40" />
        </>
      )}
      {type === 'sheets' && (
        <>
          <path className="page-solid" d="M14 34h68v11H14z" />
          <path className="page-lines" d="M14 34h68v66H14zM14 56h68M14 67h68M14 78h68M14 89h68M37 45v55M60 45v55" />
        </>
      )}
      {type === 'slides' && (
        <>
          <path className="page-lines" d="M12 36h72v48H12zM22 96h52M22 105h36" />
          <path className="page-solid" d="M21 45h34v7H21zM21 66h9v10h-9zM35 60h9v16h-9zM49 56h9v20h-9z" />
        </>
      )}
    </svg>
  );
}
