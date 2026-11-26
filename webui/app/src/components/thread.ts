import { css, html, LitElement, nothing } from "lit";
import { customElement, query, state } from "lit/decorators.js";
import { unsafeHTML } from "lit/directives/unsafe-html.js";

import { KIND_LABELS } from "../artifacts.ts";
import { icon } from "../icons.ts";
import { renderMarkdown } from "../markdown.ts";
import { modeChoices } from "../modes.ts";
import { modelChoices } from "../models.ts";
import { originOf } from "../origins.ts";
import { ORIGIN_LABELS } from "../origins.ts";
import { CHAT_PANEL, registerPanel } from "../panels.ts";
import type { ApprovalRow, ArtifactRow, ToolRow } from "../reply.ts";
import { type ChatMessage, store, StoreController } from "../store.ts";
import { base, controls, markdown } from "../styles.ts";
import { progressShare, STATE_LABELS } from "../thread-state.ts";
import type { ChatMode, ResolvedBy, ThreadTask } from "../types.ts";
import "./composer.ts";

const NEAR_BOTTOM = 80;
const RESOLVERS: Record<ResolvedBy, string> = {
  agent: "dash resolved this thread",
  idle: "Resolved after a week with no activity",
  run: "This run finished",
  tasks: "Every task is done",
  user: "You resolved this thread",
};
const TASK_MARKS: Record<ThreadTask["status"], string> = {
  done: "✓",
  dropped: "–",
  in_progress: "◐",
  pending: "○",
};

@customElement("dash-thread")
export class Thread extends LitElement {
  constructor() {
    super();
    new StoreController(this);
    this.addEventListener("keydown", (event) => this.escape(event));
  }

  private escape(event: KeyboardEvent): void {
    if (event.key !== "Escape" || !this.menu) return;
    this.menu = false;
    event.preventDefault();
  }

  @state() private confirming = false;
  @state() private menu = false;
  @query(".scroll") private scroller?: HTMLElement;
  private stick = true;
  private shown: string | null = null;

  private onScroll(): void {
    const scroller = this.scroller;
    if (!scroller) return;
    this.stick = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < NEAR_BOTTOM;
  }

  protected updated(): void {
    if (this.shown !== store.paneId) {
      this.shown = store.paneId;
      this.stick = true;
      this.confirming = false;
      this.menu = false;
    }
    if (this.stick && this.scroller) this.scroller.scrollTop = this.scroller.scrollHeight;
  }

  private tool(row: ToolRow, approvals: ApprovalRow[]) {
    const label = row.label && row.label !== row.tool ? `: ${row.label}` : "";
    const gate = approvals.find((approval) => approval.toolCallId === row.id);
    const answered = row.status === "waiting" && gate && store.approvalState(gate.itemId) !== "open";
    return html`<div class="trace ${answered ? "completed" : row.status}">
      <span class="l">${row.emoji} ${row.tool}${label}</span>
    </div>`;
  }

  private approval(row: ApprovalRow) {
    const state = store.approvalState(row.itemId);
    if (state !== "open") {
      const text = state === "expired" ? "Expired" : state === "deny" ? "Denied" : "Allowed";
      return html`<div class="ask done">
        <div class="fine">Run ${row.tool}: ${row.label} · ${text}</div>
      </div>`;
    }
    const decide = (decision: "allow" | "allow_always" | "deny") =>
      void store.answer(row.itemId, decision, row.conversationId ?? store.paneId);
    return html`<div class="ask">
      <div class="t">Run ${row.tool}?</div>
      <div class="cmd">${row.label}</div>
      <div class="actions">
        <button class="btn primary" @click=${() => decide("allow")}>Allow</button>
        <button class="btn" @click=${() => decide("allow_always")}>Always allow</button>
        <button class="btn danger" @click=${() => decide("deny")}>Deny</button>
      </div>
    </div>`;
  }

  private artifactCard(row: ArtifactRow) {
    const active = store.view === "artifacts" && store.itemId === row.id;
    return html`<button
      type="button"
      class="artifact-card ${active ? "on" : ""}"
      @click=${() => store.openArtifact(row.id)}
    >
      <span class="artifact-icon">${icon("doc", 17)}</span>
      <span class="artifact-meta">
        <span class="artifact-title">${row.title}</span>
        <span class="artifact-sub">${KIND_LABELS[row.kind]} · v${row.version} · ${row.action}</span>
      </span>
      <span class="artifact-open">Open</span>
    </button>`;
  }

