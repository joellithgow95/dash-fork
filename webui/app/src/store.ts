import type { ReactiveController, ReactiveControllerHost } from "lit";

import { api, ApiError, describe } from "./api.ts";
import { artifactContextPrefix } from "./artifacts.ts";
import { buddyState, type BuddyState } from "./buddy.ts";
import { type BuddySkin, restoreSkin } from "./skin.ts";
import { Collection } from "./collection.ts";
import { DEFAULT_MODE } from "./modes.ts";
import { activeModel, DEFAULT_MODEL } from "./models.ts";
import { originOf } from "./origins.ts";
import { CHAT_PANEL, MEMORIES_PANEL, registeredPanels, sectionPanel } from "./panels.ts";
import { runningJobs } from "./pulse.ts";
import { becomesFish, type Critter, DIZZY_MS, IDLE_BACK_MS, NO_POKES, nextRun, ohFor, ohStage, type PokeRun } from "./poke.ts";
import { dragRail, railColumn, type RailSize, restoreRail } from "./rail-size.ts";
import { applyEvent, emptyReply, replyFromEvents, type Reply } from "./reply.ts";
import { awaitingApproval, runStatus, type RunStatus } from "./runs.ts";
import { isBuiltin, OLD_ROUTINES_PATH, SOURCES_JOB } from "./workflows.ts";
import { resumeLists, type ResumeLists, TASK_TOOLS, threadState } from "./thread-state.ts";
import {
  closeTool,
  EMPTY_STRIP,
  moveTool,
  openTool,
  reorderTool,
  restoreTools,
  setToolHidden,
  toggleTool,
  type ToolStrip,
} from "./strip-state.ts";
import type {
  ArtifactKind,
  ArtifactSummary,
  Builtin,
  Catalog,
  ChatMode,
  Config,
  Conversation,
  ConversationOrigin,
  DataSource,
  Decision,
  InboxItem,
  Memory,
  ModelOption,
  QueueStatus,
  Workflow,
  Routine,
  RoutineList,
  ResolveResult,
  Role,
  Selection,
  StoredMessage,
  StreamEvent,
  TaskProgress,
  ThreadState,
  ThreadTask,
  ToolRule,
} from "./types.ts";

export const VIEWS = [
  "inbox",
  "timeline",
  "memories",
  "apps",
  "sources",
  "rules",
  "wiki",
  "artifacts",
  "files",
  "workflows",
  "threads",
] as const;
export type View = (typeof VIEWS)[number];
export type Theme = "auto" | "light" | "dark";
export type ApprovalState = "open" | "allow" | "allow_always" | "deny" | "expired";

const JOBS_KEY = "jobs";
const THEME_KEY = "dash-theme";
const SKIN_KEY = "dash-buddy-skin";
const MEMORY_QUERY_CHARS = 60;
const PANE_KEY = "dash-pane-width";
const TOOLS_KEY = "dash-tools";
const RAIL_KEY = "dash-rail";
const DRAWER_INLINE_QUERY = "(min-width: 1200px)";
const WIDE_QUERY = "(min-width: 800px)";
export const STRIP_WIDTH = 48;
export const PANE_DEFAULT = 440;
export const PANE_MIN = 320;
const PANE_MAX = 760;
const PANE_SHARE = 0.6;
const LIVE_PREFIX = "live-";
const QUEUE_POLL_MS = 5000;
const INBOX_POLL_MS = 15000;

export interface ChatMessage {
  key: string;
  role: Role;
  text: string;
  reply: Reply | null;
}

export interface Chat {
  messages: ChatMessage[];
  loaded: boolean;
  missing: boolean;
  jobId: string | null;
  error: string | null;
  mounts: Selection[];
  tasks: ThreadTask[];
}

export interface DeckGroup {
  key: string;
  chatId: string | null;
  title: string;
  running: boolean;
  needs: boolean;
  items: InboxItem[];
}

function readJson<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    return;
  }
}

function pendingJobs(): Record<string, string> {
  return readJson<Record<string, string>>(JOBS_KEY, {});
}

function setPendingJob(conversation: string, job: string): void {
  writeStorage(JOBS_KEY, JSON.stringify({ ...pendingJobs(), [conversation]: job }));
}

function clearPendingJob(conversation: string): void {
  const { [conversation]: _dropped, ...rest } = pendingJobs();
  writeStorage(JOBS_KEY, JSON.stringify(rest));
}

function fromStored(stored: StoredMessage[]): ChatMessage[] {
  return stored.map((message) => ({
    key: `m${message.id}`,
    role: message.role,
    text: message.content,
    reply:
      message.role === "assistant" && message.events?.length
        ? replyFromEvents(message.events, message.content)
        : null,
  }));
}

function emptyChat(): Chat {
  return { messages: [], loaded: false, missing: false, jobId: null, error: null, mounts: [], tasks: [] };
}

