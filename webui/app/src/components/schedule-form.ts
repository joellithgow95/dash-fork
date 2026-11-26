import { css, html, LitElement, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";

import { api } from "../api.ts";
import {
  buildCron,
  choiceFromSource,
  DEFAULT_CHOICE,
  type IntervalUnit,
  type ScheduleChoice,
  type ScheduleKind,
  WEEKDAYS,
} from "../schedule.ts";
import { store } from "../store.ts";
import { base, controls, page } from "../styles.ts";
import type { WorkflowTrigger } from "../types.ts";
import { problem } from "./common.ts";

const KINDS: [ScheduleKind, string][] = [
  ["daily", "Every day at"],
  ["interval", "Every N minutes or hours"],
  ["weekly", "Weekly on"],
  ["once", "Once at a date and time"],
  ["cron", "Advanced: cron expression"],
];

function browserZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/** Field, input and action styles shared by the workflow and schedule forms. */
export const formStyles = css`
      :host([embedded]) {
        padding: 0;
      }
      :host([bare]) {
        display: grid;
        gap: var(--space-3);
        max-width: none;
        margin: 0;
        padding: 0;
      }
      form {
        display: grid;
        gap: var(--space-4);
      }
      .field {
        display: grid;
        gap: 6px;
      }
      .field > span,
      .check span {
        font-size: 14px;
      }
      .field > span {
        font-weight: 600;
      }
      input[type="text"],
      input[type="number"],
      input[type="time"],
      input[type="datetime-local"],
      select,
      textarea {
        min-height: 40px;
        padding: 0 10px;
        border: 0;
        border-radius: 9px;
        background: var(--color-surface);
        font: inherit;
        font-size: 16px;
        color: inherit;
      }
      textarea {
        padding: 10px;
        resize: vertical;
        line-height: 1.5;
      }
      input:focus-visible,
      select:focus-visible,
      textarea:focus-visible {
        outline: 1.5px solid var(--color-accent);
      }
      .when,
      .inline,
      .days {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: var(--space-2);
      }
      input[type="number"] {
        width: 80px;
      }
      .mono {
        font-family: var(--font-mono, ui-monospace, monospace);
        min-width: 200px;
      }
      .day,
      .check,
      .mode {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      .mode {
        align-items: flex-start;
        padding: 4px 0;
      }
      .modes {
        display: grid;
      }
      .mode b {
        font-weight: 600;
      }
      .mode span {
        color: var(--color-text-muted);
      }
      .mode b {
        color: var(--color-text);
      }
      .actions {
        display: flex;
        gap: var(--space-2);
      }
      .back {
        margin: var(--space-4) 0 0 -14px;
      }
    `;

@customElement("dash-schedule-form")
export class ScheduleForm extends LitElement {
  /** Only the fields, for a form that saves the schedule itself: it reads them with `draft()`. */
  @property({ type: Boolean }) bare = false;
  @property({ attribute: false }) schedule: WorkflowTrigger | null = null;
  @property({ type: Number }) workflowId = 0;
  @state() private choice: ScheduleChoice = DEFAULT_CHOICE;
  @state() private error = "";
  @state() private saving = false;
  @state() private timezone = browserZone();

  protected willUpdate(changed: Map<string, unknown>): void {
    if (!changed.has("schedule") || !this.schedule) return;
    this.choice = choiceFromSource(this.schedule);
    this.timezone = this.schedule.timezone;
  }

  private pick(change: Partial<ScheduleChoice>): void {
    this.choice = { ...this.choice, ...change };
  }

  private toggleDay(day: number): void {
    const days = this.choice.days.includes(day)
      ? this.choice.days.filter((other) => other !== day)
      : [...this.choice.days, day];
    this.pick({ days });
  }

  private when(): { cron: string } | { run_at: string } | string {
    if (this.choice.kind === "once") {
      return this.choice.at ? { run_at: `${this.choice.at}:00` } : "Choose a date and time.";
    }
    const cron = buildCron(this.choice);
    return cron ? { cron } : "Complete the schedule.";
  }

  /** Return the schedule as the routines API takes it, or what is missing from it. */
  draft(): ({ cron: string } | { run_at: string }) & { timezone: string } | string {
    const when = this.when();
    return typeof when === "string" ? when : { ...when, timezone: this.timezone.trim() };
  }

  private async submit(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    const body = this.draft();
    if (typeof body === "string") {
      this.error = body;
      return;
    }
    this.saving = true;
    this.error = "";
    try {
      if (this.schedule) {
        await api(`/api/routines/${this.schedule.id}`, { method: "PATCH", body });
      } else {
        await api("/api/routines", { method: "POST", body: { ...body, workflow_id: this.workflowId } });
      }
      await Promise.all([store.loadWorkflows(), store.loadRoutines()]);
      this.dispatchEvent(new Event("schedule-saved"));
    } catch (error) {
      this.error = problem(error);
    } finally {
      this.saving = false;
    }
  }

  private weekdays() {
    return html`<div class="days" role="group" aria-label="Days">
      ${WEEKDAYS.map(
        (label, day) => html`<label class="day">
          <input type="checkbox" .checked=${this.choice.days.includes(day)} @change=${() => this.toggleDay(day)} />
          ${label.slice(0, 3)}
        </label>`,
      )}
    </div>`;
  }

  private timeInput() {
    return html`<input
      type="time"
      required
      aria-label="Time"
      .value=${this.choice.time}
      @input=${(event: Event) => this.pick({ time: (event.target as HTMLInputElement).value })}
    />`;
  }

  private detail() {
    switch (this.choice.kind) {
      case "daily":
        return this.timeInput();
      case "weekly":
        return html`${this.weekdays()}${this.timeInput()}`;
      case "interval":
        return html`<span class="inline"
          >Every
          <input
            type="number"
            min="1"
            max="59"
            aria-label="How many"
            .value=${String(this.choice.every)}
            @input=${(event: Event) => this.pick({ every: Number((event.target as HTMLInputElement).value) })}
          />
          <select
            aria-label="Unit"
            @change=${(event: Event) => this.pick({ unit: (event.target as HTMLSelectElement).value as IntervalUnit })}
          >
            <option value="minutes" ?selected=${this.choice.unit === "minutes"}>minutes</option>
            <option value="hours" ?selected=${this.choice.unit === "hours"}>hours</option>
          </select></span
        >`;
      case "once":
        return html`<input
          type="datetime-local"
          required
          aria-label="Date and time"
          .value=${this.choice.at}
          @input=${(event: Event) => this.pick({ at: (event.target as HTMLInputElement).value })}
        />`;
      case "cron":
        return html`<input
          type="text"
          class="mono"
          placeholder="*/15 * * * *"
          aria-label="Cron expression"
          .value=${this.choice.cron}
          @input=${(event: Event) => this.pick({ cron: (event.target as HTMLInputElement).value })}
        />`;
    }
  }

  private fields() {
    return html`
        <div class="field">
          <span>${this.schedule ? "Change the schedule" : this.bare ? "Schedule" : "Run it on a schedule"}</span>
          <div class="when">
            <select
              aria-label="Schedule type"
              @change=${(event: Event) =>
                this.pick({ kind: (event.target as HTMLSelectElement).value as ScheduleKind })}
            >
              ${KINDS.map(
                ([kind, label]) => html`<option value=${kind} ?selected=${this.choice.kind === kind}>${label}</option>`,
              )}
            </select>
            ${this.detail()}
          </div>
        </div>
        <label class="field">
          <span>Timezone</span>
          <input
            type="text"
            required
            list="zones"
            .value=${this.timezone}
            @input=${(event: Event) => (this.timezone = (event.target as HTMLInputElement).value)}
          />
          <datalist id="zones">
            ${Intl.supportedValuesOf("timeZone").map((zone) => html`<option value=${zone}></option>`)}
          </datalist>
        </label>
    `;
  }

  render() {
    if (this.bare) return this.fields();
    return html`
      <form @submit=${this.submit}>
        ${this.fields()}
        ${this.error ? html`<p class="error" role="alert">${this.error}</p>` : nothing}
        <div class="actions">
          <button class="btn primary" type="submit" ?disabled=${this.saving}>
            ${this.schedule ? "Save schedule" : "Add schedule"}
          </button>
          <button class="btn ghost" type="button" @click=${() => this.dispatchEvent(new Event("schedule-cancel"))}>
            Cancel
          </button>
        </div>
      </form>
    `;
  }

  static styles = [base, controls, page, formStyles];
}
