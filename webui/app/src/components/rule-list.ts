import { html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";

import { registerPanel, RULES_PANEL } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, picker } from "../styles.ts";
import { covers, WIDE } from "./rules.ts";

@customElement("dash-rule-list")
export class RuleList extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.rules.load();
  }

  render() {
    const current = store.view === "rules" ? store.itemId : "";
    const { error, items, loaded } = store.rules;
    return html`
      <div class="head"><h1>Approval rules</h1></div>
      ${error ? html`<p class="error">${error}</p>` : nothing}
      <div class="list">
        ${loaded && !items.length
          ? html`<div class="empty">No rules. Every tool call asks first.</div>`
          : nothing}
        ${items.map(
          (rule) => html`<button
            class="item ${String(rule.id) === current ? "on" : ""}"
            aria-current=${String(rule.id) === current ? "page" : "false"}
            @click=${() => store.openItem("rules", String(rule.id))}
          >
            <div class="mono">${rule.tool}</div>
            <div class="sub clip">${covers(rule) || (WIDE[rule.tool] ?? "Runs without asking.")}</div>
          </button>`,
        )}
      </div>
    `;
  }

  static styles = [base, controls, picker];
}

registerPanel({
  defaultVisible: true,
  icon: "shield",
  id: RULES_PANEL,
  label: "Approval rules",
  render: () => html`<dash-rule-list></dash-rule-list>`,
});
