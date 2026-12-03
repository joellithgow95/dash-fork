export type Role = "user" | "assistant";

export type Decision = "allow" | "allow_always" | "deny";

export type ChatMode = "manual" | "fast_forward" | "auto" | "plan" | "dangerously_skip";

export interface Config {
  allow_skip?: boolean;
  nango: boolean;
  nango_host?: string;
  nango_connect_url?: string;
}

export interface Choice {
  danger?: boolean;
  hint?: string;
  id: string;
  label: string;
}

export interface ModelOption {
  id: string;
  label: string;
}

export type ConversationOrigin = "chat" | "dream" | "workflow" | "review" | "routine";

export type ThreadStatus = "open" | "resolved";
export type ThreadState = "idle" | "needs_you" | "resolved" | "unread" | "working";
export type ResolvedBy = "agent" | "idle" | "run" | "tasks" | "user";
export type TaskStatus = "done" | "dropped" | "in_progress" | "pending";

export interface TaskProgress {
  done: number;
  total: number;
}

export interface ThreadTask {
  fixed: boolean;
  id: number;
  position: number;
  status: TaskStatus;
  title: string;
}

export interface Conversation {
  id: string;
  job_id?: string | null;
  mode?: ChatMode;
  model?: string | null;
  origin?: ConversationOrigin;
  workflow_id?: number | null;
  resolved_by?: ResolvedBy | null;
  resolved_note?: string | null;
  routine_id?: number | null;
  state?: ThreadState;
  status?: ThreadStatus;
  tasks?: TaskProgress;
  title: string;
  updated_at: string;
}

export type ArtifactKind =
  | "markdown"
  | "html"
  | "svg"
  | "code"
  | "csv"
  | "json"
  | "image"
  | "pdf"
  | "file";

export interface ArtifactSummary {
  conversation_id: string | null;
  created_at: string;
  current_version: number;
  hub: string;
  id: string;
  kind: ArtifactKind;
  language: string | null;
  path: string;
  title: string;
  updated_at: string;
}

export interface ArtifactVersionMeta {
  conversation_id: string | null;
  created_at: string;
  message_id: number | null;
  rev: string;
  status: "added" | "modified" | "deleted";
  summary: string;
  version: number;
}

export interface ArtifactVersionOut extends ArtifactVersionMeta {
  content: string;
  content_type: string;
  is_binary: boolean;
  size: number;
}

export interface ArtifactDetail extends ArtifactSummary {
  content: string;
  content_type: string;
  is_binary: boolean;
  rev: string;
  size: number;
  summary: string;
  version: number;
  versions: ArtifactVersionMeta[];
}

export interface HubInfo {
  remote?: boolean;
  builtin: boolean;
  name: string;
  summary: string;
}

export interface FileTreeEntry {
  lfs?: boolean;
  content_type: string | null;
  path: string;
  size: number;
  type: "file" | "dir" | "symlink";
}

export interface FileTreeResponse {
  entries: FileTreeEntry[];
  hub: string;
  path: string;
  rev: string;
  truncated: boolean;
}

export interface FileLogEntry {
  conversation_id: string | null;
  message_id: number | null;
  rev: string;
  status: "added" | "modified" | "deleted";
  summary: string;
  time: string;
  version: number;
}

export interface FileDiffResponse {
  diff: string;
  from: string;
  path: string;
  to: string;
}

export type StreamEvent =
  | { kind: "delta"; text: string }
  | { kind: "reasoning"; text: string }
  | { kind: "tool"; tool: string; toolCallId?: string; label?: string; status?: string; emoji?: string }
  | { kind: "approval"; item_id: number; tool: string; label: string; toolCallId: string; conversation_id?: string }
  | { kind: "artifact"; id: string; title: string; artifact_kind: ArtifactKind; version: number; action: "created" | "updated" }
  | { kind: "status"; message?: string }
  | { kind: "memories"; items: string[] }
  | { kind: "done"; awaiting?: number[]; message_id?: number }
  | { kind: "error"; message?: string }
  | { kind: "ping" };

export interface StoredMessage {
  id: number;
  role: Role;
  content: string;
  events: StreamEvent[];
}

