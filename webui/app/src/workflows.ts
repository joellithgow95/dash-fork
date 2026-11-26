import { until } from "./format.ts";
import { newestFirst } from "./origins.ts";
import { describeSchedule } from "./schedule.ts";
import type { BuiltinId, Conversation, Workflow, WorkflowTrigger } from "./types.ts";

export const NEW_WORKFLOW = "new";
// Where workflows lived before they were merged: /routines and /routines/<routine id>.
export const OLD_ROUTINES_PATH = "routines";
export const BY_HAND = "By hand";
export const ON_PULL_REQUESTS = "On pull requests";
// The built-in job that fetches sources. It belongs to Sources, so Workflows doesn't list it.
export const SOURCES_JOB: BuiltinId = "scrape";

/** True for the jobs Kubernetes schedules, which are listed with workflows but not run by them. */
export function isBuiltin(id: string): id is BuiltinId {
  return id === "scrape" || id === "dream";
}

/** What starts a run, in words: a schedule, a pull request, and "off" when it is switched off. */
export function triggerLabel(trigger: WorkflowTrigger): string {
  const label = trigger.kind === "github" ? ON_PULL_REQUESTS : describeSchedule(trigger);
  return trigger.enabled ? label : `${label} (off)`;
}

/** The chips a workflow's row shows: one per trigger, or "By hand" when nothing starts it. */
export function triggerChips(workflow: Workflow): string[] {
  return workflow.triggers.length ? workflow.triggers.map(triggerLabel) : [BY_HAND];
}

/** The threads the workflow started, newest first. */
export function workflowRuns(conversations: Conversation[], workflowId: number): Conversation[] {
  return newestFirst(conversations.filter((conversation) => conversation.workflow_id === workflowId));
}

/** True once an agent-made schedule has passed its expiry and stopped firing. */
export function isExpired(trigger: WorkflowTrigger, now: number = Date.now()): boolean {
  return trigger.expires_at !== null && new Date(trigger.expires_at).getTime() <= now;
}

/** The next time any of the workflow's live schedules fires, or null if none will. */
export function nextRun(workflow: Workflow, now: number = Date.now()): string | null {
  const due = workflow.triggers
    .filter((trigger) => trigger.kind === "schedule" && trigger.enabled && trigger.next_run_at && !isExpired(trigger, now))
    .map((trigger) => trigger.next_run_at as string)
    .sort();
  return due[0] ?? null;
}

/** The short line a workflow's row in the rail shows: when it next runs, or what starts it. */
export function workflowQuiet(workflow: Workflow, now: number = Date.now()): string {
  const next = nextRun(workflow, now);
  if (next) return until(next, now);
  if (workflow.triggers.some((trigger) => trigger.kind === "github" && trigger.enabled)) return "on pull requests";
  return workflow.triggers.length ? "paused" : "by hand";
}

/** True when the workflow has triggers and every one is switched off. */
export function isPaused(workflow: Workflow): boolean {
  return workflow.triggers.length > 0 && workflow.triggers.every((trigger) => !trigger.enabled);
}

/** The person's and the agent's workflows first, then dash's own, each in the order given. */
export function byOwner(workflows: Workflow[]): { builtin: Workflow[]; mine: Workflow[] } {
  return {
    builtin: workflows.filter((workflow) => workflow.builtin),
    mine: workflows.filter((workflow) => !workflow.builtin),
  };
}