export class Store extends EventTarget {
  config: Config = { nango: false };
  view: View = "inbox";
  paneId: string | null = null;
  conversations: Conversation[] = [];
  models: ModelOption[] = [];
  draftMode: ChatMode = DEFAULT_MODE;
  draftModel = DEFAULT_MODEL;
  inbox: InboxItem[] = [];
  queue: QueueStatus | null = null;
  queueOffline = false;
  catalog: Catalog = { hubs: [], repos: [] };
  selectedId: number | null = null;
  about = true;
  railOpen = false;
  theme: Theme = "auto";
  skin: BuddySkin = restoreSkin(readJson<unknown>(SKIN_KEY, null));
  critter: Critter = "face";
  ohStage = 0;
  note = "";
  mountError = "";
  private deferred: number[] = [];
  private morphTimer = 0;
  private morphing = false;
  private ohTimer = 0;
  private idleTimer = 0;
  private pokes: PokeRun = NO_POKES;
  private chats = new Map<string, Chat>();
  private streams = new Map<string, EventSource>();
  private approvals = new Map<number, ApprovalState>();
  private finished = new Set<string>();
  private scheduled = false;

  constructor() {
    super();
    const saved = readJson<Theme>(THEME_KEY, "auto");
    this.theme = ["auto", "light", "dark"].includes(saved) ? saved : "auto";
    this.paneWidth = this.fit(readJson<number>(PANE_KEY, PANE_DEFAULT));
    this.rail = restoreRail(readJson<unknown>(RAIL_KEY, null));
    this.savedTools = readJson<unknown>(TOOLS_KEY, null);
  }

  tools: ToolStrip = EMPTY_STRIP;
  rail: RailSize;
  private savedTools: unknown;

  get drawerOpen(): boolean {
    return this.tools.active !== null;
  }

  get chatOpenId(): string | null {
    return this.tools.active === CHAT_PANEL ? this.paneId : null;
  }

  get chatStatus(): RunStatus {
    return this.paneId ? this.statusOf(this.paneId) : "idle";
  }

  get wide(): boolean {
    return window.matchMedia(WIDE_QUERY).matches;
  }

  get railCollapsed(): boolean {
    return this.rail.collapsed && this.wide;
  }

  get railWidth(): number {
    return railColumn({ ...this.rail, collapsed: this.railCollapsed });
  }

  private saveTools(tools: ToolStrip): void {
    this.tools = tools;
    writeStorage(TOOLS_KEY, JSON.stringify(tools));
  }

  private setTools(tools: ToolStrip): void {
    this.saveTools(tools);
    this.push();
    this.emit();
  }

  openTool(id: string): void {
    this.setTools(openTool(this.tools, id));
  }

  closeTool(): void {
    this.setTools(closeTool(this.tools));
  }

  toggleTool(id: string): void {
    this.setTools(toggleTool(this.tools, id));
  }

  setToolHidden(id: string, hidden: boolean): void {
    this.setTools(setToolHidden(this.tools, id, hidden));
  }

  reorderTool(id: string, to: number): void {
    this.setTools(reorderTool(this.tools, id, to));
  }

  moveTool(id: string, step: number): void {
    this.setTools(moveTool(this.tools, id, step));
  }

  private saveRail(rail: RailSize): void {
    this.rail = rail;
    writeStorage(RAIL_KEY, JSON.stringify(rail));
    this.emit();
  }

  toggleRail(): void {
    this.saveRail({ ...this.rail, collapsed: !this.rail.collapsed });
  }

  dragRail(x: number): void {
    const next = dragRail(x, this.rail.collapsed);
    if (next) this.saveRail(next);
  }

  resetRail(): void {
    this.saveRail(restoreRail(null));
  }

  private showChat(id: string | null): void {
    if (id) {
      this.paneId = id;
      this.saveTools(openTool(this.tools, CHAT_PANEL));
    } else if (this.tools.active === CHAT_PANEL) {
      this.saveTools(closeTool(this.tools));
    }
  }

  paneWidth = PANE_DEFAULT;

  private fit(width: number): number {
    const room = Math.max(PANE_MIN, Math.min(PANE_MAX, window.innerWidth * PANE_SHARE));
    return Math.round(Math.max(PANE_MIN, Math.min(room, Number.isFinite(width) ? width : PANE_DEFAULT)));
  }

  setPaneWidth(width: number): void {
    this.paneWidth = this.fit(width);
    writeStorage(PANE_KEY, JSON.stringify(this.paneWidth));
    this.emit();
  }

  emit(): void {
    if (this.scheduled) return;
    this.scheduled = true;
    requestAnimationFrame(() => {
      this.scheduled = false;
      this.dispatchEvent(new Event("change"));
    });
  }

