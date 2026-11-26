import { css, html, LitElement, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";

import { filterThreads, isCapped, THREAD_FILTERS, type ThreadFilter } from "../origins.ts";
import { registerPanel, THREADS_PANEL } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, page } from "../styles.ts";
import "./thread-list.ts";

@customElement("dash-threads")
export class Threads extends LitElement {
  @property({ type: Boolean, reflect: true }) compact = false;
  @state() private filter: ThreadFilter = "all";
  @state() private query = "";

  constructor() {
    super();
    new StoreController(this);
  }

  private empty(): string {
    if (!store.conversations.length) return "No threads yet.";
    return "No threads match.";
  }

  private capNote(): string {
    const loaded = store.conversations.length;
    return isCapped(store.conversations)
      ? `Showing the ${loaded} most recent threads. Older ones are not loaded.`
      : "";
  }

  render() {
    const shown = filterThreads(store.conversations, this.filter, this.query);
    const note = this.capNote();
    return html`
      ${this.compact
        ? nothing
        : html`<h1>Threads</h1>
            <p class="lead">Every conversation, newest first. Workflow runs, dreams and reviews are made by dash.</p>`}
      <input
        class="search"
        type="search"
        placeholder="Search titles"
        aria-label="Search threads"
        .value=${this.query}
        @input=${(event: Event) => (this.query = (event.target as HTMLInputElement).value)}
      />
      <div class="chips" role="group" aria-label="Filter threads">
        ${THREAD_FILTERS.map(
          (option) => html`<button
            class="chip"
            aria-pressed=${this.filter === option.id}
            @click=${() => (this.filter = option.id)}
          >
            ${option.label}
          </button>`,
        )}
      </div>
      <dash-thread-list .items=${shown} .empty=${this.empty()}></dash-thread-list>
      ${note ? html`<p class="cap">${note}</p>` : nothing}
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
      .search {
        width: 100%;
        height: 40px;
        padding: 0 12px;
        border: 0;
        border-radius: 10px;
        background: var(--color-surface);
        color: var(--color-text);
        font: inherit;
        font-size: 16px;
      }
      .chips {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin: var(--space-3) 0 var(--space-4);
      }
      .chip {
        height: 30px;
        padding: 0 12px;
        border: 0;
        border-radius: var(--radius-pill);
        background: var(--color-surface);
        color: var(--color-text-muted);
        font-size: 13px;
        font-weight: 550;
      }
      .chip[aria-pressed="true"] {
        background: var(--color-text);
        color: var(--color-bg);
      }
      .cap {
        margin: var(--space-3) 10px 0;
        font-size: 13px;
        color: var(--color-text-muted);
      }
    `,
  ];
}

registerPanel({
  defaultVisible: true,
  icon: "list",
  id: THREADS_PANEL,
  label: "Threads",
  render: () => html`<dash-threads compact></dash-threads>`,
});
