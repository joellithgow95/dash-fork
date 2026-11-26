import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, openRow, page } from "../styles.ts";
import type { ToolRule } from "../types.ts";

const PREVIEW_CHARS = 120;

function long(command: string): boolean {
  return command.length > PREVIEW_CHARS || command.includes("\n");
}

function command(rule: ToolRule) {
  const text = covers(rule);
  if (!text) return nothing;
  if (!long(text)) return html`<div class="mono cmd">${text}</div>`;
  const first = text.split("\n", 1)[0] ?? "";
  return html`<details class="cmd">
    <summary class="mono">${first.slice(0, PREVIEW_CHARS)}</summary>
    <pre>${text}</pre>
  </details>`;
}

export function covers(rule: ToolRule): string {
  const command = typeof rule.args.command === "string" ? rule.args.command : "";
  if (command) return command;
  return Object.keys(rule.args).length ? JSON.stringify(rule.args) : "";
}

export const WIDE: Record<string, string> = {
  run_command: "Runs any shell command in the sandbox without asking.",
  publish_hub: "Publishes hub changes without asking.",
};

@customElement("dash-rules")
export class Rules extends LitElement {
  @state() private error = "";

  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.rules.load();
  }

  private async revoke(rule: ToolRule): Promise<void> {
    try {
      await api(`/api/inbox/rules/${rule.id}`, { method: "DELETE" });
      await store.rules.load();
    } catch (error) {
      this.error = describe(error);
    }
  }

  render() {
    return html`
      <h1>Approval rules</h1>
      <p class="lead">
        Tools you chose to always allow, from "Always allow this" on an approval. A rule with a command
        covers only that call; one without covers every use of the tool. Everything else asks first.
      </p>
      ${this.error || store.rules.error
        ? html`<p class="error">${this.error || store.rules.error}</p>`
        : nothing}
      <div class="list">
        ${store.rules.loaded && !store.rules.items.length
          ? html`<div class="empty">No rules. Every tool call asks first.</div>`
          : nothing}
        ${store.rules.items.map(
          (rule) => html`<div class="row">
            <div class="grow">
              <button class="open mono" @click=${() => store.openItem("rules", String(rule.id))}>
                ${rule.tool}
              </button>
              ${command(rule)}
              <div class="sub">
                ${covers(rule) ? "Runs only this exact call." : (WIDE[rule.tool] ?? "Runs without asking.")}
                ${rule.created_at ? html` · allowed ${rule.created_at.slice(0, 10)}` : nothing}
              </div>
            </div>
            <button class="btn ghost" @click=${() => this.revoke(rule)}>Revoke</button>
          </div>`,
        )}
      </div>
    `;
  }

  static styles = [
    base,
    controls,
    page,
    openRow,
    css`
      .cmd {
        font-size: 13px;
        color: var(--color-text-muted);
        overflow-wrap: anywhere;
      }
      details.cmd summary {
        cursor: pointer;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
      }
      details.cmd[open] summary {
        white-space: normal;
      }
      details.cmd pre {
        margin: 6px 0 0;
        padding: 10px 12px;
        max-height: 240px;
        overflow: auto;
        border-radius: 8px;
        background: var(--color-surface);
        font-family: var(--font-mono, ui-monospace, monospace);
        font-size: 12.5px;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
      }
    `,
  ];
}
