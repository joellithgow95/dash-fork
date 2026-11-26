import { css, html, LitElement, nothing } from "lit";
import { customElement, property, query, state } from "lit/decorators.js";

import { api } from "../api.ts";
import { MODES } from "../modes.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, page } from "../styles.ts";
import type { Workflow, WorkflowMount, WorkflowStep, RoutineMode, StepKind } from "../types.ts";
import { formStyles, type ScheduleForm } from "./schedule-form.ts";
import { problem } from "./common.ts";

const MODE_CHOICES: RoutineMode[] = ["manual", "fast_forward", "auto"];
const MAX_STEPS = 20;
const DEFAULT_MODEL = "default";

@customElement("dash-workflow-form")
export class WorkflowForm extends LitElement {
  @property({ attribute: false }) workflow: Workflow | null = null;
  @state() private error = "";
  @state() private instructions = "";
  @state() private mode: RoutineMode = "fast_forward";
  @state() private model = DEFAULT_MODEL;
  @state() private mounts: WorkflowMount[] = [];
  @state() private name = "";
  @query("dash-schedule-form") private picker?: ScheduleForm;
  @state() private scheduled = false;
  @state() private saving = false;
  @state() private steps: WorkflowStep[] = [];

  constructor() {
    super();
    new StoreController(this);
  }

  protected willUpdate(changed: Map<string, unknown>): void {
    if (!changed.has("workflow") || !this.workflow) return;
    this.instructions = this.workflow.instructions;
    this.mode = this.workflow.mode;
    this.model = this.workflow.model ?? DEFAULT_MODEL;
    this.mounts = this.workflow.mounts;
    this.name = this.workflow.name;
    this.steps = this.workflow.steps;
  }

  private setStep(index: number, change: Partial<WorkflowStep>): void {
    this.steps = this.steps.map((step, at) => (at === index ? { ...step, ...change } : step));
  }

  private moveStep(index: number, by: number): void {
    const to = index + by;
    if (to < 0 || to >= this.steps.length) return;
    const steps = [...this.steps];
    [steps[index], steps[to]] = [steps[to]!, steps[index]!];
    this.steps = steps;
  }

  private toggleHub(name: string): void {
    this.mounts = this.mounts.some((mount) => mount.kind === "hub" && mount.name === name)
      ? this.mounts.filter((mount) => !(mount.kind === "hub" && mount.name === name))
      : [...this.mounts, { kind: "hub", mode: "ro", name }];
  }

  private async submit(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    const body = {
      instructions: this.instructions.trim(),
      mode: this.mode,
      model: this.model,
      mounts: this.mounts,
      name: this.name.trim(),
      ...(this.workflow?.builtin
        ? {}
        : { steps: this.steps.filter((step) => step.title.trim()).map((step) => ({ ...step, title: step.title.trim() })) }),
    };
    const schedule = !this.workflow && this.scheduled ? this.picker?.draft() : undefined;
    if (typeof schedule === "string") {
      this.error = schedule;
      return;
    }
    this.saving = true;
    this.error = "";
    try {
      const saved = this.workflow
        ? await api<Workflow>(`/api/workflows/${this.workflow.id}`, { method: "PATCH", body })
        : await api<Workflow>("/api/workflows", { method: "POST", body });
      if (schedule) await this.addSchedule(saved, schedule);
      await store.loadWorkflows();
      this.dispatchEvent(new CustomEvent("workflow-saved", { detail: saved }));
      if (!this.workflow) store.openItem("workflows", String(saved.id));
    } catch (error) {
      this.error = problem(error);
    } finally {
      this.saving = false;
    }
  }

  /** Give a just-created workflow its first schedule. A refusal is shown on the workflow's page. */
  private async addSchedule(saved: Workflow, schedule: Record<string, string>): Promise<void> {
    try {
      await api("/api/routines", { method: "POST", body: { ...schedule, workflow_id: saved.id } });
      await store.loadRoutines();
    } catch (error) {
      store.note = `Created, but the schedule was not added: ${problem(error)}`;
    }
  }

