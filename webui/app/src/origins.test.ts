import assert from "node:assert/strict";
import { test } from "node:test";

import { filterThreads, isCapped, LIST_CAP, originOf, ownChats, type ThreadFilter } from "./origins.ts";
import type { Conversation } from "./types.ts";

function conversation(id: string, hours: number, extra: Partial<Conversation> = {}): Conversation {
  const updated = new Date(Date.UTC(2026, 10, 8, 12) - hours * 3_600_000).toISOString();
  return { id, title: `Thread ${id}`, updated_at: updated, ...extra };
}

const MIXED: Conversation[] = [
  conversation("old", 30),
  conversation("dream", 2, { origin: "dream", title: "Dream 2026-11-08" }),
  conversation("run", 1, { origin: "routine", routine_id: 4 }),
  conversation("by-hand", 4, { origin: "workflow", workflow_id: 2 }),
  conversation("new", 0, { origin: "chat" }),
  conversation("review", 5, { origin: "review", title: "Weekly review" }),
];

test("a conversation without origin is a chat, or a routine run when it has a routine", () => {
  assert.equal(originOf(conversation("a", 0)), "chat");
  assert.equal(originOf(conversation("b", 0, { routine_id: 3 })), "routine");
  assert.equal(originOf(conversation("c", 0, { routine_id: 3, origin: "dream" })), "dream");
});

test("the sidebar keeps only chats, newest first, up to the limit", () => {
  assert.deepEqual(ownChats(MIXED, 8).map((item) => item.id), ["new", "old"]);
  assert.deepEqual(ownChats(MIXED, 1).map((item) => item.id), ["new"]);
});

test("each filter keeps its origins and All keeps everything", () => {
  const ids = (filter: ThreadFilter) => filterThreads(MIXED, filter, "").map((item) => item.id);

  assert.deepEqual(ids("all"), ["new", "run", "dream", "by-hand", "review", "old"]);
  assert.deepEqual(ids("chat"), ["new", "old"]);
  assert.deepEqual(ids("workflow"), ["run", "by-hand"]);
  assert.deepEqual(ids("dream"), ["dream"]);
  assert.deepEqual(ids("review"), ["review"]);
});

test("search matches the title without regard to case, inside the chosen filter", () => {
  assert.deepEqual(filterThreads(MIXED, "all", " WEEKLY ").map((item) => item.id), ["review"]);
  assert.deepEqual(filterThreads(MIXED, "chat", "weekly"), []);
});

test("a list at the cap may be cut short", () => {
  const full = Array.from({ length: LIST_CAP }, (_, at) => conversation(String(at), at));

  assert.equal(isCapped(full), true);
  assert.equal(isCapped(full.slice(1)), false);
});
