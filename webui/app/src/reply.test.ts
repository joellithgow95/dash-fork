import assert from "node:assert/strict";
import { test } from "node:test";

import { applyEvent, emptyReply, replyFromEvents } from "./reply.ts";
import type { StreamEvent } from "./types.ts";

const run = (events: StreamEvent[]) => events.reduce(applyEvent, emptyReply());

test("text and reasoning accumulate separately", () => {
  const reply = run([
    { kind: "reasoning", text: "hm" },
    { kind: "reasoning", text: "m" },
    { kind: "delta", text: "Hel" },
    { kind: "delta", text: "lo" },
  ]);

  assert.equal(reply.thinking, "hmm");
  assert.equal(reply.text, "Hello");
});

test("a tool row is keyed by its call id and keeps its first label", () => {
  const reply = run([
    { kind: "tool", tool: "run_command", toolCallId: "c1", label: "ls", status: "running" },
    { kind: "tool", tool: "run_command", toolCallId: "c1", status: "completed" },
  ]);

  assert.equal(reply.tools.length, 1);
  assert.deepEqual(
    [reply.tools[0]?.label, reply.tools[0]?.status],
    ["ls", "completed"],
  );
});

test("a tool with no call id is keyed by its position", () => {
  const reply = run([
    { kind: "tool", tool: "fetch_url" },
    { kind: "tool", tool: "fetch_url" },
  ]);

  assert.equal(reply.tools.length, 2);
  assert.equal(reply.tools[0]?.status, "running");
});

test("an approval marks its tool as waiting and is listed", () => {
  const reply = run([
    { kind: "tool", tool: "run_command", toolCallId: "c1", label: "git push" },
    {
      kind: "approval",
      item_id: 7,
      tool: "run_command",
      label: "git push",
      toolCallId: "c1",
      conversation_id: "abc",
    },
  ]);

  assert.equal(reply.tools[0]?.status, "waiting");
  assert.deepEqual(reply.approvals, [
    { itemId: 7, tool: "run_command", label: "git push", toolCallId: "c1", conversationId: "abc" },
  ]);
});

test("done settles running tools and records what the turn awaits", () => {
  const reply = run([
    { kind: "tool", tool: "a", toolCallId: "1", status: "running" },
    { kind: "tool", tool: "b", toolCallId: "2", status: "waiting" },
    { kind: "done", awaiting: [4] },
  ]);

  assert.deepEqual(
    reply.tools.map((row) => row.status),
    ["completed", "waiting"],
  );
  assert.deepEqual(reply.awaiting, [4]);
  assert.equal(reply.done, true);
});

test("an error ends the reply and keeps its message", () => {
  const reply = run([
    { kind: "delta", text: "partial" },
    { kind: "error", message: "upstream down" },
  ]);

  assert.equal(reply.error, "upstream down");
  assert.equal(reply.text, "partial");
  assert.equal(reply.done, true);
});

test("memories, status and unknown events", () => {
  const reply = run([
    { kind: "memories", items: ["a", "b", "c"] },
    { kind: "status", message: "thinking harder" },
    { kind: "ping" },
  ]);

  assert.deepEqual(reply.recalled, ["a", "b", "c"]);
  assert.deepEqual(reply.statuses, ["thinking harder"]);
  assert.equal(reply.text, "");
});

test("applying an event never changes the reply it was given", () => {
  const before = run([{ kind: "tool", tool: "a", toolCallId: "1" }]);
  const frozen = JSON.stringify(before);

  applyEvent(before, { kind: "done" });
  applyEvent(before, { kind: "tool", tool: "a", toolCallId: "1", status: "completed" });

  assert.equal(JSON.stringify(before), frozen);
});

test("a stored reply shows its saved text and is finished", () => {
  const reply = replyFromEvents(
    [
      { kind: "delta", text: "stream" },
      { kind: "tool", tool: "a", toolCallId: "1" },
    ],
    "the saved answer",
  );

  assert.equal(reply.text, "the saved answer");
  assert.equal(reply.done, true);
  assert.equal(reply.tools[0]?.status, "completed");
});

test("artifact events are recorded and updated in place by id", () => {
  const reply = run([
    {
      kind: "artifact",
      id: "plan-1234",
      title: "Plan",
      artifact_kind: "markdown",
      version: 1,
      action: "created",
    },
    {
      kind: "artifact",
      id: "plan-1234",
      title: "Plan v2",
      artifact_kind: "markdown",
      version: 2,
      action: "updated",
    },
  ]);

  assert.deepEqual(reply.artifacts, [
    { action: "updated", id: "plan-1234", kind: "markdown", title: "Plan v2", version: 2 },
  ]);
});