  private whenItRuns() {
    if (this.workflow) return nothing;
    return html`<div class="field">
      <label class="check">
        <input
          type="checkbox"
          .checked=${this.scheduled}
          @change=${(event: Event) => (this.scheduled = (event.target as HTMLInputElement).checked)}
        />
        <span>Run on a schedule</span>
      </label>
      ${this.scheduled ? html`<dash-schedule-form bare></dash-schedule-form>` : nothing}
    </div>`;
  }

  private cancel(): void {
    this.dispatchEvent(new Event("workflow-cancel"));
    if (!this.workflow) store.go("workflows");
  }

  private setKind(index: number, kind: StepKind): void {
    const hub = store.catalog.hubs[0]?.name ?? "";
    this.setStep(
      index,
      kind === "script" ? { kind, hub, path: "", commit: "" } : { kind, hub: null, path: null, commit: null },
    );
  }

  private scriptFields(step: WorkflowStep, index: number) {
    if (step.kind !== "script") return nothing;
    return html`<div class="script">
      <select
        aria-label="Step ${index + 1} hub"
        @change=${(event: Event) => this.setStep(index, { hub: (event.target as HTMLSelectElement).value })}
      >
        ${store.catalog.hubs.map((hub) => html`<option value=${hub.name} ?selected=${step.hub === hub.name}>${hub.name}</option>`)}
      </select>
      <input
        type="text"
        class="mono"
        aria-label="Step ${index + 1} file"
        placeholder="bin/deliver.py"
        .value=${step.path ?? ""}
        @input=${(event: Event) => this.setStep(index, { path: (event.target as HTMLInputElement).value })}
      />
      <input
        type="text"
        class="mono"
        aria-label="Step ${index + 1} commit"
        placeholder="commit"
        maxlength="40"
        .value=${step.commit ?? ""}
        @input=${(event: Event) => this.setStep(index, { commit: (event.target as HTMLInputElement).value.trim() })}
      />
      <p class="sub">
        The hub, the file in it, and the hub commit to run it at. Pinning a commit means a later edit to the script
        doesn't change this workflow until you point it at the new commit. The agent fills these in when it writes and
        publishes a script for you.
      </p>
    </div>`;
  }

  private stepRows() {
    return html`<ol class="steps">
      ${this.steps.map(
        (step, index) => html`<li>
          <div class="step">
          <div class="step-head">
            <select
              aria-label="Step ${index + 1} kind"
              @change=${(event: Event) => this.setKind(index, (event.target as HTMLSelectElement).value as StepKind)}
            >
              <option value="agent" ?selected=${step.kind !== "script"}>Agent</option>
              <option value="script" ?selected=${step.kind === "script"} ?disabled=${!store.catalog.hubs.length}>
                Script
              </option>
            </select>
            <input
              type="text"
              aria-label="Step ${index + 1} title"
              placeholder="What this step does"
              maxlength="200"
              .value=${step.title}
              @input=${(event: Event) => this.setStep(index, { title: (event.target as HTMLInputElement).value })}
            />
            <button class="btn ghost" type="button" aria-label="Move up" @click=${() => this.moveStep(index, -1)}>↑</button>
            <button class="btn ghost" type="button" aria-label="Move down" @click=${() => this.moveStep(index, 1)}>↓</button>
            <button
              class="btn ghost"
              type="button"
              aria-label="Remove step"
              @click=${() => (this.steps = this.steps.filter((_, at) => at !== index))}
            >
              ✕
            </button>
          </div>
          ${this.scriptFields(step, index)}
          <textarea
            rows="2"
            aria-label="Step ${index + 1} detail"
            placeholder=${step.kind === "script" ? "What the script is for (optional)" : "How to do it (optional)"}
            maxlength="4000"
            .value=${step.detail}
            @input=${(event: Event) => this.setStep(index, { detail: (event.target as HTMLTextAreaElement).value })}
          ></textarea>
          </div>
        </li>`,
      )}
    </ol>
    <button
      class="btn"
      type="button"
      ?disabled=${this.steps.length >= MAX_STEPS}
      @click=${() => (this.steps = [...this.steps, { detail: "", title: "" }])}
    >
      Add a step
    </button>`;
  }

