import { css } from "lit";

export const base = css`
  :host {
    color: var(--color-text);
    font-family: var(--font-sans);
    font-size: var(--text-md);
  }
  * {
    box-sizing: border-box;
  }
  button {
    font: inherit;
    color: inherit;
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }
  button:focus-visible,
  input:focus-visible,
  select:focus-visible,
  textarea:focus-visible,
  a:focus-visible {
    outline: 2px solid var(--color-accent);
    outline-offset: 2px;
  }
  svg {
    display: block;
    flex: none;
  }
  .mono {
    font-family: var(--font-mono);
  }
  .fine {
    font-size: var(--text-sm);
    color: var(--color-text-muted);
    overflow-wrap: anywhere;
  }
  .spin {
    display: inline-block;
    width: 12px;
    height: 12px;
    flex: none;
    border-radius: 50%;
    border: 1.6px solid var(--color-surface-strong);
    border-top-color: var(--color-text);
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .sdot {
    display: inline-block;
    width: 8px;
    height: 8px;
    flex: none;
    border-radius: 50%;
    background: var(--dash-skin, var(--color-accent));
  }
  .sdot.running {
    animation: sdot-pulse 1.5s ease-out infinite;
  }
  .sdot.waiting {
    background: transparent;
    box-shadow: inset 0 0 0 2px var(--dash-skin, var(--color-accent));
    animation: sdot-ring 1.5s ease-in-out infinite;
  }
  .sdot.done {
    background: color-mix(in srgb, var(--dash-skin, var(--color-accent)) 45%, var(--color-bg));
  }
  .sdot.idle {
    width: 6px;
    height: 6px;
    background: var(--color-surface-strong);
  }
  @keyframes sdot-pulse {
    0% {
      box-shadow: 0 0 0 0 color-mix(in srgb, var(--dash-skin, var(--color-accent)) 55%, transparent);
    }
    100% {
      box-shadow: 0 0 0 7px transparent;
    }
  }
  @keyframes sdot-ring {
    50% {
      transform: scale(1.25);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .spin {
      animation-duration: 2.4s;
    }
    .sdot {
      animation: none;
    }
  }
`;

export const controls = css`
  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    min-height: 36px;
    padding: 0 14px;
    border: 0;
    border-radius: 9px;
    background: var(--color-surface);
    font-weight: 600;
    font-size: 14px;
    white-space: nowrap;
  }
  .btn:hover {
    background: var(--color-surface-strong);
  }
  .btn[disabled] {
    opacity: 0.5;
    cursor: default;
  }
  .btn.primary {
    background: var(--color-accent);
    color: var(--color-accent-text);
  }
  .btn.danger {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }
  .btn.ghost {
    background: none;
    color: var(--color-text-muted);
  }
  .btn.ghost:hover {
    background: var(--color-surface);
    color: var(--color-text);
  }
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 22px;
    padding: 0 9px;
    border-radius: var(--radius-pill);
    font-size: 12px;
    background: var(--color-surface);
    color: var(--color-text-muted);
    white-space: nowrap;
    flex: none;
  }
  .pill.need {
    background: var(--color-accent-soft);
    color: var(--color-accent);
  }
  input[type="text"],
  input[type="url"],
  input[type="search"],
  select,
  textarea {
    font: inherit;
    font-size: 16px;
    color: inherit;
  }
`;

export const page = css`
  :host {
    display: block;
    max-width: 760px;
    margin: 0 auto;
    padding: 0 var(--space-5) var(--space-5);
  }
  h1 {
    margin: var(--space-5) 0 var(--space-2);
    font-size: var(--text-xl);
    line-height: 1.15;
    font-weight: 600;
    letter-spacing: -0.025em;
    text-wrap: balance;
  }
  h2 {
    margin: 28px 0 8px;
    font-size: 13px;
    font-weight: 600;
    color: var(--color-text-muted);
  }
  .lead {
    margin: 0 0 var(--space-4);
    color: var(--color-text-muted);
  }
  .list {
    border-top: 1px solid var(--color-line);
  }
  .row {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    padding: 12px 0;
    border-bottom: 1px solid var(--color-line);
  }
  .row .grow {
    flex: 1;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .sub {
    font-size: 13px;
    color: var(--color-text-muted);
    overflow-wrap: anywhere;
  }
  .empty {
    padding: 28px 0;
    color: var(--color-text-muted);
  }
  .error {
    margin: var(--space-3) 0;
    color: var(--color-danger);
    font-size: 13.5px;
    overflow-wrap: anywhere;
  }
  form.add {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    flex-wrap: wrap;
    margin-bottom: var(--space-4);
    padding: 6px 6px 6px 14px;
    border-radius: var(--radius-md);
    box-shadow: 0 0 0 1px var(--color-line);
  }
  form.add:focus-within {
    box-shadow: 0 0 0 1.5px var(--color-accent);
  }
  form.add input[type="text"],
  form.add input[type="url"],
  form.add input[type="search"] {
    flex: 1;
    min-width: 160px;
    height: 36px;
    border: 0;
    outline: none;
    background: transparent;
  }
  form.add select {
    height: 36px;
    border: 0;
    border-radius: 8px;
    background: var(--color-surface);
    padding: 0 8px;
  }
  @media (max-width: 799px) {
    :host {
      padding: 0 var(--space-4) var(--space-4);
    }
    h1 {
      font-size: 24px;
    }
    .row {
      flex-wrap: wrap;
    }
  }
`;

