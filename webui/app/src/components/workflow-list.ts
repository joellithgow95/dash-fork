import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { age, until } from "../format.ts";
import { icon } from "../icons.ts";
import { registerPanel, WORKFLOWS_PANEL } from "../panels.ts";
import { dreamRuns, type RunStatus } from "../runs.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, picker } from "../styles.ts";
import type { Builtin, Conversation, Workflow } from "../types.ts";
import { byOwner, isPaused, NEW_WORKFLOW, workflowQuiet, workflowRuns } from "../workflows.ts";
import { problem } from "./common.ts";

@customElement("dash-workflow-list")
export class WorkflowList extends LitElement {
  @state() private busy = 0;
  @state() private error = "";

  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.loadWorkflows();
    void store.loadRoutines();
  }

  /** Run one action for a workflow, keeping its buttons off while it goes and showing a refusal. */
  private async act(workflow: Workflow, work: () => Promise<void>): Promise<void> {
    this.busy = workflow.id;
    this.error = "";
    try {
      await work();
    } catch (error) {
      this.error = `${workflow.name}: ${problem(error)}`;
    } finally {
      this.busy = 0;
    }
  }

  private lastRun(run: Conversation | undefined) {
    if (!run) return nothing;
    const ago = age(run.updated_at);
    return html` ·
      <button class="link" title="Open the last run" @click=${() => store.openChat(run.id)}>
        last run ${ago === "now" ? "just now" : `${ago} ago`}
      </button>`;
  }

  private row(
    id: string,
    name: string,
    status: RunStatus,
    quiet: string,
    run: Conversation | undefined,
    actions: unknown = nothing,
  ) {
    const on = store.view === "workflows" && store.itemId === id;
    return html`<div class="row ${on ? "on" : ""}">
      <div class="main">
        <button class="open" aria-current=${on ? "page" : "false"} @click=${() => store.openItem("workflows", id)}>
          <span class="mark" title=${status}><i class="sdot ${status}"></i></span>
          <span class="clip1">${name}</span>
        </button>
        <div class="sub indent">${quiet}${this.lastRun(run)}</div>
      </div>
      ${actions}
    </div>`;
  }

  private actions(workflow: Workflow) {
    const busy = this.busy === workflow.id;
    const paused = isPaused(workflow);
    return html`<div class="acts">
      ${workflow.triggers.length
        ? html`<button
            class="btn ghost small"
            ?disabled=${busy}
            title=${paused ? "Turn its triggers back on" : "Turn all its triggers off"}
            @click=${() => this.act(workflow, () => store.pauseWorkflow(workflow, !paused))}
          >
            ${paused ? "Resume" : "Pause"}
          </button>`
        : nothing}
      ${workflow.builtin
        ? nothing
        : html`<button
            class="btn small"
            ?disabled=${busy}
            title="Start a run now"
            @click=${() => this.act(workflow, () => store.runWorkflow(workflow.id))}
          >
            Run →
          </button>`}
    </div>`;
  }

  private workflow(workflow: Workflow) {
    const run = workflowRuns(store.conversations, workflow.id)[0];
    const status = run ? store.statusOf(run.id) : "idle";
    return this.row(String(workflow.id), workflow.name, status, workflowQuiet(workflow), run, this.actions(workflow));
  }

  private builtin(builtin: Builtin) {
    const run = builtin.id === "dream" ? dreamRuns(store.conversations)[0] : undefined;
    const status = run ? store.statusOf(run.id) : "idle";
    return this.row(builtin.id, builtin.name, status, until(builtin.next_run), run);
  }

  render() {
    const { builtin, mine } = byOwner(store.workflows);
    return html`
      <div class="head">
        <h1>Workflows</h1>
        <button
          class="btn ghost"
          aria-label="New workflow"
          title="New workflow"
          @click=${() => store.openItem("workflows", NEW_WORKFLOW)}
        >
          ${icon("plus", 15)}
        </button>
      </div>
      ${store.workflowsError ? html`<p class="error">${store.workflowsError}</p>` : nothing}
      ${this.error ? html`<p class="error" role="alert">${this.error}</p>` : nothing}
      <p class="sub group">My workflows</p>
      <div class="list">
        ${store.workflowsLoaded && !mine.length ? html`<div class="empty">No workflows yet.</div>` : nothing}
        ${mine.map((workflow) => this.workflow(workflow))}
      </div>
      ${builtin.length || store.workflowBuiltins.length
        ? html`<p class="sub group">Built in</p>
            <div class="list">
              ${builtin.map((workflow) => this.workflow(workflow))}
              ${store.workflowBuiltins.map((job) => this.builtin(job))}
            </div>`
        : nothing}
    `;
  }

  static styles = [
    base,
    controls,
    picker,
    css`
      .row {
        display: flex;
        align-items: flex-start;
        gap: 6px;
        padding: 8px;
        border-radius: 10px;
      }
      .row:hover,
      .row.on {
        background: var(--color-surface);
      }
      .row.on {
        box-shadow: inset 2px 0 0 var(--color-accent);
      }
      .main {
        flex: 1;
        min-width: 0;
      }
      .open {
        display: flex;
        align-items: center;
        gap: 8px;
        width: 100%;
        padding: 2px 0;
        border: 0;
        background: none;
        color: inherit;
        font: inherit;
        text-align: left;
        cursor: pointer;
      }
      .mark {
        width: 14px;
        display: grid;
        place-items: center;
        flex: none;
      }
      .clip1 {
        flex: 1;
        min-width: 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .indent {
        display: block;
        margin-left: 22px;
      }
      .link {
        padding: 0;
        border: 0;
        background: none;
        color: inherit;
        font: inherit;
        text-decoration: underline;
        text-underline-offset: 2px;
        cursor: pointer;
      }
      .link:hover {
        color: var(--color-text);
      }
      .acts {
        display: flex;
        flex: none;
        gap: 4px;
      }
      .small {
        min-height: 28px;
        padding: 0 10px;
        font-size: 13px;
      }
      .group {
        margin: var(--space-4) 8px var(--space-2);
      }
    `,
  ];
}

registerPanel({
  defaultVisible: true,
  icon: "clock",
  id: WORKFLOWS_PANEL,
  label: "Workflows",
  render: () => html`<dash-workflow-list></dash-workflow-list>`,
});
