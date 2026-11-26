import type { Reply } from "./reply.ts";

export const BUDDY_STATES = [
  "idle",
  "thinking",
  "searching",
  "reading",
  "tool",
  "writing",
  "waiting",
  "done",
  "error",
  "offline",
] as const;

export type BuddyState = (typeof BUDDY_STATES)[number];

export const BUDDY_LABELS: Record<BuddyState, string> = {
  idle: "Idle",
  thinking: "Thinking",
  searching: "Searching",
  reading: "Reading",
  tool: "Using a tool",
  writing: "Writing",
  waiting: "Waiting for you",
  done: "Done",
  error: "Error",
  offline: "Offline",
};

export const BUDDY_LINES: Record<BuddyState, string> = {
  idle: "{name} is hanging out. Say hi whenever!",
  thinking: "{name} is thinking it over…",
  searching: "{name} is off looking for it.",
  reading: "{name} is reading up on it.",
  tool: "{name} is hard at work on it.",
  writing: "{name} is writing it up!",
  waiting: "{name} could use a hand from you.",
  done: "All done! {name} is pretty pleased.",
  error: "Oops. {name} needs a minute.",
  offline: "{name} is taking a nap.",
};

export function buddyLine(state: BuddyState, name: string): string {
  return BUDDY_LINES[state].replace("{name}", name);
}

export const BUDDY_WORKING: readonly BuddyState[] = ["thinking", "searching", "reading", "tool", "writing"];

const PRIORITY: readonly BuddyState[] = ["waiting", "writing", "tool", "searching", "reading", "thinking"];
const SEARCHES = /search|find|grep|query/i;
const READS = /read|fetch|open|recall|memor|wiki|list|get/i;

export interface BuddyInput {
  failed: boolean;
  inFlight: number;
  needs: number;
  offline: boolean;
  replies: Reply[];
}

export function toolState(tool: string): BuddyState {
  if (SEARCHES.test(tool)) return "searching";
  if (READS.test(tool)) return "reading";
  return "tool";
}

export function replyState(reply: Reply): BuddyState {
  if (reply.error) return "error";
  if (reply.tools.some((row) => row.status === "waiting")) return "waiting";
  const running = reply.tools.filter((row) => row.status === "running").at(-1);
  if (running) return toolState(running.tool);
  return reply.text ? "writing" : "thinking";
}

export function buddyState(input: BuddyInput): BuddyState {
  if (input.offline) return "offline";
  if (input.needs > 0) return "waiting";
  const states = input.replies.filter((reply) => !reply.done).map(replyState);
  const active = PRIORITY.find((state) => states.includes(state));
  if (active) return active;
  if (input.failed) return "error";
  return input.inFlight > 0 ? "thinking" : "idle";
}
