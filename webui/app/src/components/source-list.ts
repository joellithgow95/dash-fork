import { css, html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";

import { registerPanel, SOURCES_PANEL } from "../panels.ts";
import { isBuiltIn, sourceRef } from "../source-ref.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, picker } from "../styles.ts";
import { BUILT_IN_BADGE, sourceMeta } from "./sources.ts";

@customElement("dash-source-list")
export class SourceList extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.sources.load();
  }

  render() {
    const current = store.view === "sources" ? store.itemId : "";
    const { error, items, loaded } = store.sources;
    return html`
      <div class="head"><h1>Sources</h1></div>
      ${error ? html`<p class="error">${error}</p>` : nothing}
      <div class="list">
        ${loaded && !items.length ? html`<div class="empty">No pages yet.</div>` : nothing}
        ${items.map(
          (source) => html`<button
            class="item ${sourceRef(source) === current ? "on" : ""}"
            aria-current=${sourceRef(source) === current ? "page" : "false"}
            @click=${() => store.openItem("sources", sourceRef(source))}
          >
            <div class="clip">${source.target}</div>
            <div class="sub">${sourceMeta(source)}</div>
            ${isBuiltIn(source) ? html`<span class="pill">${BUILT_IN_BADGE}</span>` : nothing}
          </button>`,
        )}
      </div>
    `;
  }

  static styles = [
    base,
    controls,
    picker,
    css`
      .pill {
        margin-top: 6px;
      }
    `,
  ];
}

registerPanel({
  defaultVisible: true,
  icon: "feed",
  id: SOURCES_PANEL,
  label: "Sources",
  render: () => html`<dash-source-list></dash-source-list>`,
});
