import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { minutes } from "../format.ts";
import { isBuiltIn, sourceRef } from "../source-ref.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, detail, page } from "../styles.ts";
import type { DataSource } from "../types.ts";
import { BUILT_IN_BADGE, BUILT_IN_NOTE, EVERY, labelOf } from "./sources.ts";

@customElement("dash-source-detail")
export class SourceDetail extends LitElement {
  @state() private error = "";
  @state() private removing = false;
  private shown = "";

  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.sources.load();
  }

  protected willUpdate(): void {
    if (store.itemId === this.shown) return;
    this.shown = store.itemId;
    this.removing = false;
  }

  private async change(source: DataSource, body: Partial<DataSource>): Promise<void> {
    if (source.id === null) return;
    try {
      await api(`/api/sources/${source.id}`, { method: "PATCH", body });
      await store.sources.load();
    } catch (error) {
      this.error = describe(error);
    }
  }

  private async confirmRemove(source: DataSource): Promise<void> {
    if (source.id === null) return;
    if (!this.removing) {
      this.removing = true;
      return;
    }
    this.removing = false;
    try {
      await api(`/api/sources/${source.id}`, { method: "DELETE" });
      await store.sources.load();
      store.go("sources");
    } catch (error) {
      this.error = describe(error);
    }
  }

  private schedule(source: DataSource, every: number) {
    const options = EVERY.includes(every) ? EVERY : [...EVERY, every];
    return html`<select
      aria-label="How often to check"
      @change=${(event: Event) =>
        this.change(source, { every_minutes: Number((event.target as HTMLSelectElement).value) })}
    >
      ${options.map(
        (n) => html`<option value=${n} ?selected=${n === every}>every ${minutes(n)}</option>`,
      )}
    </select>`;
  }

  private builtIn(source: DataSource) {
    return html`
      <p class="full"><a href=${source.target} target="_blank" rel="noopener noreferrer">${source.target}</a></p>
      <p><span class="pill">${BUILT_IN_BADGE}</span></p>
      <dl class="facts">
        <dt>Kind</dt>
        <dd>${labelOf(source.kind)}</dd>
        <dt>Status</dt>
        <dd>Checked on every scrape run</dd>
        <dt>Last item</dt>
        <dd>${source.checked_at ? source.checked_at.slice(0, 16).replace("T", " ") : "no items yet"}</dd>
      </dl>
      <p class="lead">${BUILT_IN_NOTE}</p>
    `;
  }

  private body(source: DataSource) {
    if (isBuiltIn(source)) return this.builtIn(source);
    return html`
      <p class="full"><a href=${source.target} target="_blank" rel="noopener noreferrer">${source.target}</a></p>
      <dl class="facts">
        <dt>Kind</dt>
        <dd>${labelOf(source.kind)}</dd>
        <dt>Status</dt>
        <dd>${source.enabled ? "Checking on schedule" : "Paused"}</dd>
        <dt>Schedule</dt>
        <dd>${source.every_minutes === null ? "every run" : this.schedule(source, source.every_minutes)}</dd>
        <dt>Last check</dt>
        <dd>${source.checked_at ? source.checked_at.slice(0, 16).replace("T", " ") : "not checked yet"}</dd>
      </dl>
      <div class="actions">
        <button class="btn" @click=${() => this.change(source, { enabled: !source.enabled })}>
          ${source.enabled ? "Pause" : "Resume"}
        </button>
        <button class="btn danger" @click=${() => this.confirmRemove(source)}>
          ${this.removing ? "Remove?" : "Remove"}
        </button>
      </div>
    `;
  }

  render() {
    const source = store.sources.items.find((item) => sourceRef(item) === store.itemId);
    return html`
      <button class="btn ghost back" @click=${() => store.go("sources")}>All sources</button>
      <h1>Source</h1>
      ${source
        ? this.body(source)
        : store.sources.loaded
          ? html`<p class="lead">There is no source ${store.itemId}. It may have been removed.</p>`
          : nothing}
      ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
    `;
  }

  static styles = [
    base,
    controls,
    page,
    detail,
    css`
      a {
        color: var(--color-text);
        text-decoration-color: var(--color-line);
      }
      select {
        height: 36px;
        border: 0;
        border-radius: 8px;
        background: var(--color-surface);
        padding: 0 8px;
      }
    `,
  ];
}