  private userMessage(message: ChatMessage) {
    const id = store.paneId;
    const conversation = store.conversations.find((item) => item.id === id);
    if (conversation && originOf(conversation) !== "chat") {
      return html`<div class="bubble prompt md">${unsafeHTML(renderMarkdown(message.text))}</div>`;
    }
    return html`<div class="bubble user">${message.text}</div>`;
  }

  private message(message: ChatMessage) {
    if (message.role === "user") return this.userMessage(message);
    const reply = message.reply;
    if (!reply) {
      return message.text
        ? html`<div class="bubble assistant md">${unsafeHTML(renderMarkdown(message.text))}</div>`
        : nothing;
    }
    const busy = !reply.done && !reply.text && !reply.tools.length && !reply.thinking;
    return html`
      ${reply.recalled.length
        ? html`<details class="recalled">
            <summary>
              Recalled ${reply.recalled.length} ${reply.recalled.length === 1 ? "memory" : "memories"}
            </summary>
            <ul>
              ${reply.recalled.map(
                (memory) => html`<li>
                  <button type="button" @click=${() => store.searchMemories(memory)}>${memory}</button>
                </li>`,
              )}
            </ul>
          </details>`
        : nothing}
      ${reply.thinking
        ? html`<details class="thinking" ?open=${!reply.done && !reply.text}>
            <summary>Thinking</summary>
            <div class="thinking-body">${reply.thinking}</div>
          </details>`
        : nothing}
      ${reply.tools.map((row) => this.tool(row, reply.approvals))}
      ${reply.statuses.map((text) => html`<div class="recall">${text}</div>`)}
      ${reply.approvals.map((row) => this.approval(row))}
      ${reply.artifacts.map((row) => this.artifactCard(row))}
      ${reply.text
        ? html`<div class="bubble assistant md">${unsafeHTML(renderMarkdown(reply.text))}</div>`
        : nothing}
      ${busy
        ? html`<div class="trace"><span class="spin"></span><span class="l">Thinking</span></div>`
        : nothing}
      ${reply.error ? html`<div class="bubble assistant error">${reply.error}</div>` : nothing}
    `;
  }

  private origin(id: string) {
    const origin = store.originOf(id);
    if (origin === "chat") return nothing;
    return html`<span class="routine">${ORIGIN_LABELS[origin]}</span> · `;
  }

  private status(id: string): string {
    return STATE_LABELS[store.stateOf(id)];
  }

  private tasks(id: string) {
    const tasks = store.chat(id).tasks;
    if (!tasks.length) return nothing;
    const done = tasks.filter((task) => task.status === "done" || task.status === "dropped").length;
    const progress = { done, total: tasks.length };
    return html`<details class="tasks" ?open=${done < tasks.length}>
      <summary>
        <span>Tasks · ${done} of ${tasks.length}</span>
        <span class="bar"><i style="width: ${progressShare(progress)}%"></i></span>
      </summary>
      <ul>
        ${tasks.map(
          (task) => html`<li class=${task.status}>
            <span class="tick" aria-hidden="true">${TASK_MARKS[task.status]}</span>
            <span>${task.title}</span>
          </li>`,
        )}
      </ul>
    </details>`;
  }

  private resolvedBanner(id: string) {
    const conversation = store.conversations.find((item) => item.id === id);
    if (conversation?.status !== "resolved") return nothing;
    const why = conversation.resolved_by ? RESOLVERS[conversation.resolved_by] : "Resolved";
    const note = conversation.resolved_note ? `: ${conversation.resolved_note}` : ".";
    return html`<div class="plan quiet">
      <span>${why}${note} A new message reopens it.</span>
      <button class="btn" @click=${() => void store.setResolved(id, false)}>Reopen</button>
    </div>`;
  }

