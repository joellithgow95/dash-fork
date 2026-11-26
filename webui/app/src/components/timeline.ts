import { css, html, LitElement, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { buddyLine } from "../buddy.ts";
import { clock, dayLabel } from "../format.ts";
import { registerPanel, TIMELINE_PANEL } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, page } from "../styles.ts";
import type { InboxItem, LiveEntry } from "../types.ts";
import "./buddy.ts";

const POLL_MS = 5000;

interface Row {
  at: string | null;
  text: string;
  sub: string;
  open: InboxItem | null;
  chat: string | null;
  href: string | null;
}

function entryRow(entry: LiveEntry): Row {
  const data = entry.data;
  const chat = data["conversation_id"] ?? null;
  if (entry.kind === "chat") {
    return { at: entry.created_at, text: `You sent a message in “${store.title(chat)}”`, sub: "", open: null, chat, href: null };
  }
  if (entry.kind === "resume") {
    return { at: entry.created_at, text: `Resumed “${store.title(chat)}” after an approval`, sub: "", open: null, chat, href: null };
  }
  if (entry.kind === "update") {
    return {
      at: entry.created_at,
      text: `Update: ${data["title"] || data["url"] || "a page changed"}`,
      sub: data["source"] ?? "",
      open: null,
      chat: null,
      href: data["url"] ?? null,
    };
  }
  return { at: entry.created_at, text: `${entry.kind}: ${JSON.stringify(entry.data)}`, sub: "", open: null, chat: null, href: null };
}

function itemRow(item: InboxItem): Row {
  return { at: item.created_at, text: item.title, sub: item.body, open: item, chat: item.conversation_id, href: null };
}

@customElement("dash-timeline")
export class Timeline extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  @property({ type: Boolean, reflect: true }) compact = false;
  @state() private entries: LiveEntry[] = [];
  @state() private error = "";
  @state() private loaded = false;
  private timer = 0;

  connectedCallback(): void {
    super.connectedCallback();
    void this.load();
    this.timer = window.setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback(): void {
    window.clearInterval(this.timer);
    super.disconnectedCallback();
  }

  private async load(): Promise<void> {
    try {
      this.entries = await api<LiveEntry[]>("/api/live");
      this.error = "";
    } catch (error) {
      this.error = describe(error);
    }
    this.loaded = true;
  }

  private rows(): Row[] {
    return [...this.entries.map(entryRow), ...store.inbox.map(itemRow)].sort(
      (a, b) => new Date(b.at ?? 0).getTime() - new Date(a.at ?? 0).getTime(),
    );
  }

  private row(row: Row, newest: boolean) {
    const open = row.open !== null;
    const mark = open ? "waiting" : newest ? "" : "done";
    return html`<li class=${open ? "open" : ""}>
      <span class="t">${clock(row.at)}</span><span class="rail"><i class="sdot ${mark}"></i></span>
      <div class="body">
        ${row.href
          ? html`<a href=${row.href} target="_blank" rel="noopener noreferrer">${row.text}</a>`
          : row.text}
        ${row.chat
          ? html`<button
              class="link"
              @click=${() => store.openChat(row.chat as string)}
            >
              ${open && row.open?.kind === "approval" ? "Answer" : "Open"}
            </button>`
          : nothing}
        ${row.sub ? html`<div class="sub">${row.sub}</div>` : nothing}
      </div>
    </li>`;
  }

  private dashNow() {
    const waiting = store.needCount;
    const running = store.running;
    const notes = [
      running ? `${running} ${running === 1 ? "job" : "jobs"} running` : "No jobs running",
      waiting ? `${waiting} waiting on you` : "nothing waiting on you",
    ];
    return html`<div class="now">
      <dash-buddy .state=${store.buddy} size=${this.compact ? 56 : 84}></dash-buddy>
      <div>
        <b>${buddyLine(store.buddy, "Dash")}</b>
        <span>${notes.join(" · ")}</span>
      </div>
    </div>`;
  }

  render() {
    const rows = this.rows();
    const days = [...new Set(rows.map((row) => dayLabel(row.at)))];
    return html`
      ${this.compact
        ? nothing
        : html`<h1>Timeline</h1>
            <p class="lead">Everything Dash received, with open questions still answerable in place.</p>`}
      ${this.dashNow()}
      ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
      ${this.loaded && !rows.length ? html`<div class="empty">Nothing yet.</div>` : nothing}
      ${days.map(
        (day) => html`<h2>${day}</h2>
          <ol>
            ${rows.filter((row) => dayLabel(row.at) === day).map((row) => this.row(row, row === rows[0]))}
          </ol>`,
      )}
    `;
  }

  static styles = [
    base,
    controls,
    page,
    css`
      :host([compact]) {
        max-width: none;
        margin: 0;
        padding: 12px 14px 20px;
        height: 100%;
        overflow-y: auto;
      }
      :host([compact]) h2:first-child {
        margin-top: 4px;
      }
      ol {
        list-style: none;
        margin: 0;
        padding: 0;
      }
      li {
        display: grid;
        grid-template-columns: 48px 18px minmax(0, 1fr);
        column-gap: 10px;
      }
      .t {
        padding-top: 1px;
        font-size: var(--text-sm);
        color: var(--color-text-muted);
        font-variant-numeric: tabular-nums;
      }
      .rail {
        display: flex;
        flex-direction: column;
        align-items: center;
      }
      .rail i {
        margin-top: 5px;
      }
      .rail::after {
        content: "";
        flex: 1;
        width: 2px;
        margin-top: 4px;
        border-radius: 2px;
        background: linear-gradient(
          color-mix(in srgb, var(--color-accent) 45%, transparent),
          var(--color-line)
        );
      }
      .now {
        display: flex;
        align-items: center;
        gap: var(--space-4);
        margin: var(--space-4) 0 var(--space-2);
        padding: var(--space-3) var(--space-4);
        border-radius: 18px;
        background: var(--color-surface);
      }
      .now div {
        display: flex;
        flex-direction: column;
        gap: 2px;
        min-width: 0;
      }
      .now b {
        font-weight: 650;
      }
      .now span {
        font-size: var(--text-sm);
        color: var(--color-text-muted);
      }
      li:last-child .rail::after {
        display: none;
      }
      .body {
        min-width: 0;
        padding-bottom: 18px;
        overflow-wrap: anywhere;
      }
      .open .t {
        color: var(--color-text);
        font-weight: 600;
      }
      .link {
        border: 0;
        background: none;
        padding: 6px 0 6px 8px;
        color: var(--color-accent);
        font-size: 13px;
        font-weight: 600;
      }
      a {
        color: inherit;
      }
    `,
  ];
}

registerPanel({
  defaultVisible: false,
  icon: "pulse",
  id: TIMELINE_PANEL,
  label: "Timeline",
  render: () => html`<dash-timeline compact></dash-timeline>`,
});
