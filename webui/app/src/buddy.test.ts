import assert from "node:assert/strict";
import { test } from "node:test";

import { buddyLine, buddyState, replyState, toolState, type BuddyInput } from "./buddy.ts";
import { emptyReply, type Reply, type ToolRow } from "./reply.ts";

const quiet: BuddyInput = { failed: false, inFlight: 0, needs: 0, offline: false, replies: [] };

function tool(name: string, status: string): ToolRow {
  return { id: name, tool: name, label: name, status, emoji: "" };
}

function reply(change: Partial<Reply>): Reply {
  return { ...emptyReply(), ...change };
}

test("a tool name picks searching, reading or tool", () => {
  assert.equal(toolState("web_search"), "searching");
  assert.equal(toolState("fetch_page"), "reading");
  assert.equal(toolState("sandbox_exec"), "tool");
});

test("a live reply thinks, uses its running tool, then writes", () => {
  assert.equal(replyState(reply({})), "thinking");
  assert.equal(replyState(reply({ tools: [tool("web_search", "running")] })), "searching");
  assert.equal(replyState(reply({ text: "Hi", tools: [tool("web_search", "completed")] })), "writing");
  assert.equal(replyState(reply({ tools: [tool("sandbox_exec", "waiting")] })), "waiting");
  assert.equal(replyState(reply({ error: "boom" })), "error");
});

test("offline and approvals outrank running work", () => {
  const busy = { ...quiet, replies: [reply({ text: "Hi" })] };
  assert.equal(buddyState(busy), "writing");
  assert.equal(buddyState({ ...busy, needs: 1 }), "waiting");
  assert.equal(buddyState({ ...busy, needs: 1, offline: true }), "offline");
});

test("finished replies are ignored and the queue alone means thinking", () => {
  assert.equal(buddyState({ ...quiet, replies: [reply({ text: "Hi", done: true })] }), "idle");
  assert.equal(buddyState({ ...quiet, inFlight: 1 }), "thinking");
  assert.equal(buddyState({ ...quiet, failed: true }), "error");
  assert.equal(buddyState(quiet), "idle");
});

test("a line names the buddy", () => {
  assert.equal(buddyLine("idle", "Dash"), "Dash is hanging out. Say hi whenever!");
  assert.equal(buddyLine("error", "Dash"), "Oops. Dash needs a minute.");
});