  private resolveItem(id: string) {
    const resolved = store.stateOf(id) === "resolved";
    return html`<button
      class="item"
      role="menuitem"
      @click=${() => {
        this.menu = false;
        void store.setResolved(id, !resolved);
      }}
    >
      ${icon("check", 15)}${resolved ? "Reopen thread" : "Resolve thread"}
    </button>`;
  }

  private confirmDelete(id: string): void {
    if (!this.confirming) {
      this.confirming = true;
      return;
    }
    this.confirming = false;
    this.menu = false;
    void store.deleteChat(id);
  }

  private planBanner(id: string) {
    if (store.modeOf(id) !== "plan") return nothing;
    return html`<div class="plan">
      <span>Plan mode: dash investigates and proposes. Nothing with side effects runs until you approve.</span>
      <button class="btn primary" @click=${() => void store.approvePlan(id)}>Approve plan</button>
    </div>`;
  }

  private toggleMenu(): void {
    this.menu = !this.menu;
    this.confirming = false;
  }

  render() {
    const id = store.paneId;
    if (!id) {
      return html`<div class="placeholder">
        <p>Open a thread to read it here, or start something new.</p>
      </div>`;
    }
    const chat = store.chat(id);
    return html`
      <header>
        <div class="grow">
          <div class="sub">
            ${this.origin(id)}
            ${this.status(id)}
          </div>
        </div>
        <div class="more">
          <button
            class="hbtn ${this.menu ? "on" : ""}"
            aria-haspopup="menu"
            aria-expanded=${this.menu}
            aria-label="More"
            @click=${() => this.toggleMenu()}
          >
            ${icon("more", 16)}
          </button>
          ${this.menu
            ? html`<div class="menu" role="menu">
                ${this.resolveItem(id)}
                <button
                  class="item ${this.confirming ? "danger" : ""}"
                  role="menuitem"
                  @click=${() => this.confirmDelete(id)}
                >
                  ${icon("trash", 15)}${this.confirming ? "Tap again to delete" : "Delete thread"}
                </button>
              </div>`
            : nothing}
        </div>
      </header>
      ${this.planBanner(id)}
      ${this.resolvedBanner(id)}
      ${this.tasks(id)}
      <div class="scroll" @scroll=${this.onScroll}>
        <div class="msgs">
          ${chat.missing
            ? html`<div class="fine">This conversation no longer exists.</div>`
            : chat.messages.map((message) => this.message(message))}
          ${chat.error && !chat.missing ? html`<div class="bubble assistant error">${chat.error}</div>` : nothing}
        </div>
      </div>
      <dash-composer
        placeholder=${store.aboutArtifact ? "Ask dash to update this artifact" : "Reply"}
        about-label=${store.aboutArtifact ? `${store.aboutArtifact.title} (v${store.aboutArtifact.version})` : ""}
        .hint=${false}
        ?running=${store.isRunning(id)}
        .modeChoices=${modeChoices(store.allowSkip)}
        modeValue=${store.modeOf(id)}
        .modelChoices=${modelChoices(store.models)}
        modelValue=${store.modelOf(id)}
        @dash-mode-change=${(event: CustomEvent<ChatMode>) => void store.setMode(id, event.detail)}
        @dash-model-change=${(event: CustomEvent<string>) => void store.setModel(id, event.detail)}
        @dash-send=${(event: CustomEvent<string>) => void store.send(event.detail, id)}
        @dash-stop=${() => void store.stop(id)}
        @dash-about-clear=${() => store.clearAboutArtifact()}
      ></dash-composer>
    `;
  }