  async boot(): Promise<void> {
    const panels = registeredPanels();
    const defaultHidden = panels.filter((panel) => !panel.defaultVisible).map((panel) => panel.id);
    this.saveTools(restoreTools(this.savedTools, panels.map((panel) => panel.id), defaultHidden));
    this.readLocation();
    await Promise.all([
      this.loadConfig(),
      this.loadModels(),
      this.loadConversations(),
      this.loadInbox(),
      this.loadQueue(),
      this.loadCatalog(),
      this.loadRoutines(),
      this.loadWorkflows(),
    ]);
    if (this.paneId) await this.loadChat(this.paneId);
    await this.resumePending();
    window.addEventListener("popstate", () => {
      this.readLocation();
      if (this.paneId) void this.loadChat(this.paneId);
      this.emit();
    });
    [WIDE_QUERY, DRAWER_INLINE_QUERY].forEach((query) =>
      window.matchMedia(query).addEventListener("change", () => this.emit()),
    );
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) this.refresh();
    });
    window.setInterval(() => void this.loadQueue(), QUEUE_POLL_MS);
    window.setInterval(() => {
      void this.loadInbox();
      void this.loadConversations();
    }, INBOX_POLL_MS);
    this.emit();
  }

  refresh(): void {
    void this.loadRoutines();
    void this.loadWorkflows();
    void this.loadInbox();
    void this.loadQueue();
    void this.loadConversations();
  }

  private async loadConfig(): Promise<void> {
    try {
      this.config = await api<Config>("/api/config");
    } catch {
      this.config = { nango: false };
    }
  }

  private async loadModels(): Promise<void> {
    try {
      this.models = await api<ModelOption[]>("/api/models");
    } catch {
      this.models = [];
    }
  }

  private async loadCatalog(): Promise<void> {
    try {
      this.catalog = await api<Catalog>("/api/workspace");
    } catch {
      this.catalog = { hubs: [], repos: [] };
    }
    this.emit();
  }

  async loadConversations(): Promise<void> {
    try {
      this.conversations = await api<Conversation[]>("/api/conversations");
    } catch (error) {
      this.note = describe(error);
    }
    this.emit();
  }

  async loadInbox(): Promise<void> {
    try {
      this.inbox = await api<InboxItem[]>("/api/inbox");
      this.deferred = this.deferred.filter((id) => this.inbox.some((item) => item.id === id));
      if (this.selectedId !== null && !this.inbox.some((item) => item.id === this.selectedId)) {
        this.selectedId = null;
      }
    } catch (error) {
      this.note = describe(error);
    }
    this.emit();
  }

  async loadQueue(): Promise<void> {
    try {
      this.queue = await api<QueueStatus>("/api/queue");
      this.queueOffline = false;
    } catch {
      this.queueOffline = true;
    }
    this.emit();
  }

  private readLocation(): void {
    const [, first = "", id = ""] = location.pathname.split("/");
    const params = new URLSearchParams(location.search);
    if (first === "c" && id) {
      this.view = "inbox";
      this.showChat(id);
      history.replaceState({}, "", this.url());
      return;
    }
    if (first === OLD_ROUTINES_PATH) {
      this.openRoutineLink(decodeURIComponent(id));
      this.showChat(params.get("c"));
      return;
    }
    this.view = (VIEWS as readonly string[]).includes(first) ? (first as View) : "inbox";
    this.itemId = this.hasItems(this.view) ? decodeURIComponent(id) : "";
    this.showChat(params.get("c"));
  }

  private hasItems(view: View): boolean {
    return view === "workflows" || view === "files" || sectionPanel(view) !== undefined;
  }

  private url(): string {
    const path = this.view === "inbox" ? "/" : `/${this.view}`;
    const target = this.itemId ? `${path}/${encodeURIComponent(this.itemId)}` : path;
    return this.chatOpenId ? `${target}?c=${encodeURIComponent(this.chatOpenId)}` : target;
  }

  private push(): void {
    if (this.url() !== location.pathname + location.search) history.pushState({}, "", this.url());
  }

  itemId = "";

  openItem(view: View, id: string): void {
    this.itemId = id;
    this.view = view;
    this.railOpen = false;
    if (!this.drawerInline) this.saveTools(closeTool(this.tools));
    this.push();
    this.emit();
  }

  private get drawerInline(): boolean {
    return window.matchMedia(DRAWER_INLINE_QUERY).matches;
  }

  memoryQuery = "";
  memories = new Collection<Memory>(
    () => `/api/memories?q=${encodeURIComponent(this.memoryQuery)}`,
    () => this.emit(),
  );
  artifactQuery = "";
  artifactKind: ArtifactKind | "" = "";
  artifactRevision = 0;
  aboutArtifact: { id: string; title: string; version: number } | null = null;
  artifacts = new Collection<ArtifactSummary>(() => {
    const params = new URLSearchParams();
    if (this.artifactQuery) params.set("q", this.artifactQuery);
    if (this.artifactKind) params.set("kind", this.artifactKind);
    const qs = params.toString();
    return qs ? `/api/artifacts?${qs}` : "/api/artifacts";
  }, () => this.emit());
  sources = new Collection<DataSource>(() => "/api/sources", () => this.emit());
  rules = new Collection<ToolRule>(() => "/api/inbox/rules", () => this.emit());

  routines: Routine[] = [];
  builtins: Builtin[] = [];
  routinesLoaded = false;
  routinesError = "";

  /** The built-in jobs Workflows lists: all but the sources job, which Sources shows. */
  get workflowBuiltins(): Builtin[] {
    return this.builtins.filter((builtin) => builtin.id !== SOURCES_JOB);
  }

  get sourcesJob(): Builtin | undefined {
    return this.builtins.find((builtin) => builtin.id === SOURCES_JOB);
  }

  // The id of a routine from an old /routines/<id> link, opened as its workflow once known.
  private routineLink: number | null = null;

  /** Open an old /routines link in Workflows: a built-in job directly, a routine as its workflow. */
  private openRoutineLink(id: string): void {
    this.view = "workflows";
    this.itemId = isBuiltin(id) ? id : "";
    this.routineLink = /^\d+$/.test(id) ? Number(id) : null;
    history.replaceState({}, "", this.url());
  }

  async loadRoutines(): Promise<void> {
    try {
      const list = await api<RoutineList>("/api/routines");
      this.routines = list.routines;
      this.builtins = list.builtin;
      this.routinesError = "";
    } catch (error) {
      this.routinesError = describe(error);
    }
    this.routinesLoaded = true;
    const linked = this.routines.find((routine) => routine.id === this.routineLink);
    this.routineLink = null;
    if (linked?.workflow_id != null && this.view === "workflows" && !this.itemId) {
      this.itemId = String(linked.workflow_id);
      history.replaceState({}, "", this.url());
    }
    this.emit();
  }

  workflows: Workflow[] = [];
  workflowsLoaded = false;
  workflowsError = "";

  async loadWorkflows(): Promise<void> {
    try {
      this.workflows = await api<Workflow[]>("/api/workflows");
      this.workflowsError = "";
    } catch (error) {
      this.workflowsError = describe(error);
    }
    this.workflowsLoaded = true;
    this.emit();
  }

  /** Start a run of the workflow now and open its thread. Throws if the API refuses. */
  async runWorkflow(id: number): Promise<void> {
    const started = await api<{ conversation_id: string }>(`/api/workflows/${id}/run`, { method: "POST" });
    await Promise.all([this.loadConversations(), this.loadWorkflows()]);
    this.openChat(started.conversation_id);
  }

  /** Switch every trigger of the workflow off, or back on. Throws if the API refuses one. */
  async pauseWorkflow(workflow: Workflow, paused: boolean): Promise<void> {
    for (const trigger of workflow.triggers.filter((item) => item.enabled === paused)) {
      await api(`/api/workflows/${workflow.id}/triggers/${trigger.id}`, { method: "PATCH", body: { enabled: !paused } });
    }
    await Promise.all([this.loadWorkflows(), this.loadRoutines()]);
  }

  setMemoryQuery(text: string): void {
    this.memoryQuery = text;
    void this.memories.load();
  }

  setArtifactFilter(query: string, kind: ArtifactKind | "" = this.artifactKind): void {
    this.artifactQuery = query;
    this.artifactKind = kind;
    void this.artifacts.load();
  }

  openArtifact(id: string): void {
    this.view = "artifacts";
    this.itemId = id;
    this.railOpen = false;
    if (!this.drawerInline && this.tools.active !== CHAT_PANEL) {
      this.saveTools(closeTool(this.tools));
    }
    this.push();
    this.emit();
  }

  async askAboutArtifact(artifact: {
    conversation_id: string | null;
    id: string;
    title: string;
    version: number;
  }): Promise<void> {
    this.aboutArtifact = { id: artifact.id, title: artifact.title, version: artifact.version };
    if (artifact.conversation_id) {
      this.openChat(artifact.conversation_id);
      return;
    }
    if (this.paneId) {
      this.openChat(this.paneId);
      return;
    }
    try {
      const created = await api<{ id: string; title: string }>("/api/conversations", {
        method: "POST",
      });
      this.conversations = [
        { id: created.id, mode: DEFAULT_MODE, title: created.title, updated_at: new Date().toISOString() },
        ...this.conversations,
      ];
      this.chat(created.id).loaded = true;
      this.openChat(created.id);
      await this.applyDraft(created.id);
    } catch (error) {
      this.note = describe(error);
      this.emit();
    }
  }

  clearAboutArtifact(): void {
    this.aboutArtifact = null;
    this.emit();
  }

  searchMemories(text: string): void {
    this.setMemoryQuery(text.slice(0, MEMORY_QUERY_CHARS));
    this.openTool(MEMORIES_PANEL);
  }

  openSection(view: View): void {
    if (view === "memories" && this.memoryQuery) this.setMemoryQuery("");
    this.go(view);
  }

  go(view: View): void {
    this.view = view;
    this.itemId = "";
    this.railOpen = false;
    this.note = "";
    this.push();
    this.emit();
  }

  openChat(id: string): void {
    this.paneId = id;
    this.railOpen = false;
    this.saveTools(openTool(this.tools, CHAT_PANEL));
    this.push();
    void this.loadChat(id);
    void this.markRead(id);
    this.emit();
  }

  private replace(conversation: Conversation): void {
    this.conversations = this.conversations.map((item) => (item.id === conversation.id ? conversation : item));
  }

  async markRead(id: string): Promise<void> {
    const conversation = this.conversations.find((item) => item.id === id);
    if (conversation?.state !== "unread") return;
    this.replace({ ...conversation, state: "idle" });
    this.emit();
    try {
      await api(`/api/conversations/${id}/read`, { method: "POST" });
    } catch {
      return;
    }
  }

  async setResolved(id: string, resolved: boolean): Promise<void> {
    try {
      this.replace(
        await api<Conversation>(`/api/conversations/${id}/${resolved ? "resolve" : "reopen"}`, { method: "POST" }),
      );
      this.note = "";
    } catch (error) {
      this.note = describe(error);
    }
    this.emit();
  }

  async loadTasks(id: string): Promise<void> {
    try {
      this.chat(id).tasks = await api<ThreadTask[]>(`/api/conversations/${id}/tasks`);
      this.emit();
    } catch {
      return;
    }
  }

  closePane(): void {
    this.paneId = null;
    this.setTools(closeTool(this.tools));
  }

  openRail(): void {
    this.railOpen = true;
    this.emit();
  }

  closeOverlays(): void {
    this.railOpen = false;
    if (this.drawerOpen) this.closeTool();
    else this.emit();
  }

  setTheme(theme: Theme): void {
    this.theme = theme;
    writeStorage(THEME_KEY, JSON.stringify(theme));
    this.emit();
  }

  poke(): void {
    if (this.morphing) return;
    if (this.critter === "fish") return this.perch();
    this.pokes = nextRun(this.pokes, Date.now());
    this.ohStage = ohStage(this.pokes);
    window.clearTimeout(this.ohTimer);
    this.ohTimer = window.setTimeout(() => {
      this.ohStage = 0;
      this.emit();
    }, ohFor(this.ohStage));
    if (becomesFish(this.pokes)) this.morph();
    this.emit();
  }

  perch(): void {
    window.clearTimeout(this.idleTimer);
    window.clearTimeout(this.morphTimer);
    window.clearTimeout(this.ohTimer);
    this.morphing = false;
    this.ohStage = 0;
    this.critter = "face";
    this.pokes = NO_POKES;
    this.emit();
  }

  private morph(): void {
    this.morphing = true;
    this.pokes = NO_POKES;
    this.morphTimer = window.setTimeout(() => {
      this.morphing = false;
      this.ohStage = 0;
      this.critter = "fish";
      this.armIdle();
      this.emit();
    }, DIZZY_MS);
  }

  private armIdle(): void {
    window.clearTimeout(this.idleTimer);
    this.idleTimer = window.setTimeout(() => (this.buddy === "idle" ? this.perch() : this.armIdle()), IDLE_BACK_MS);
  }

  setSkin(skin: BuddySkin): void {
    this.skin = skin;
    writeStorage(SKIN_KEY, JSON.stringify(skin));
    this.emit();
  }

  get touchedToday(): number {
    const today = new Date().toDateString();
    return this.conversations.filter((conversation) => new Date(conversation.updated_at).toDateString() === today)
      .length;
  }

  chat(id: string): Chat {
    let chat = this.chats.get(id);
    if (!chat) {
      chat = emptyChat();
      this.chats.set(id, chat);
    }
    return chat;
  }

  modeOf(id: string): ChatMode {
    return this.conversations.find((conversation) => conversation.id === id)?.mode ?? DEFAULT_MODE;
  }

  modelOf(id: string): string {
    return activeModel(this.models, this.conversations.find((item) => item.id === id)?.model);
  }

  originOf(id: string): ConversationOrigin {
    const conversation = this.conversations.find((item) => item.id === id);
    return conversation ? originOf(conversation) : "chat";
  }

  statusOf(id: string): RunStatus {
    return runStatus(this.isWorking(id), awaitingApproval(this.inbox, id));
  }

  isWorking(id: string): boolean {
    return this.isRunning(id) || this.conversations.find((item) => item.id === id)?.state === "working";
  }

  stateOf(id: string): ThreadState {
    return threadState(
      this.conversations.find((item) => item.id === id),
      { running: this.isRunning(id), waiting: awaitingApproval(this.inbox, id) },
    );
  }

  progressOf(id: string | null): TaskProgress | undefined {
    return this.conversations.find((item) => item.id === id)?.tasks;
  }

  get resume(): ResumeLists {
    const shown = new Set(this.groups.flatMap((group) => (group.chatId ? [group.chatId] : [])));
    return resumeLists(this.conversations, (conversation) => this.stateOf(conversation.id), shown);
  }

  get allowSkip(): boolean {
    return this.config.allow_skip !== false;
  }

  async setMode(id: string, mode: ChatMode): Promise<void> {
    try {
      await api(`/api/conversations/${id}/mode`, { method: "PUT", body: { mode } });
      this.conversations = this.conversations.map((conversation) =>
        conversation.id === id ? { ...conversation, mode } : conversation,
      );
      this.note = "";
    } catch (error) {
      this.note = describe(error);
    }
    this.emit();
  }

  async setModel(id: string, model: string): Promise<void> {
    try {
      await api(`/api/conversations/${id}/model`, { method: "PUT", body: { model } });
      const stored = model === DEFAULT_MODEL ? null : model;
      this.conversations = this.conversations.map((conversation) =>
        conversation.id === id ? { ...conversation, model: stored } : conversation,
      );
      this.note = "";
    } catch (error) {
      this.note = describe(error);
    }
    this.emit();
  }

  async approvePlan(id: string): Promise<void> {
    try {
      await api(`/api/conversations/${id}/plan/approve`, { method: "POST" });
      this.conversations = this.conversations.map((conversation) =>
        conversation.id === id ? { ...conversation, mode: DEFAULT_MODE } : conversation,
      );
      this.note = "";
    } catch (error) {
      this.note = describe(error);
    }
    this.emit();
  }

  title(id: string | null): string {
    if (!id) return "From your sources";
    return this.conversations.find((conversation) => conversation.id === id)?.title ?? "Conversation";
  }

  isRunning(id: string): boolean {
    return this.chat(id).jobId !== null;
  }

  async loadChat(id: string): Promise<void> {
    const chat = this.chat(id);
    let stored: StoredMessage[];
    try {
      stored = await api<StoredMessage[]>(`/api/conversations/${id}/messages`);
    } catch (error) {
      chat.missing = error instanceof ApiError && error.status === 404;
      chat.error = describe(error);
      this.emit();
      return;
    }
    const live = chat.messages.filter((message) => message.key.startsWith(LIVE_PREFIX));
    chat.messages = [...fromStored(stored), ...(chat.jobId ? live : [])];
    chat.loaded = true;
    chat.missing = false;
    chat.error = null;
    this.emit();
    await this.resumeIfPending(id, stored.at(-1)?.role);
    this.followWorking(id);
    void this.loadMounts(id);
    void this.loadTasks(id);
  }

  private followWorking(id: string): void {
    const job = this.conversations.find((item) => item.id === id)?.job_id;
    if (job && !this.chat(id).jobId && !this.finished.has(job)) this.follow(id, job);
  }

  private async resumeIfPending(id: string, last: Role | undefined): Promise<void> {
    const job = pendingJobs()[id];
    if (!job || this.chat(id).jobId) return;
    if (last === "user") this.follow(id, job);
    else clearPendingJob(id);
  }

  private async resumePending(): Promise<void> {
    const ids = Object.keys(pendingJobs()).filter((id) => id !== this.paneId);
    await Promise.all(ids.map((id) => this.loadChat(id)));
  }

  async send(content: string, existing: string | null): Promise<void> {
    const tagged = this.aboutArtifact
      ? `${artifactContextPrefix(this.aboutArtifact.id, this.aboutArtifact.title, this.aboutArtifact.version)}\n\n${content}`
      : content;
    this.aboutArtifact = null;
    let id = existing;
    if (id === null) {
      try {
        const created = await api<{ id: string; title: string }>("/api/conversations", {
          method: "POST",
        });
        id = created.id;
        this.conversations = [
          { id, mode: DEFAULT_MODE, title: created.title, updated_at: new Date().toISOString() },
          ...this.conversations,
        ];
        this.chat(id).loaded = true;
        this.openChat(id);
        await this.applyDraft(id);
      } catch (error) {
        this.note = describe(error);
        this.emit();
        return;
      }
    }
    const chat = this.chat(id);
    chat.error = null;
    chat.messages = [
      ...chat.messages,
      { key: `u${Date.now()}`, role: "user", text: tagged, reply: null },
    ];
    this.emit();
    try {
      const { job_id } = await api<{ job_id: string }>(`/api/conversations/${id}/messages`, {
        method: "POST",
        body: { content: tagged },
      });
      this.follow(id, job_id);
      void this.loadConversations();
    } catch (error) {
      chat.error = describe(error);
      this.emit();
    }
  }

  private follow(id: string, job: string): void {
    this.streams.get(id)?.close();
    const chat = this.chat(id);
    const key = `${LIVE_PREFIX}${job}`;
    chat.jobId = job;
    chat.messages = [
      ...chat.messages.filter((message) => message.key !== key),
      { key, role: "assistant", text: "", reply: emptyReply() },
    ];
    setPendingJob(id, job);
    this.emit();

    const source = new EventSource(`/api/jobs/${job}/events`);
    this.streams.set(id, source);
    let opened = false;
    source.onopen = () => {
      if (opened) this.updateLive(id, key, () => emptyReply());
      opened = true;
    };
    source.onmessage = (message: MessageEvent<string>) => {
      const event = JSON.parse(message.data) as StreamEvent;
      if (event.kind === "ping") return;
      this.updateLive(id, key, (reply) => applyEvent(reply, event));
      if (event.kind === "tool" && event.status === "completed" && TASK_TOOLS.includes(event.tool)) {
        void this.loadTasks(id);
      }
      if (event.kind === "artifact") {
        this.artifactRevision += 1;
        void this.artifacts.load();
        if (this.wide && this.chatOpenId === id) {
          this.openArtifact(event.id);
        } else {
          this.emit();
        }
      }
      if (event.kind === "done" || event.kind === "error") {
        this.finished.add(job);
        this.finish(id, source, event.kind === "error");
      }
    };
  }

  private updateLive(id: string, key: string, change: (reply: Reply) => Reply): void {
    const chat = this.chat(id);
    chat.messages = chat.messages.map((message) => {
      if (message.key !== key || !message.reply) return message;
      const reply = change(message.reply);
      return { ...message, reply, text: reply.text };
    });
    this.emit();
  }

  private finish(id: string, source: EventSource, failed: boolean): void {
    source.close();
    if (this.streams.get(id) === source) this.streams.delete(id);
    const chat = this.chat(id);
    chat.jobId = null;
    clearPendingJob(id);
    this.emit();
    void this.loadInbox();
    void this.loadConversations().then(() => {
      if (this.chatOpenId === id && !document.hidden) void this.markRead(id);
    });
    if (!failed && !this.streams.has(id)) void this.loadChat(id);
  }

  async stop(id: string): Promise<void> {
    const job = this.chat(id).jobId;
    if (!job) return;
    try {
      await api(`/api/jobs/${job}/stop`, { method: "POST" });
    } catch (error) {
      this.chat(id).error = describe(error);
      this.emit();
    }
  }

  async deleteChat(id: string): Promise<void> {
    try {
      await api(`/api/conversations/${id}`, { method: "DELETE" });
    } catch (error) {
      this.note = describe(error);
      this.emit();
      return;
    }
    this.streams.get(id)?.close();
    this.streams.delete(id);
    this.chats.delete(id);
    clearPendingJob(id);
    if (this.paneId === id) this.closePane();
    await Promise.all([this.loadConversations(), this.loadInbox()]);
  }

  approvalState(itemId: number): ApprovalState {
    const known = this.approvals.get(itemId);
    if (known) return known;
    if (this.inbox.some((item) => item.id === itemId)) return "open";
    void this.fetchApproval(itemId);
    return "open";
  }

  private async fetchApproval(itemId: number): Promise<void> {
    if (this.approvals.has(itemId)) return;
    try {
      const item = await api<InboxItem>(`/api/inbox/${itemId}`);
      const state: ApprovalState =
        item.status === "open"
          ? "open"
          : item.status !== "resolved"
            ? "expired"
            : (item.resolution?.decision ?? "allow");
      if (state !== "open") this.approvals.set(itemId, state);
    } catch {
      return;
    }
    this.emit();
  }

  async answer(itemId: number, decision: Decision, conversation: string | null): Promise<void> {
    try {
      const result = await api<ResolveResult>(`/api/inbox/${itemId}/resolve`, {
        method: "POST",
        body: { decision },
      });
      this.approvals.set(itemId, result.resolution?.decision ?? decision);
      if (this.selectedId === itemId) this.selectNext(itemId);
      await this.loadInbox();
      if (result.job_id && !result.resolution && conversation) this.follow(conversation, result.job_id);
      this.note = decision === "deny" ? "Denied" : "Allowed";
    } catch (error) {
      this.note = describe(error);
    }
    this.emit();
  }

  async dismiss(itemId: number): Promise<void> {
    try {
      await api(`/api/inbox/${itemId}/dismiss`, { method: "POST" });
      if (this.selectedId === itemId) this.selectNext(itemId);
      this.note = "Marked read";
    } catch (error) {
      this.note = describe(error);
    }
    await this.loadInbox();
  }

  later(itemId: number): void {
    this.selectNext(itemId);
    this.deferred = [...this.deferred.filter((id) => id !== itemId), itemId];
    this.note = "Moved to the end of the inbox";
    this.emit();
  }

  get buddy(): BuddyState {
    const replies = [...this.chats.values()].flatMap((chat) =>
      chat.messages.flatMap((message) =>
        chat.jobId !== null && message.key === `${LIVE_PREFIX}${chat.jobId}` && message.reply
          ? [message.reply]
          : [],
      ),
    );
    return buddyState({
      failed: Boolean(this.paneId && this.chats.get(this.paneId)?.error),
      inFlight: this.queue?.in_flight ?? 0,
      needs: this.needCount,
      offline: this.queueOffline,
      replies,
    });
  }

  get running(): number {
    return runningJobs(this.queue, this.queueOffline);
  }

  get needCount(): number {
    return this.inbox.filter((item) => item.kind === "approval").length;
  }

  get groups(): DeckGroup[] {
    const byChat = new Map<string, DeckGroup>();
    const keyOf = (item: InboxItem) => item.conversation_id ?? "none";
    const order = (item: InboxItem) => {
      const placed = this.deferred.indexOf(item.id);
      return placed < 0 ? 0 : placed + 1;
    };
    const items = [...this.inbox].sort(
      (a, b) => Number(b.kind === "approval") - Number(a.kind === "approval") || order(a) - order(b),
    );
    items.forEach((item) => {
      const key = keyOf(item);
      const group = byChat.get(key) ?? {
        key,
        chatId: item.conversation_id,
        title: this.title(item.conversation_id),
        running: false,
        needs: false,
        items: [],
      };
      group.items.push(item);
      group.needs ||= item.kind === "approval";
      byChat.set(key, group);
    });
    this.conversations
      .filter((conversation) => this.isWorking(conversation.id))
      .forEach((conversation) => {
        const group = byChat.get(conversation.id) ?? {
          key: conversation.id,
          chatId: conversation.id,
          title: conversation.title,
          running: true,
          needs: false,
          items: [],
        };
        group.running = true;
        byChat.set(conversation.id, group);
      });
    const rank = (group: DeckGroup) =>
      group.needs ? (group.chatId ? 0 : 1) : group.running ? 2 : 3;
    return [...byChat.values()].sort((a, b) => rank(a) - rank(b));
  }

  get order(): number[] {
    return this.groups.flatMap((group) => group.items.map((item) => item.id));
  }

  get selected(): InboxItem | null {
    return this.inbox.find((item) => item.id === this.selectedId) ?? null;
  }

  select(id: number | null): void {
    this.selectedId = id;
    this.about = true;
    this.emit();
  }

  toggle(id: number): void {
    this.select(this.selectedId === id ? null : id);
  }

  move(step: number): void {
    const order = this.order;
    if (!order.length) return;
    const at = this.selectedId === null ? (step > 0 ? -1 : order.length) : order.indexOf(this.selectedId);
    this.select(order[Math.max(0, Math.min(order.length - 1, at + step))] ?? null);
  }

  private selectNext(itemId: number): void {
    const order = this.order;
    const at = order.indexOf(itemId);
    this.selectedId = order[at + 1] ?? order[at - 1] ?? null;
  }

  get talkTarget(): string | null {
    return (this.about ? this.selected?.conversation_id : null) ?? null;
  }

  get talkMode(): ChatMode {
    const target = this.talkTarget;
    return target ? this.modeOf(target) : this.draftMode;
  }

  get talkModel(): string {
    const target = this.talkTarget;
    return target ? this.modelOf(target) : activeModel(this.models, this.draftModel);
  }

  async pickTalkMode(mode: ChatMode): Promise<void> {
    const target = this.talkTarget;
    if (target) {
      await this.setMode(target, mode);
      return;
    }
    this.draftMode = mode;
    this.emit();
  }

  async pickTalkModel(model: string): Promise<void> {
    const target = this.talkTarget;
    if (target) {
      await this.setModel(target, model);
      return;
    }
    this.draftModel = model;
    this.emit();
  }

  async talk(content: string): Promise<void> {
    await this.send(content, this.talkTarget);
  }

  private async applyDraft(id: string): Promise<void> {
    if (this.draftMode !== DEFAULT_MODE) await this.setMode(id, this.draftMode);
    if (activeModel(this.models, this.draftModel) !== DEFAULT_MODEL) {
      await this.setModel(id, this.draftModel);
    }
  }

  async loadMounts(id: string): Promise<void> {
    if (this.catalog.hubs.length + this.catalog.repos.length === 0) return;
    try {
      const { mounts } = await api<{ mounts: Selection[] }>(`/api/conversations/${id}/workspace`);
      this.chat(id).mounts = mounts;
      this.emit();
    } catch {
      return;
    }
  }

  async setMounts(id: string, mounts: Selection[]): Promise<void> {
    try {
      await api(`/api/conversations/${id}/workspace`, { method: "PUT", body: { mounts } });
      this.chat(id).mounts = mounts;
      this.mountError = "";
    } catch (error) {
      this.mountError = describe(error);
    }
    this.emit();
  }
}

export const store = new Store();

export class StoreController implements ReactiveController {
  constructor(private readonly host: ReactiveControllerHost) {
    host.addController(this);
  }

  private readonly onChange = () => this.host.requestUpdate();

  hostConnected(): void {
    store.addEventListener("change", this.onChange);
  }

  hostDisconnected(): void {
    store.removeEventListener("change", this.onChange);
  }
}
