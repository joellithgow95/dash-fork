import assert from "node:assert/strict";
import { test } from "node:test";

import { awaitingApproval, dreamRuns, runStatus } from "./runs.ts";
import type { Conversation, InboxItem } from "./types.ts";

function conversation(id: string, hours: number, extra: Partial<Conversation> = {}): Conversation {
  const updated = new Date(Date.UTC(2026, 10, 8, 12) - hours * 3_600_000).toISOString();
  return { id, title: id, updated_at: updated, ...extra };
}

const LIST: Conversation[] = [
  conversation("run-a", 20, { routine_id: 2, origin: "routine" }),
  conversation("run-b", 1, { routine_id: 2, origin: "routine" }),
  conversation("other", 0, { routine_id: 3, origin: "routine" }),
  conversation("dream-old", 40, { origin: "dream" }),
  conversation("dream-new", 3, { origin: "dream" }),
  conversation("chat", 0),
];

test("dream runs are the dream conversations, newest first", () => {
  assert.deepEqual(dreamRuns(LIST).map((item) => item.id), ["dream-new", "dream-old"]);
});

test("an open approval on a conversation means it waits on you", () => {
  const inbox = [
    { id: 1, kind: "approval", conversation_id: "run-b" },
    { id: 2, kind: "message", conversation_id: "run-a" },
  ] as InboxItem[];

  assert.equal(awaitingApproval(inbox, "run-b"), true);
  assert.equal(awaitingApproval(inbox, "run-a"), false);
});

test("waiting outranks running and idle is the default", () => {
  assert.equal(runStatus(true, true), "waiting");
  assert.equal(runStatus(true, false), "running");
  assert.equal(runStatus(false, false), "idle");
});