  static styles = [
    base,
    controls,
    markdown,
    css`
      :host {
        display: flex;
        flex-direction: column;
        min-height: 0;
        height: 100%;
        background: var(--color-bg);
      }
      .placeholder {
        flex: 1;
        display: grid;
        place-items: center;
        padding: 24px;
        text-align: center;
        color: var(--color-text-muted);
      }
      header {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 14px 14px 12px 18px;
        border-bottom: 1px solid var(--color-line);
      }
      .grow {
        flex: 1;
        min-width: 0;
      }
      .routine {
        padding: 1px 7px;
        border-radius: var(--radius-pill);
        background: var(--color-surface);
        font-size: 12px;
      }
      .sub {
        font-size: var(--text-sm);
        color: var(--color-text-muted);
      }
      .hbtn {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        min-width: 38px;
        height: 38px;
        padding: 0 10px;
        justify-content: center;
        border: 0;
        border-radius: 10px;
        background: none;
        color: var(--color-text-muted);
        font-size: 13px;
        font-weight: 600;
      }
      .hbtn:hover,
      .hbtn.on {
        background: var(--color-surface);
        color: var(--color-text);
      }
      .hbtn.danger {
        background: var(--color-danger-soft);
        color: var(--color-danger);
      }
      .grow {
        position: relative;
      }
      .plan {
        display: flex;
        align-items: center;
        gap: 10px;
        margin: 8px 14px 0;
        padding: 8px 10px;
        border-radius: 10px;
        background: var(--color-accent-soft);
        color: var(--color-accent);
        font-size: 13px;
      }
      .plan span {
        flex: 1;
      }
      .plan.quiet {
        background: var(--color-surface);
        color: var(--color-text-muted);
      }
      .tasks {
        margin: 8px 14px 0;
        padding: 8px 10px;
        border-radius: 10px;
        box-shadow: 0 0 0 1px var(--color-line);
        font-size: 13px;
      }
      .tasks summary {
        display: flex;
        align-items: center;
        gap: 10px;
        cursor: pointer;
        font-weight: 600;
        color: var(--color-text-muted);
        list-style: none;
      }
      .tasks summary::-webkit-details-marker {
        display: none;
      }
      .bar {
        flex: 1;
        height: 4px;
        border-radius: 2px;
        background: var(--color-surface-strong);
        overflow: hidden;
      }
      .bar i {
        display: block;
        height: 100%;
        background: var(--color-accent);
        transition: width 0.3s ease;
      }
      .tasks ul {
        margin: 8px 0 0;
        padding: 0;
        list-style: none;
        max-height: 30vh;
        overflow-y: auto;
      }
      .tasks li {
        display: flex;
        gap: 8px;
        padding: 2px 0;
      }
      .tasks li.done,
      .tasks li.dropped {
        color: var(--color-text-muted);
      }
      .tasks li.dropped span:last-child {
        text-decoration: line-through;
      }
      .tasks li.in_progress {
        font-weight: 600;
      }
      .tick {
        width: 14px;
        flex: none;
        text-align: center;
      }
      .more {
        position: relative;
      }
      .menu {
        position: absolute;
        top: calc(100% + 4px);
        right: 0;
        z-index: 5;
        min-width: 190px;
        padding: 4px;
        border-radius: 12px;
        background: var(--color-bg);
        box-shadow:
          0 0 0 1px var(--color-line),
          0 12px 28px -8px rgba(0, 0, 0, 0.25);
      }
      .item {
        width: 100%;
        display: flex;
        align-items: center;
        gap: 8px;
        height: 38px;
        padding: 0 10px;
        border: 0;
        border-radius: 8px;
        background: none;
        color: var(--color-text);
        font: inherit;
        font-size: 14px;
        text-align: left;
      }
      .item:hover {
        background: var(--color-surface);
      }
      .item.danger {
        background: var(--color-danger-soft);
        color: var(--color-danger);
        font-weight: 600;
      }
      .scroll {
        flex: 1;
        min-height: 0;
        overflow-y: auto;
        overscroll-behavior: contain;
        padding: 16px 18px;
        scrollbar-width: thin;
      }
      .msgs {
        display: flex;
        flex-direction: column;
        gap: 10px;
      }
      .bubble {
        max-width: 92%;
        padding: 9px 13px;
        border-radius: 14px;
        overflow-wrap: anywhere;
        font-size: var(--text-md);
        line-height: 1.5;
      }
      .prompt {
        align-self: stretch;
        max-width: 100%;
        background: var(--color-surface);
        box-shadow: inset 0 0 0 1px var(--color-line);
      }
      .user {
        white-space: pre-wrap;
        align-self: flex-end;
        background: var(--color-accent);
        color: var(--color-accent-text);
        border-bottom-right-radius: 5px;
        white-space: pre-wrap;
      }
      .assistant {
        align-self: flex-start;
        box-shadow: inset 0 0 0 1px var(--color-line);
        border-bottom-left-radius: 5px;
      }
      .assistant.error {
        color: var(--color-danger);
        box-shadow: inset 0 0 0 1px var(--color-danger);
      }
      .trace {
        align-self: flex-start;
        display: flex;
        align-items: center;
        gap: 8px;
        max-width: 100%;
        padding: 6px 10px;
        border-radius: var(--radius-sm);
        background: var(--color-surface);
        font-family: var(--font-mono);
        font-size: 12px;
        color: var(--color-text-muted);
      }
      .trace .l {
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        min-width: 0;
      }
      .trace.waiting {
        color: var(--color-accent);
        background: var(--color-accent-soft);
      }
      .trace.error,
      .trace.denied {
        color: var(--color-danger);
        background: var(--color-danger-soft);
      }
      .recalled {
        font-size: var(--text-sm);
        color: var(--color-text-muted);
        padding-left: 2px;
      }
      .recalled summary {
        cursor: pointer;
      }
      .recalled ul {
        margin: 6px 0 0;
        padding: 0;
        list-style: none;
        display: grid;
        gap: 4px;
      }
      .recalled li button {
        width: 100%;
        padding: 8px 10px;
        border: 0;
        border-radius: var(--radius-sm, 8px);
        text-align: left;
        background: var(--color-surface);
        color: var(--color-text);
        font: inherit;
        line-height: 1.4;
      }
      .recall {
        font-size: var(--text-sm);
        color: var(--color-text-muted);
        padding-left: 2px;
      }
      .thinking {
        align-self: flex-start;
        max-width: 100%;
        font-size: 13px;
        color: var(--color-text-muted);
      }
      .thinking summary {
        cursor: pointer;
      }
      .thinking-body {
        margin-top: 4px;
        padding-left: 10px;
        border-left: 2px solid var(--color-line);
        white-space: pre-wrap;
        overflow-wrap: anywhere;
      }
      .ask {
        align-self: stretch;
        display: flex;
        flex-direction: column;
        gap: 10px;
        padding: 12px;
        border-radius: var(--radius-md);
        box-shadow: inset 0 0 0 1.5px var(--color-accent);
      }
      .ask.done {
        box-shadow: inset 0 0 0 1px var(--color-line);
      }
      .ask .t {
        font-weight: 600;
      }
      .cmd {
        font-family: var(--font-mono);
        font-size: var(--text-sm);
        padding: 9px 11px;
        border-radius: var(--radius-sm);
        background: var(--color-surface);
        white-space: pre-wrap;
        overflow-wrap: anywhere;
      }
      .actions {
        display: flex;
        gap: var(--space-2);
        flex-wrap: wrap;
      }
      .artifact-card {
        align-self: stretch;
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 10px 12px;
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        background: var(--color-surface);
        text-align: left;
      }
      .artifact-card:hover {
        background: var(--color-surface-strong);
      }
      .artifact-card.on {
        border-color: var(--color-accent);
        background: var(--color-accent-soft);
      }
      .artifact-icon {
        width: 32px;
        height: 32px;
        border-radius: 8px;
        display: grid;
        place-items: center;
        flex: none;
        background: var(--color-bg);
        color: var(--color-accent);
      }
      .artifact-meta {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
        gap: 2px;
      }
      .artifact-title {
        font-weight: 600;
        font-size: 14px;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .artifact-sub {
        font-size: 12px;
        color: var(--color-text-muted);
      }
      .artifact-open {
        font-size: 12.5px;
        font-weight: 600;
        color: var(--color-accent);
        flex: none;
      }
      dash-composer {
        --composer-pad: 10px 18px max(16px, var(--safe-bottom));
        --composer-max: none;
      }
      @media (max-width: 599px) {
        header {
          padding-left: 16px;
        }
        .scroll {
          padding: 14px 16px;
        }
        dash-composer {
          --composer-pad: 8px 12px max(12px, var(--safe-bottom));
        }
      }
    `,
  ];
}

registerPanel({
  defaultVisible: true,
  icon: "chat",
  id: CHAT_PANEL,
  keepAlive: true,
  label: "Chat",
  pip: (current) => current.chatStatus,
  render: () => html`<dash-thread></dash-thread>`,
  title: (current) => (current.paneId ? current.title(current.paneId) : "Chat"),
});
