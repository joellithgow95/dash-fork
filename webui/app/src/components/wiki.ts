import { html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { icon } from "../icons.ts";
import { registerPanel, WIKI_PANEL } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, picker } from "../styles.ts";
import type { WikiSummary } from "../types.ts";

@customElement("dash-wiki")
export class Wiki extends LitElement {
  @state() private pages: WikiSummary[] = [];
  @state() private error = "";
  @state() private loaded = false;

  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void this.load();
  }

  private async load(): Promise<void> {
    try {
      this.pages = await api<WikiSummary[]>("/api/wiki");
      this.error = "";
    } catch (error) {
      this.error = describe(error);
    }
    this.loaded = true;
  }

  render() {
    const current = store.view === "wiki" ? store.itemId : "";
    return html`
      <div class="head">
        <h1>Wiki</h1>
        <button class="btn ghost" aria-label="Refresh" @click=${() => this.load()}>
          ${icon("refresh", 15)}
        </button>
      </div>
      <p class="lead">What dash keeps from your conversations and sources. It updates when dash dreams.</p>
      ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
      <div class="list">
        ${this.loaded && !this.pages.length
          ? html`<div class="empty">Nothing here yet. The wiki fills in after the next dream.</div>`
          : nothing}
        ${this.pages.map(
          (page) => html`<button
            class="item ${page.name === current ? "on" : ""}"
            aria-current=${page.name === current ? "page" : "false"}
            @click=${() => store.openItem("wiki", page.name)}
          >
            <div class="grow">
              ${page.title}
              <div class="sub">${page.name}.md · ${page.updated_at.slice(0, 10)}</div>
            </div>
          </button>`,
        )}
      </div>
    `;
  }

  static styles = [base, controls, picker];
}

registerPanel({
  defaultVisible: true,
  icon: "book",
  id: WIKI_PANEL,
  label: "Wiki",
  render: () => html`<dash-wiki></dash-wiki>`,
});
