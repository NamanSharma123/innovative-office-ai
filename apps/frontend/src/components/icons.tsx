/** Original 24px line icons drawn for this product; inline so nothing is fetched. */

const PATHS = {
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

export function BrandMark() {
  return (
    <svg className="size-8 shrink-0" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <path d="M6 3h14l7 7v19H6z" fill="#fff" />
      <path d="M20 3v7h7z" fill="#a9b0ff" />
      <path d="M6 3h5v26H6z" fill="#7a82e8" />
      <circle cx="19" cy="20" r="4" fill="#232850" />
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
