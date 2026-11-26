import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { api } from "../api.ts";
import { modeInfo } from "../modes.ts";
import { until } from "../format.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, detail, page } from "../styles.ts";
import type { Workflow, WorkflowTrigger } from "../types.ts";
import { isExpired, isPaused, triggerLabel, workflowRuns } from "../workflows.ts";
import { chipStyles, problem, stamp } from "./common.ts";
import "./schedule-form.ts";
import "./thread-list.ts";
import "./workflow-form.ts";
import { workflowChipsFor } from "./workflows.ts";

// What the schedule form is open for: a new schedule, or the id of the one being changed.
const ADDING = "new";


@customElement("dash-workflow-detail")
export class WorkflowDetail extends LitElement {
  @state() private editing = false;
  @state() private error = "";
  @state() private note = "";
  @state() private removing = false;
  @state() private scheduling: number | typeof ADDING | null = null;
  @state() private unscheduling: number | null = null;
  private shown = "";

  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.loadWorkflows();
    void store.loadRoutines();
  }

  protected willUpdate(): void {
    if (store.itemId === this.shown) return;
    this.shown = store.itemId;
    this.editing = false;
    this.error = "";
    this.note = "";
    this.removing = false;
    this.scheduling = null;
    this.unscheduling = null;
  }

  private async act(work: () => Promise<unknown>, done: string): Promise<void> {
    this.error = "";
    this.note = "";
    try {
      await work();
      await store.loadWorkflows();
      this.note = done;
    } catch (error) {
      this.error = problem(error);
    }
  }

  private toggle(workflow: Workflow, trigger: WorkflowTrigger): Promise<void> {
    return this.act(
      async () => {
        await api(`/api/workflows/${workflow.id}/triggers/${trigger.id}`, {
          method: "PATCH",
          body: { enabled: !trigger.enabled },
        });
        await store.loadRoutines();
      },
      trigger.enabled ? "Turned off." : "Turned on.",
    );
  }

  private renew(trigger: WorkflowTrigger): Promise<void> {
    return this.act(
      () => api(`/api/routines/${trigger.id}`, { method: "PATCH", body: { renew: true } }),
      "Renewed for 7 days.",
    );
  }

  private async unschedule(trigger: WorkflowTrigger): Promise<void> {
    if (this.unscheduling !== trigger.id) {
      this.unscheduling = trigger.id;
      return;
    }
    this.unscheduling = null;
    await this.act(async () => {
      await api(`/api/routines/${trigger.id}`, { method: "DELETE" });
      await store.loadRoutines();
    }, "Schedule removed.");
  }

  private async runNow(workflow: Workflow): Promise<void> {
    this.error = "";
    try {
      await store.runWorkflow(workflow.id);
    } catch (error) {
      this.error = problem(error);
    }
  }

  private pause(workflow: Workflow): Promise<void> {
    const paused = isPaused(workflow);
    return this.act(() => store.pauseWorkflow(workflow, !paused), paused ? "Resumed." : "Paused.");
  }

  private async confirmRemove(workflow: Workflow): Promise<void> {
    if (!this.removing) {
      this.removing = true;
      return;
    }
    this.removing = false;
    try {
      await api(`/api/workflows/${workflow.id}`, { method: "DELETE" });
      await Promise.all([store.loadWorkflows(), store.loadRoutines()]);
      store.go("workflows");
    } catch (error) {
      this.error = problem(error);
    }
  }

  private steps(workflow: Workflow) {
    if (!workflow.steps.length) {
      return html`<p class="sub">No fixed steps. A run is one turn, and the agent keeps its own task list.</p>`;
    }
    return html`<ol class="steps">
      ${workflow.steps.map(
        (step) =>
          html`<li>
            <b>${step.title}</b>
            ${step.kind === "script"
              ? html`<div class="sub mono">Script ${step.path} from ${step.hub} at ${(step.commit ?? "").slice(0, 7)}</div>`
              : nothing}
            ${step.detail ? html`<div class="sub">${step.detail}</div>` : nothing}
          </li>`,
      )}
    </ol>`;
  }

  private scheduleForm(workflow: Workflow, schedule: WorkflowTrigger | null) {
    return html`<dash-schedule-form
      .workflowId=${workflow.id}
      .schedule=${schedule}
      @schedule-saved=${() => {
        this.scheduling = null;
        this.note = schedule ? "Schedule changed." : "Schedule added.";
      }}
      @schedule-cancel=${() => (this.scheduling = null)}
    ></dash-schedule-form>`;
  }

  private when(trigger: WorkflowTrigger) {
    if (trigger.kind !== "schedule") return nothing;
    if (isExpired(trigger)) return html`<span class="sub">expired ${stamp(trigger.expires_at, "")}</span>`;
    const next = trigger.enabled && trigger.next_run_at ? `next ${until(trigger.next_run_at)} · ` : "";
    const expires = trigger.expires_at ? ` · expires ${stamp(trigger.expires_at, "")}` : "";
    return html`<span class="sub">${next}${trigger.timezone}${expires}</span>`;
  }

  private loaded(workflow: Workflow): string {
    const mounted = workflow.mounts.map((mount) => `${mount.name}${mount.mode === "rw" ? " (writable)" : ""}`);
    const scripts = [...new Set(workflow.steps.filter((step) => step.kind === "script" && step.hub).map((step) => step.hub))]
      .filter((hub) => !workflow.mounts.some((mount) => mount.name === hub))
      .map((hub) => `${hub} (for its scripts)`);
    return [...mounted, ...scripts].join(", ") || "None";
  }

  private triggerRow(workflow: Workflow, trigger: WorkflowTrigger) {
    if (this.scheduling === trigger.id) return html`<li class="editing">${this.scheduleForm(workflow, trigger)}</li>`;
    const schedule = trigger.kind === "schedule";
    return html`<li>
      <span class="grow"
        >${triggerLabel(trigger)}${trigger.owner === "agent" ? html` <span class="pill">Agent</span>` : nothing}
        ${this.when(trigger)}</span
      >
      ${trigger.expires_at ? html`<button class="btn ghost" @click=${() => this.renew(trigger)}>Renew</button>` : nothing}
      ${schedule ? html`<button class="btn ghost" @click=${() => (this.scheduling = trigger.id)}>Edit</button>` : nothing}
      <button class="btn" @click=${() => this.toggle(workflow, trigger)}>${trigger.enabled ? "Turn off" : "Turn on"}</button>
      ${schedule
        ? html`<button class="btn ghost danger" @click=${() => this.unschedule(trigger)}>
            ${this.unscheduling === trigger.id ? "Remove?" : "Remove"}
          </button>`
        : nothing}
    </li>`;
  }

  private triggers(workflow: Workflow) {
    const empty = !workflow.triggers.length && this.scheduling !== ADDING;
    return html`
      ${empty ? html`<p class="sub">Nothing starts this workflow on its own. Run it now, or add a schedule.</p>` : nothing}
      <ul class="triggers">
        ${workflow.triggers.map((trigger) => this.triggerRow(workflow, trigger))}
      </ul>
      ${this.scheduling === ADDING
        ? this.scheduleForm(workflow, null)
        : workflow.builtin
          ? nothing
          : html`<button class="btn" @click=${() => (this.scheduling = ADDING)}>Add schedule</button>`}
    `;
  }

  private facts(workflow: Workflow) {
    const model = store.models.find((option) => option.id === workflow.model)?.label ?? workflow.model ?? "Default";
    return html`<dl class="facts">
      <dt>Mode</dt>
      <dd>${modeInfo(workflow.mode).label}. ${modeInfo(workflow.mode).hint}</dd>
      <dt>Model</dt>
      <dd>${model}</dd>
      <dt>Hubs and repos</dt>
      <dd>${this.loaded(workflow)}</dd>
      <dt>Last run</dt>
      <dd>${stamp(workflow.last_run_at, "never")}</dd>
      <dt>Owner</dt>
      <dd>${workflow.builtin ? "Built in" : workflow.owner === "agent" ? "Created by the agent" : "You"}</dd>
    </dl>`;
  }

  private actions(workflow: Workflow) {
    return html`<div class="actions">
      ${workflow.builtin ? nothing : html`<button class="btn primary" @click=${() => this.runNow(workflow)}>Run now</button>`}
      ${workflow.triggers.length
        ? html`<button class="btn" @click=${() => this.pause(workflow)}>${isPaused(workflow) ? "Resume" : "Pause"}</button>`
        : nothing}
      <button class="btn" @click=${() => (this.editing = true)}>Edit</button>
      ${workflow.builtin
        ? nothing
        : html`<button class="btn danger" @click=${() => this.confirmRemove(workflow)}>
            ${this.removing ? "Delete with its triggers?" : "Delete"}
          </button>`}
    </div>`;
  }

  private body(workflow: Workflow) {
    return html`
      <h1>${workflow.name}${workflowChipsFor(workflow)}</h1>
      ${this.actions(workflow)}
      ${this.note ? html`<p class="note" role="status">${this.note}</p>` : nothing}
      <h2>Instructions</h2>
      <p class="full">${workflow.instructions}</p>
      <h2>Steps</h2>
      ${this.steps(workflow)}
      ${this.facts(workflow)}
      <h2>When it runs</h2>
      ${this.triggers(workflow)}
      <h2>Runs</h2>
      <dash-thread-list
        .items=${workflowRuns(store.conversations, workflow.id)}
        .markers=${false}
        empty="No runs yet"
      ></dash-thread-list>
    `;
  }

  render() {
    const workflow = store.workflows.find((item) => String(item.id) === store.itemId);
    if (workflow && this.editing) {
      return html`<dash-workflow-form
        embedded
        .workflow=${workflow}
        @workflow-saved=${() => (this.editing = false)}
        @workflow-cancel=${() => (this.editing = false)}
      ></dash-workflow-form>`;
    }
    return html`
      <button class="btn ghost back" @click=${() => store.go("workflows")}>All workflows</button>
      ${workflow
        ? this.body(workflow)
        : store.workflowsLoaded
          ? html`<h1>Workflow</h1>
              <p class="lead">There is no workflow ${store.itemId}. It may have been deleted.</p>`
          : nothing}
      ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
    `;
  }

  static styles = [
    base,
    controls,
    page,
    detail,
    chipStyles,
    css`
      .chips {
        flex-wrap: wrap;
      }
      .note {
        margin: var(--space-3) 0;
        color: var(--color-text-muted);
        font-size: 13.5px;
      }
      .sub {
        color: var(--color-text-muted);
        font-size: 13.5px;
      }
      .steps {
        display: grid;
        gap: var(--space-2);
        padding-left: 20px;
      }
      .triggers {
        display: grid;
        gap: var(--space-2);
        margin: 0;
        padding: 0;
        list-style: none;
      }
      .triggers {
        margin-bottom: var(--space-3);
      }
      .triggers li {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: var(--space-2);
      }
      .triggers li.editing {
        display: block;
      }
      .triggers .sub {
        display: block;
      }
      .grow {
        flex: 1;
      }
      .mono {
        font-family: var(--font-mono, ui-monospace, monospace);
      }
      h2 {
        margin-top: var(--space-4);
      }
    `,
  ];
}
