import type { ArtifactKind, StreamEvent } from "./types.ts";

export interface ToolRow {
  id: string;
  tool: string;
  label: string;
  status: string;
  emoji: string;
}

export interface ApprovalRow {
  itemId: number;
  tool: string;
  label: string;
  toolCallId: string;
  conversationId: string | null;
}

export interface ArtifactRow {
  action: "created" | "updated";
  id: string;
  kind: ArtifactKind;
  title: string;
  version: number;
}

export interface Reply {
  text: string;
  thinking: string;
  tools: ToolRow[];
  approvals: ApprovalRow[];
  artifacts: ArtifactRow[];
  statuses: string[];
  recalled: string[];
  error: string | null;
  done: boolean;
  awaiting: number[];
}

export const DEFAULT_EMOJI = "\u{1F527}";

export function emptyReply(): Reply {
  return {
    text: "",
    thinking: "",
    tools: [],
    approvals: [],
    artifacts: [],
    statuses: [],
    recalled: [],
    error: null,
    done: false,
    awaiting: [],
  };
}

function withTool(tools: ToolRow[], event: Extract<StreamEvent, { kind: "tool" }>): ToolRow[] {
  const id = event.toolCallId || `${event.tool}-${tools.length}`;
  const known = tools.find((row) => row.id === id);
  const row: ToolRow = {
    id,
    tool: event.tool,
    label: event.label || known?.label || event.tool,
    status: event.status || "running",
    emoji: event.emoji || known?.emoji || DEFAULT_EMOJI,
  };
  return known ? tools.map((existing) => (existing.id === id ? row : existing)) : [...tools, row];
}

function settled(tools: ToolRow[]): ToolRow[] {
  return tools.map((row) => (row.status === "running" ? { ...row, status: "completed" } : row));
}

export function applyEvent(reply: Reply, event: StreamEvent): Reply {
  switch (event.kind) {
    case "delta":
      return { ...reply, text: reply.text + event.text };
    case "reasoning":
      return { ...reply, thinking: reply.thinking + event.text };
    case "tool":
      return { ...reply, tools: withTool(reply.tools, event) };
    case "approval":
      return {
        ...reply,
        tools: reply.tools.map((row) =>
          row.id === event.toolCallId ? { ...row, status: "waiting" } : row,
        ),
        approvals: [
          ...reply.approvals,
          {
            itemId: event.item_id,
            tool: event.tool,
            label: event.label,
            toolCallId: event.toolCallId,
            conversationId: event.conversation_id ?? null,
          },
        ],
      };
    case "artifact": {
      const row: ArtifactRow = {
        action: event.action,
        id: event.id,
        kind: event.artifact_kind,
        title: event.title,
        version: event.version,
      };
      const existing = reply.artifacts.some((item) => item.id === row.id);
      return {
        ...reply,
        artifacts: existing
          ? reply.artifacts.map((item) => (item.id === row.id ? row : item))
          : [...reply.artifacts, row],
      };
    }
    case "status":
      return { ...reply, statuses: [...reply.statuses, event.message || JSON.stringify(event)] };
    case "memories":
      return { ...reply, recalled: event.items };
    case "done":
      return { ...reply, done: true, tools: settled(reply.tools), awaiting: event.awaiting ?? [] };
    case "error":
      return {
        ...reply,
        done: true,
        tools: settled(reply.tools),
        error: event.message || "Something went wrong.",
      };
    default:
      return reply;
  }
}

export function replyFromEvents(events: StreamEvent[], content: string): Reply {
  const built = events.reduce(applyEvent, emptyReply());
  const finished = applyEvent(built, { kind: "done", awaiting: built.awaiting });
  return { ...finished, text: content || finished.text };
}
