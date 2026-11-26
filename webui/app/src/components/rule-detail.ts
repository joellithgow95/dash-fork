import { html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, detail, page } from "../styles.ts";
import { covers, WIDE } from "./rules.ts";

@customElement("dash-rule-detail")
export class RuleDetail extends LitElement {
  @state() private error = "";

  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.rules.load();
  }

  private async revoke(id: number): Promise<void> {
    try {
      await api(`/api/inbox/rules/${id}`, { method: "DELETE" });
      await store.rules.load();
      store.go("rules");
    } catch (error) {
      this.error = describe(error);
    }
  }

  render() {
    const rule = store.rules.items.find((item) => String(item.id) === store.itemId);
    const command = rule ? covers(rule) : "";
    return html`
      <button class="btn ghost back" @click=${() => store.go("rules")}>All approval rules</button>
      <h1 class="mono">${rule?.tool ?? "Approval rule"}</h1>
      ${rule
        ? html`
            <p class="lead">
              ${command ? "Runs only this exact call without asking." : (WIDE[rule.tool] ?? "Runs without asking.")}
            </p>
            ${command ? html`<pre class="full">${command}</pre>` : nothing}
            <dl class="facts">
              <dt>Allowed</dt>
              <dd>${rule.created_at ? rule.created_at.slice(0, 16).replace("T", " ") : "unknown"}</dd>
            </dl>
            <div class="actions">
              <button class="btn danger" @click=${() => this.revoke(rule.id)}>Revoke</button>
            </div>
          `
        : store.rules.loaded
          ? html`<p class="lead">There is no rule ${store.itemId}. It may have been revoked.</p>`
          : nothing}
      ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
    `;
  }

  static styles = [base, controls, page, detail];
}
