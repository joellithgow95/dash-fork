import { newestFirst } from "./origins.ts";
import type { Conversation, TaskProgress, ThreadState } from "./types.ts";

export const RECENT_THREADS = 5;
export const TASK_TOOLS = ["add_tasks", "update_task", "resolve_thread"];

export const STATE_LABELS: Record<ThreadState, string> = {
  idle: "Idle",
  needs_you: "Waiting on you",
  resolved: "Resolved",
  unread: "New reply",
  working: "Working",
};

export interface LocalState {
  running: boolean;
  waiting: boolean;
}

export interface ResumeLists {
  recent: Conversation[];
  unread: Conversation[];
}

export function threadState(conversation: Conversation | undefined, local: LocalState): ThreadState {
  if (conversation?.status === "resolved") return "resolved";
  if (local.waiting) return "needs_you";
  if (local.running) return "working";
  return conversation?.state ?? "idle";
}

export function resumeLists(
  conversations: Conversation[],
  stateOf: (conversation: Conversation) => ThreadState,
  shown: ReadonlySet<string>,
  cap: number = RECENT_THREADS,
): ResumeLists {
  const rest = newestFirst(conversations).filter((conversation) => !shown.has(conversation.id));
  return {
    recent: rest.filter((conversation) => stateOf(conversation) === "idle").slice(0, cap),
    unread: rest.filter((conversation) => stateOf(conversation) === "unread"),
  };
}

export function progressText(tasks: TaskProgress | undefined): string {
  return tasks && tasks.total > 0 ? `${tasks.done} of ${tasks.total}` : "";
}

export function progressShare(tasks: TaskProgress | undefined): number {
  return tasks && tasks.total > 0 ? Math.round((tasks.done / tasks.total) * 100) : 0;
}
