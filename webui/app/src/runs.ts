import { newestFirst, originOf } from "./origins.ts";
import type { Conversation, InboxItem } from "./types.ts";

export type RunStatus = "idle" | "running" | "waiting";

export function dreamRuns(conversations: Conversation[]): Conversation[] {
  return newestFirst(conversations.filter((conversation) => originOf(conversation) === "dream"));
}

export function awaitingApproval(inbox: InboxItem[], conversationId: string): boolean {
  return inbox.some((item) => item.conversation_id === conversationId && item.kind === "approval");
}

export function runStatus(running: boolean, waiting: boolean): RunStatus {
  if (waiting) return "waiting";
  return running ? "running" : "idle";
}