export const openRow = css`
  .open {
    padding: 0;
    border: 0;
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .open:hover {
    text-decoration: underline;
    text-decoration-color: var(--color-line);
  }
  .open .sub {
    text-decoration: none;
  }
`;

export const picker = css`
  :host {
    display: block;
    padding: 0 var(--space-4) var(--space-5);
    overflow-y: auto;
    height: 100%;
  }
  .head {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: var(--space-4) 0 var(--space-2);
  }
  .head {
    justify-content: flex-end;
  }
  .head:not(:has(button)) {
    display: none;
  }
  h1 {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }
  .lead,
  .sub {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }
  .find {
    display: flex;
    gap: var(--space-2);
    margin-bottom: var(--space-3);
  }
  .find input {
    flex: 1;
    min-width: 0;
    height: 36px;
    padding: 0 10px;
    border: 0;
    border-radius: 9px;
    background: var(--color-surface);
  }
  .list {
    display: grid;
    gap: 2px;
  }
  .item {
    width: 100%;
    border: 0;
    text-align: left;
    background: none;
    color: inherit;
    font: inherit;
    border-radius: 10px;
    padding: 10px 8px;
    cursor: pointer;
  }
  .item:hover,
  .item.on {
    background: var(--color-surface);
  }
  .item.on {
    box-shadow: inset 2px 0 0 var(--color-accent);
  }
  .clip {
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    overflow-wrap: anywhere;
  }
  .empty {
    padding: var(--space-4) 8px;
    color: var(--color-text-muted);
  }
  .error {
    margin: var(--space-3) 0;
    color: var(--color-danger);
    font-size: 13.5px;
    overflow-wrap: anywhere;
  }
`;

export const detail = css`
  .back {
    margin: var(--space-4) 0 0 -14px;
  }
  .facts {
    display: grid;
    grid-template-columns: max-content minmax(0, 1fr);
    gap: 6px var(--space-4);
    margin: var(--space-4) 0;
    font-size: 14px;
  }
  .facts dt {
    color: var(--color-text-muted);
  }
  .facts dd {
    margin: 0;
    overflow-wrap: anywhere;
  }
  .full {
    margin: var(--space-4) 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    line-height: 1.55;
  }
  pre.full {
    padding: 12px 14px;
    border-radius: 10px;
    background: var(--color-surface);
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 13px;
    line-height: 1.5;
    overflow: auto;
  }
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-top: var(--space-4);
  }
`;

export const markdown = css`
  .md h1,
  .md h2,
  .md h3,
  .md h4,
  .md h5,
  .md h6 {
    margin: 1.1em 0 0.4em;
    line-height: 1.3;
    font-weight: 620;
    letter-spacing: -0.01em;
  }
  .md h1 {
    font-size: 1.3em;
  }
  .md h2 {
    font-size: 1.18em;
  }
  .md h3 {
    font-size: 1.07em;
  }
  .md h4,
  .md h5,
  .md h6 {
    font-size: 1em;
  }
  .md hr {
    margin: 1em 0;
    border: 0;
    border-top: 1px solid var(--color-line);
  }
  .md img {
    max-width: 100%;
  }
  .md li {
    margin: 0.2em 0;
  }
  .md li > ul,
  .md li > ol {
    margin: 0.2em 0;
  }
  .md > :first-child {
    margin-top: 0;
  }
  .md > :last-child {
    margin-bottom: 0;
  }
  .md p,
  .md ul,
  .md ol,
  .md pre,
  .md blockquote,
  .md table {
    margin: 0 0 0.7em;
  }
  .md ul,
  .md ol {
    padding-left: 1.3em;
  }
  .md code {
    font-family: var(--font-mono);
    font-size: 0.9em;
    padding: 1px 5px;
    border-radius: 5px;
    background: var(--color-surface);
  }
  .md pre {
    padding: 10px 12px;
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    overflow-x: auto;
  }
  .md pre code {
    padding: 0;
    background: none;
  }
  .md a {
    color: var(--color-accent);
  }
  .md blockquote {
    padding-left: 12px;
    border-left: 3px solid var(--color-line);
    color: var(--color-text-muted);
  }
  .md table {
    border-collapse: collapse;
    display: block;
    overflow-x: auto;
  }
  .md th,
  .md td {
    padding: 4px 8px;
    border: 1px solid var(--color-line);
  }
`;
