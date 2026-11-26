import assert from "node:assert/strict";
import { test } from "node:test";

import {
  BY_HAND,
  byOwner,
  isExpired,
  isPaused,
  nextRun,
  ON_PULL_REQUESTS,
  triggerChips,
  triggerLabel,
  workflowQuiet,
  workflowRuns,
} from "./workflows.ts";
import type { Conversation, Workflow, WorkflowTrigger } from "./types.ts";

function trigger(fields: Partial<WorkflowTrigger> = {}): WorkflowTrigger {
  return {
    cron: "0 7 * * *",
    enabled: true,
    expires_at: null,
    id: 1,
    kind: "schedule",
    next_run_at: null,
    owner: "user",
    run_at: null,
    timezone: "UTC",
    ...fields,
  };
}

function workflow(triggers: WorkflowTrigger[]): Workflow {
  return {
    builtin: null,
    created_at: null,
    id: 3,
    instructions: "Make the paper.",
    labels: {},
    last_run_at: null,
    mode: "fast_forward",
    model: null,
    mounts: [],
    name: "Paper",
    owner: "user",
    steps: [],
    triggers,
    updated_at: null,
  };
}

test("a schedule reads as its schedule and a pull request trigger by name", () => {
  assert.equal(triggerLabel(trigger({ kind: "github", cron: null })), ON_PULL_REQUESTS);
  assert.equal(triggerLabel(trigger()), triggerLabel(trigger({ id: 2 })));
  assert.notEqual(triggerLabel(trigger()), "0 7 * * *");
});

test("a trigger that is off says so", () => {
  assert.equal(triggerLabel(trigger({ kind: "github", enabled: false })), `${ON_PULL_REQUESTS} (off)`);
});

test("a workflow with no triggers is run by hand", () => {
  assert.deepEqual(triggerChips(workflow([])), [BY_HAND]);
  assert.equal(triggerChips(workflow([trigger(), trigger({ id: 2, kind: "github" })])).length, 2);
});

test("a workflow's runs are the threads it started, newest first", () => {
  const conversations: Conversation[] = [
    { id: "old", title: "Paper", updated_at: "2026-11-01T00:00:00Z", workflow_id: 3 },
    { id: "other", title: "Digest", updated_at: "2026-11-03T00:00:00Z", workflow_id: 4 },
    { id: "new", title: "Paper", updated_at: "2026-11-02T00:00:00Z", workflow_id: 3 },
  ];

  assert.deepEqual(
    workflowRuns(conversations, 3).map((conversation) => conversation.id),
    ["new", "old"],
  );
});

test("an expired or paused schedule has no next run", () => {
  const now = Date.parse("2026-11-11T12:00:00Z");
  const soon = trigger({ next_run_at: "2026-11-11T13:00:00Z" });
  const expired = trigger({ id: 2, next_run_at: "2026-11-11T12:30:00Z", expires_at: "2026-11-11T11:00:00Z" });
  const paused = trigger({ id: 3, next_run_at: "2026-11-11T12:10:00Z", enabled: false });

  assert.equal(nextRun(workflow([soon, expired, paused]), now), "2026-11-11T13:00:00Z");
  assert.equal(isExpired(expired, now), true);
  assert.equal(nextRun(workflow([expired, paused]), now), null);
});

test("a workflow's quiet line says when it runs or what starts it", () => {
  const now = Date.parse("2026-11-11T12:00:00Z");

  assert.equal(workflowQuiet(workflow([trigger({ next_run_at: "2026-11-11T14:00:00Z" })]), now), "in 2h");
  assert.equal(workflowQuiet(workflow([trigger({ kind: "github", cron: null })]), now), "on pull requests");
  assert.equal(workflowQuiet(workflow([trigger({ enabled: false })]), now), "paused");
  assert.equal(workflowQuiet(workflow([]), now), "by hand");
});

test("a workflow is paused when every trigger is off, and not when it has none", () => {
  assert.equal(isPaused(workflow([trigger({ enabled: false }), trigger({ id: 2, enabled: false })])), true);
  assert.equal(isPaused(workflow([trigger({ enabled: false }), trigger({ id: 2 })])), false);
  assert.equal(isPaused(workflow([])), false);
});

test("built-in workflows are kept apart from the person's", () => {
  const own = workflow([]);
  const review = { ...workflow([]), builtin: "pr-review", id: 9 };

  assert.deepEqual(byOwner([review, own]), { builtin: [review], mine: [own] });
});
