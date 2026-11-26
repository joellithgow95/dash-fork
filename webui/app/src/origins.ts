import type { Conversation, ConversationOrigin } from "./types.ts";

export const SIDEBAR_THREADS = 8;
export const LIST_CAP = 50;

// A workflow run is started by a schedule ("routine") or by hand ("workflow"); one filter shows both.
export type ThreadFilter = "all" | Exclude<ConversationOrigin, "routine">;

export const THREAD_FILTERS: { id: ThreadFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "chat", label: "Chats" },
  { id: "workflow", label: "Workflow runs" },
  { id: "dream", label: "Dreams" },
  { id: "review", label: "Reviews" },
];

export const ORIGIN_LABELS: Record<ConversationOrigin, string> = {
  chat: "Chat",
  dream: "Dream",
  review: "Review",
  routine: "Scheduled run",
  workflow: "Workflow run",
};

export function originOf(conversation: Conversation): ConversationOrigin {
  if (conversation.origin) return conversation.origin;
  return conversation.routine_id == null ? "chat" : "routine";
}

/** The thread filter a conversation of the given origin shows under. */
export function filterOf(origin: ConversationOrigin): ThreadFilter {
  return origin === "routine" ? "workflow" : origin;
}

export function newestFirst(conversations: Conversation[]): Conversation[] {
  return [...conversations].sort(
    (a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime(),
  );
}

export function ownChats(conversations: Conversation[], limit: number): Conversation[] {
  return newestFirst(conversations)
    .filter((conversation) => originOf(conversation) === "chat")
    .slice(0, limit);
}

export function filterThreads(
  conversations: Conversation[],
  filter: ThreadFilter,
  query: string,
): Conversation[] {
  const needle = query.trim().toLowerCase();
  return newestFirst(conversations).filter(
    (conversation) =>
      (filter === "all" || filterOf(originOf(conversation)) === filter) &&
      conversation.title.toLowerCase().includes(needle),
  );
}

export function isCapped(conversations: Conversation[]): boolean {
  return conversations.length >= LIST_CAP;
}
