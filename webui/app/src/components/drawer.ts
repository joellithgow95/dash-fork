import { css, html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";

import { icon } from "../icons.ts";
import { type PanelDefinition, panelDefinition, panelTitle } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base } from "../styles.ts";

@customElement("dash-drawer")
export class Drawer extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  private readonly kept = new Set<string>();

  private head(definition: PanelDefinition) {
    const title = panelTitle(definition, store);
    return html`<div class="head">
      <h2>${icon(definition.icon, 17)}<span class="name">${title}</span></h2>
      <button class="x" aria-label="Close ${definition.label}" title="Close (Esc)" @click=${() => store.closeTool()}>
        ${icon("close", 15)}
      </button>
    </div>`;
  }

  private keptPanels(active: string | null) {
    return [...this.kept].map((id) => {
      const definition = panelDefinition(id);
      return definition
        ? html`<div class="panel" ?hidden=${id !== active}>${definition.render()}</div>`
        : nothing;
    });
  }

  render() {
    const active = store.tools.active;
    const current = active ? panelDefinition(active) : undefined;
    if (current?.keepAlive) this.kept.add(current.id);
    if (!current) return html`${this.keptPanels(null)}`;
    return html`
      ${this.head(current)} ${this.keptPanels(active)}
      ${current.keepAlive ? nothing : html`<div class="panel">${current.render()}</div>`}
    `;
  }

  static styles = [
    base,
    css`
      :host {
        display: flex;
        flex-direction: column;
        min-height: 0;
        height: 100%;
        background: var(--color-bg);
        padding-top: var(--safe-top);
      }
      .head {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 12px 10px 10px 16px;
        border-bottom: 1px solid var(--color-line);
      }
      h2 {
        flex: 1;
        min-width: 0;
        margin: 0;
        display: flex;
        align-items: center;
        gap: 8px;
        font-size: 15px;
        font-weight: 600;
      }
      .name {
        min-width: 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .x {
        flex: none;
        width: 32px;
        height: 32px;
        display: grid;
        place-items: center;
        border: 0;
        border-radius: 9px;
        background: none;
        color: var(--color-text-muted);
      }
      .x:hover {
        background: var(--color-surface);
        color: var(--color-text);
      }
      .panel {
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
        overflow-y: auto;
        scrollbar-width: thin;
      }
      .panel[hidden] {
        display: none;
      }
      .panel > * {
        flex: 1 1 0;
        min-height: 0;
      }
    `,
  ];
}
