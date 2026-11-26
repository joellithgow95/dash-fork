import { css, html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";

import { icon } from "../icons.ts";
import { byOwner, NEW_WORKFLOW, triggerChips } from "../workflows.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, openRow, page } from "../styles.ts";
import type { Builtin, Workflow } from "../types.ts";
import { builtinWhen, chipStyles, stamp } from "./common.ts";

export function workflowChipsFor(workflow: Workflow) {
  return html`<span class="chips"
    >${triggerChips(workflow).map((label) => html`<span class="pill">${label}</span>`)}${workflow.builtin
      ? html`<span class="pill">Built in</span>`
      : nothing}${workflow.owner === "agent" ? html`<span class="pill">Agent</span>` : nothing}</span
  >`;
}

@customElement("dash-workflows")
export class Workflows extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.loadWorkflows();
    void store.loadRoutines();
  }

  private builtin(builtin: Builtin) {
    return html`<div class="row">
      <div class="grow">
        <button class="open" @click=${() => store.openItem("workflows", builtin.id)}>${builtin.name}</button>
        <div class="sub">${builtinWhen(builtin)}</div>
      </div>
    </div>`;
  }

  private row(workflow: Workflow) {
    const steps = workflow.steps.length;
    return html`<div class="row">
      <div class="grow">
        <button class="open" @click=${() => store.openItem("workflows", String(workflow.id))}>${workflow.name}</button>
        ${workflowChipsFor(workflow)}
        <div class="sub">
          ${steps ? `${steps} ${steps === 1 ? "step" : "steps"} · ` : ""}Last run ${stamp(workflow.last_run_at, "never")}
        </div>
      </div>
    </div>`;
  }

  render() {
    const { builtin, mine } = byOwner(store.workflows);
    return html`
      <h1>Workflows</h1>
      <p class="lead">
        A workflow is work dash does without you typing it: instructions, optional steps, and the mode, model and hubs
        it starts with. It runs on its schedule, on an event such as a pull request, or when you press Run. Each run is a
        thread that resolves itself when its work is done.
      </p>
      <button class="btn primary" @click=${() => store.openItem("workflows", NEW_WORKFLOW)}>
        ${icon("plus", 15)}New workflow
      </button>
      ${store.workflowsError ? html`<p class="error">${store.workflowsError}</p>` : nothing}
      <h2>My workflows</h2>
      <div class="list">
        ${store.workflowsLoaded && !mine.length ? html`<div class="empty">No workflows yet.</div>` : nothing}
        ${mine.map((workflow) => this.row(workflow))}
      </div>
      ${builtin.length || store.workflowBuiltins.length
        ? html`<h2>Built in</h2>
            <div class="list">
              ${builtin.map((workflow) => this.row(workflow))}
              ${store.workflowBuiltins.map((job) => this.builtin(job))}
            </div>`
        : nothing}
    `;
  }

  static styles = [
    base,
    controls,
    page,
    openRow,
    chipStyles,
    css`
      .top {
        margin-top: var(--space-4);
      }
      .chips {
        flex-wrap: wrap;
      }
    `,
  ];
}