  private stepsField() {
    if (this.workflow?.builtin) return nothing;
    return html`<div class="field">
      <span>Steps</span>
      <p class="sub">
        Optional. Without steps a run is one turn, and the agent may keep its own task list. With steps, each run walks
        them in order and dash ticks each one off. An agent step is one turn. A script step runs a file from a hub, as
        it was at the commit you give, with no model: publishing the file to the hub is its approval.
      </p>
      ${this.stepRows()}
    </div>`;
  }

  private modes() {
    return html`<div class="modes" role="radiogroup" aria-label="Mode">
      ${MODES.filter((info) => MODE_CHOICES.includes(info.mode as RoutineMode)).map(
        (info) => html`<label class="mode">
          <input
            type="radio"
            name="mode"
            .checked=${this.mode === info.mode}
            @change=${() => (this.mode = info.mode as RoutineMode)}
          />
          <span><b>${info.label}</b> ${info.hint}</span>
        </label>`,
      )}
    </div>`;
  }

  private hubs() {
    if (!store.catalog.hubs.length) return nothing;
    return html`<div class="field">
      <span>Hubs</span>
      ${store.catalog.hubs.map(
        (hub) => html`<label class="check">
          <input
            type="checkbox"
            .checked=${this.mounts.some((mount) => mount.kind === "hub" && mount.name === hub.name)}
            @change=${() => this.toggleHub(hub.name)}
          />
          <span>${hub.name}</span>
        </label>`,
      )}
    </div>`;
  }

  render() {
    return html`
      ${this.workflow ? nothing : html`<button class="btn ghost back" @click=${() => this.cancel()}>All workflows</button>`}
      <h1>${this.workflow ? "Edit workflow" : "New workflow"}</h1>
      <form @submit=${this.submit}>
        <label class="field">
          <span>Name</span>
          <input
            type="text"
            required
            maxlength="120"
            .value=${this.name}
            @input=${(event: Event) => (this.name = (event.target as HTMLInputElement).value)}
          />
        </label>
        <label class="field">
          <span>Instructions</span>
          <textarea
            required
            rows="6"
            maxlength="8000"
            placeholder="What should a run do, and how does it know it is finished?"
            .value=${this.instructions}
            @input=${(event: Event) => (this.instructions = (event.target as HTMLTextAreaElement).value)}
          ></textarea>
        </label>
        ${this.stepsField()}
        <div class="field">
          <span>Mode</span>
          ${this.modes()}
        </div>
        <label class="field">
          <span>Model</span>
          <select @change=${(event: Event) => (this.model = (event.target as HTMLSelectElement).value)}>
            ${(store.models.length ? store.models : [{ id: DEFAULT_MODEL, label: "Default" }]).map(
              (option) => html`<option value=${option.id} ?selected=${this.model === option.id}>${option.label}</option>`,
            )}
          </select>
        </label>
        ${this.hubs()}
        ${this.whenItRuns()}
        ${this.error ? html`<p class="error" role="alert">${this.error}</p>` : nothing}
        <div class="actions">
          <button class="btn primary" type="submit" ?disabled=${this.saving}>
            ${this.workflow ? "Save" : "Create workflow"}
          </button>
          <button class="btn ghost" type="button" @click=${() => this.cancel()}>Cancel</button>
        </div>
      </form>
    `;
  }

  static styles = [
    base,
    controls,
    page,
    formStyles,
    css`
      .steps {
        display: grid;
        gap: var(--space-3);
        margin: 0;
        padding-left: 20px;
      }
      .steps .step {
        display: grid;
        gap: 6px;
      }
      .step-head {
        display: flex;
        gap: 6px;
      }
      .step-head input {
        flex: 1;
      }
      .field > .btn {
        justify-self: start;
      }
      .script {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
      }
      .script input {
        flex: 1;
      }
      .script .sub {
        flex-basis: 100%;
      }
      .sub {
        margin: 0;
        color: var(--color-text-muted);
        font-size: 13.5px;
      }
    `,
  ];
}
