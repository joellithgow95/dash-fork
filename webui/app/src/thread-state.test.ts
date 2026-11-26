import assert from "node:assert/strict";
import { test } from "node:test";

import { progressShare, progressText, resumeLists, threadState } from "./thread-state.ts";
import type { Conversation, ThreadState } from "./types.ts";

function conversation(id: string, hours: number, state: ThreadState = "idle"): Conversation {
  const updated = new Date(Date.UTC(2026, 10, 11, 12) - hours * 3_600_000).toISOString();
  return { id, title: id, updated_at: updated, state, status: state === "resolved" ? "resolved" : "open" };
}

const QUIET = { running: false, waiting: false };

test("a thread's state comes from the record unless this browser knows more", () => {
  assert.equal(threadState(conversation("a", 1, "unread"), QUIET), "unread");
  assert.equal(threadState(conversation("a", 1, "working"), QUIET), "working");
  assert.equal(threadState(conversation("a", 1), { running: true, waiting: false }), "working");
  assert.equal(threadState(conversation("a", 1), { running: true, waiting: true }), "needs_you");
  assert.equal(threadState(conversation("a", 1, "resolved"), { running: true, waiting: true }), "resolved");
  assert.equal(threadState(undefined, QUIET), "idle");
});

test("the inbox lists unread threads, then a capped handful of idle ones", () => {
  const list = [
    conversation("old-idle", 30),
    conversation("unread", 4, "unread"),
    conversation("shown", 1, "unread"),
    conversation("done", 2, "resolved"),
    conversation("busy", 3, "working"),
    ...[1, 2, 3, 4, 5].map((hours) => conversation(`idle-${hours}`, hours + 5)),
  ];

  const lists = resumeLists(list, (item) => item.state ?? "idle", new Set(["shown"]));

  assert.deepEqual(lists.unread.map((item) => item.id), ["unread"]);
  assert.deepEqual(lists.recent.map((item) => item.id), ["idle-1", "idle-2", "idle-3", "idle-4", "idle-5"]);
});

test("progress reads as done of total, and nothing without tasks", () => {
  assert.equal(progressText({ done: 2, total: 5 }), "2 of 5");
  assert.equal(progressShare({ done: 2, total: 5 }), 40);
  assert.equal(progressText({ done: 0, total: 0 }), "");
  assert.equal(progressText(undefined), "");
  assert.equal(progressShare(undefined), 0);
});
