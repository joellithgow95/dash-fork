import { type SVGTemplateResult, svg } from "lit";

const PATHS = {
  plus: svg`<path d="M12 5v14M5 12h14"/>`,
  menu: svg`<path d="M4 7h16M4 12h16M4 17h16"/>`,
  send: svg`<path d="M12 19V6M6.5 11.5L12 6l5.5 5.5"/>`,
  close: svg`<path d="M6 6l12 12M18 6L6 18"/>`,
  deck: svg`<rect x="5" y="9.5" width="14" height="10" rx="2.5"/><path d="M7.5 6.5h9M10 3.5h4"/>`,
  chat: svg`<path d="M5 6.5A2.5 2.5 0 0 1 7.5 4h9A2.5 2.5 0 0 1 19 6.5v6a2.5 2.5 0 0 1-2.5 2.5H11l-4 3.5V15h-.5A2.5 2.5 0 0 1 4 12.5z"/>`,
  terminal: svg`<path d="M5 6.5l5 5.5-5 5.5M12 18h7"/>`,
  mail: svg`<rect x="4" y="6" width="16" height="12" rx="2.5"/><path d="M5 8l7 5 7-5"/>`,
  check: svg`<path d="M5 12.5l4.5 4.5L19 7.5"/>`,
  pulse: svg`<path d="M3 12h4l2.5-6 4 12 2.5-6H21"/>`,
  brain: svg`<path d="M9 5a3 3 0 0 0-3 3 3 3 0 0 0-2 2.8A3 3 0 0 0 6 14a3 3 0 0 0 3 4 3 3 0 0 0 3-2V7a2 2 0 0 0-3-2zM15 5a3 3 0 0 1 3 3 3 3 0 0 1 2 2.8A3 3 0 0 1 18 14a3 3 0 0 1-3 4 3 3 0 0 1-3-2"/>`,
  apps: svg`<rect x="4" y="4" width="7" height="7" rx="2"/><rect x="13" y="4" width="7" height="7" rx="2"/><rect x="4" y="13" width="7" height="7" rx="2"/><path d="M16.5 13v7M13 16.5h7"/>`,
  feed: svg`<path d="M5 5a14 14 0 0 1 14 14M5 11a8 8 0 0 1 8 8"/><circle cx="6" cy="18" r="1.2"/>`,
  shield: svg`<path d="M12 3.5l7 2.5v5.5c0 4.2-2.8 7.5-7 9-4.2-1.5-7-4.8-7-9V6z"/><path d="M9 12l2.2 2.2L15.5 10"/>`,
  book: svg`<path d="M5 5.5A1.5 1.5 0 0 1 6.5 4H19v13H6.5A1.5 1.5 0 0 0 5 18.5zM5 18.5A1.5 1.5 0 0 0 6.5 20H19v-3M9 8h6M9 11h4"/>`,
  folder: svg`<path d="M4 7.5A2.5 2.5 0 0 1 6.5 5H10l2 2.5h5.5A2.5 2.5 0 0 1 20 10v7a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 17z"/>`,
  chevron: svg`<path d="M6 9.5l6 6 6-6"/>`,
  more: svg`<circle cx="6" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="18" cy="12" r="1.3"/>`,
  trash: svg`<path d="M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12"/>`,
  clock: svg`<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>`,
  stop: svg`<rect x="7" y="7" width="10" height="10" rx="2"/>`,
  panel: svg`<rect x="4" y="5" width="16" height="14" rx="2.5"/><path d="M9.5 5v14"/>`,
  list: svg`<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="5" cy="6" r="1"/><circle cx="5" cy="12" r="1"/><circle cx="5" cy="18" r="1"/>`,
  refresh: svg`<path d="M19 11.5A7 7 0 0 0 6.5 7.5L5 9M5 4.5V9h4.5M5 12.5A7 7 0 0 0 17.5 16.5L19 15M19 19.5V15h-4.5"/>`,
  fish: svg`<path d="M20 12c-2.5-4.5-7.5-6-11-4l-4-2.5.8 6.5-.8 6.5 4-2.5c3.5 2 8.5.5 11-4z"/><path d="M15 9.5v2"/>`,
  doc: svg`<path d="M7 3.5h7l4.5 4.5V19a1.5 1.5 0 0 1-1.5 1.5H7A1.5 1.5 0 0 1 5.5 19V5A1.5 1.5 0 0 1 7 3.5z"/><path d="M14 3.5V8h4.5M9 12h6M9 15.5h4"/>`,
  copy: svg`<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4.5A1.5 1.5 0 0 1 3 13.5v-9A1.5 1.5 0 0 1 4.5 3h9A1.5 1.5 0 0 1 15 4.5V5"/>`,
  download: svg`<path d="M12 4v11M7.5 11.5L12 16l4.5-4.5M5 19.5h14"/>`,
  expand: svg`<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>`,
  shrink: svg`<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>`,
  external: svg`<path d="M14 4.5h5.5V10M19.5 4.5L11 13M16.5 13v5a1.5 1.5 0 0 1-1.5 1.5H6A1.5 1.5 0 0 1 4.5 18V9A1.5 1.5 0 0 1 6 7.5h5"/>`,
} satisfies Record<string, SVGTemplateResult>;

export type IconName = keyof typeof PATHS;

export function icon(name: IconName, size = 18): SVGTemplateResult {
  return svg`<svg width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PATHS[name]}</svg>`;
}