export interface InboxItem {
  id: number;
  kind: "approval" | "message";
  status: string;
  title: string;
  body: string;
  data: {
    artifact_id?: string;
    artifact_kind?: ArtifactKind;
    artifact_title?: string;
    sources?: string[];
    tool?: string;
    label?: string;
  };
  conversation_id: string | null;
  resolution: { decision?: Decision } | null;
  created_at: string | null;
  resolved_at: string | null;
}

export interface ToolRule {
  id: number;
  tool: string;
  args: Record<string, unknown>;
  created_at: string | null;
}

export interface ResolveResult {
  resolution?: { decision?: Decision };
  job_id?: string;
}

export interface QueueStatus {
  waiting: number;
  in_flight: number;
  workers: number;
}

export interface WikiSummary {
  chars: number;
  name: string;
  title: string;
  updated_at: string;
}

export interface WikiPage extends WikiSummary {
  content: string;
}

export interface Memory {
  id: number;
  content: string;
  source: string | null;
  created_at: string | null;
  distance?: number | null;
}

export interface Connection {
  provider: string;
  provider_config_key: string;
  connection_id: string;
  created?: string;
}

export interface GitHubInstallation {
  account: string;
}

export interface GitHubApp {
  id: number;
  name: string;
  owner: string;
  app_id: number;
  html_url: string;
  installations: GitHubInstallation[];
}

export type SourceOrigin = "config" | "stored";

export interface DataSource {
  id: number | null;
  key?: string | null;
  kind: string;
  origin?: SourceOrigin;
  target: string;
  every_minutes: number | null;
  enabled: boolean;
  checked_at: string | null;
}

export type LiveKind = "chat" | "update" | "resume" | string;

export interface LiveEntry {
  id: number;
  kind: LiveKind;
  data: Record<string, string>;
  created_at: string | null;
}

export type MountKind = "hub" | "repo";
export type MountMode = "ro" | "rw";

export interface Selection {
  kind: MountKind;
  name: string;
  mode: MountMode;
}

export interface CatalogHub {
  name: string;
  summary: string;
  repos: string[];
}

export interface CatalogRepo {
  source: string;
  ref: string;
  summary: string;
}

export interface Catalog {
  hubs: CatalogHub[];
  repos: CatalogRepo[];
}

export type RoutineMode = "manual" | "fast_forward" | "auto";
export type RoutineOwner = "user" | "agent";

export interface Routine {
  id: number;
  name: string;
  prompt: string;
  cron: string | null;
  run_at: string | null;
  timezone: string;
  owner: RoutineOwner;
  mode: RoutineMode;
  enabled: boolean;
  labels: Record<string, unknown>;
  next_run_at: string | null;
  last_run_at: string | null;
  expires_at: string | null;
  expired: boolean;
  created_at: string;
  workflow_id: number | null;
}

export type StepKind = "agent" | "script";

export interface WorkflowStep {
  commit?: string | null;
  detail: string;
  hub?: string | null;
  kind?: StepKind;
  path?: string | null;
  title: string;
}

export interface WorkflowMount {
  kind: "hub" | "repo";
  mode: "ro" | "rw";
  name: string;
}

export type TriggerKind = "github" | "schedule";

export interface WorkflowTrigger {
  cron: string | null;
  enabled: boolean;
  expires_at: string | null;
  id: number;
  kind: TriggerKind;
  next_run_at: string | null;
  owner: RoutineOwner;
  run_at: string | null;
  timezone: string;
}

export interface Workflow {
  builtin: string | null;
  created_at: string | null;
  id: number;
  instructions: string;
  labels: Record<string, unknown>;
  last_run_at: string | null;
  mode: RoutineMode;
  model: string | null;
  mounts: WorkflowMount[];
  name: string;
  owner: RoutineOwner;
  steps: WorkflowStep[];
  triggers: WorkflowTrigger[];
  updated_at: string | null;
}

export type BuiltinId = "scrape" | "dream";

export interface Builtin {
  id: BuiltinId;
  name: string;
  description: string;
  schedule: string;
  last_run: string | null;
  next_run: string | null;
  kind: "builtin";
}

export interface RoutineList {
  routines: Routine[];
  builtin: Builtin[];
}

