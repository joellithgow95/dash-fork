import { css, html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";

import { BUDDY_LABELS } from "../buddy.ts";
import { age, until } from "../format.ts";
import { icon, type IconName } from "../icons.ts";
import { NAV_GROUPS, type NavEntry, type NavGroup } from "../nav.ts";
import { ownChats, SIDEBAR_THREADS } from "../origins.ts";
import { dreamRuns, type RunStatus } from "../runs.ts";
import { store, StoreController, type Theme, type View } from "../store.ts";
import { base } from "../styles.ts";
import type { Builtin, Workflow } from "../types.ts";
import { byOwner, NEW_WORKFLOW, workflowQuiet, workflowRuns } from "../workflows.ts";
import "./buddy.ts";

const THEMES: [Theme, string][] = [
  ["auto", "Auto"],
  ["light", "Light"],
  ["dark", "Dark"],
];

@customElement("dash-rail")
export class Rail extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  protected updated(): void {
    this.toggleAttribute("collapsed", store.railCollapsed);
  }

  private isCurrent(view: View): boolean {
    return store.view === view && (view !== "workflows" || !store.itemId);
  }

  private nav(view: View, label: string, name: IconName, extra: unknown = nothing, open: () => void = () => store.go(view)) {
    const current = this.isCurrent(view);
    return html`<button
      class="nav ${current ? "on" : ""}"
      aria-current=${current ? "page" : "false"}
      @click=${open}
    >
      <span class="muted">${icon(name, 17)}</span><span class="grow">${label}</span>${extra}
    </button>`;
  }

  private group(group: NavGroup) {
    return html`<div class="sec">
      <div class="sec-h">${group.title}</div>
      ${group.entries.map((entry) => this.nav(entry.view, entry.label, entry.icon, nothing, () => store.openSection(entry.view)))}
    </div>`;
  }

  private queueText(): string {
    if (store.queueOffline) return "Queue offline";
    const queue = store.queue;
    if (!queue) return "…";
    return queue.in_flight || queue.waiting
      ? `${queue.in_flight} running · ${queue.waiting} waiting`
      : `Idle · ${queue.workers} ${queue.workers === 1 ? "worker" : "workers"}`;
  }

  private statusMark(status: RunStatus) {
    return html`<i class="sdot ${status}"></i>`;
  }

  private threadStatus(id: string) {
    return this.statusMark(store.statusOf(id));
  }

  private workflowRow(id: string, name: string, status: RunStatus, quiet: string) {
    const on = store.view === "workflows" && store.itemId === id;
    return html`<button
      class="nav stacked ${on ? "on" : ""}"
      aria-current=${on ? "page" : "false"}
      @click=${() => store.openItem("workflows", id)}
    >
      <span class="dot" title=${status}>${this.statusMark(status)}</span>
      <span class="grow"
        ><span class="clip">${name}</span>${quiet ? html`<span class="quiet">${quiet}</span>` : nothing}</span
      >
    </button>`;
  }

  private ownRow(workflow: Workflow) {
    const run = workflowRuns(store.conversations, workflow.id)[0];
    const status = run ? store.statusOf(run.id) : "idle";
    return this.workflowRow(String(workflow.id), workflow.name, status, workflowQuiet(workflow));
  }

  private builtinRow(builtin: Builtin) {
    const run = builtin.id === "dream" ? dreamRuns(store.conversations)[0] : undefined;
    const next = until(builtin.next_run);
    return this.workflowRow(
      builtin.id,
      builtin.name,
      run ? store.statusOf(run.id) : "idle",
      next ? `built in · ${next}` : "built in",
    );
  }

  private workflows() {
    return html`<div class="sec">
      <div class="sec-h split">
        <button
          class="head"
          aria-current=${store.view === "workflows" && !store.itemId ? "page" : "false"}
          @click=${() => store.go("workflows")}
        >
          Workflows
        </button>
        <button
          class="add"
          aria-label="New workflow"
          title="New workflow"
          @click=${() => store.openItem("workflows", NEW_WORKFLOW)}
        >
          ${icon("plus", 14)}
        </button>
      </div>
      ${byOwner(store.workflows).mine.map((workflow) => this.ownRow(workflow))}
      ${byOwner(store.workflows).builtin.map((workflow) => this.ownRow(workflow))}
      ${store.workflowBuiltins.map((builtin) => this.builtinRow(builtin))}
      ${this.nav("workflows", "All workflows", "clock")}
    </div>`;
  }

  private threads() {
    const chats = ownChats(store.conversations, SIDEBAR_THREADS);
    return html`<div class="sec">
      <div class="sec-h">Threads</div>
      ${chats.length
        ? chats.map(
            (conversation) => html`<button
              class="nav ${store.chatOpenId === conversation.id ? "on" : ""}"
              @click=${() => store.openChat(conversation.id)}
            >
              <span class="dot">${this.threadStatus(conversation.id)}</span>
              <span class="grow">${conversation.title}</span>
              <span class="n">${age(conversation.updated_at)}</span>
            </button>`,
          )
        : html`<div class="none">No threads yet.</div>`}
      ${this.nav("threads", "All threads", "chat", nothing)}
    </div>`;
  }

  private mini(entry: NavEntry, open: () => void, dot = false) {
    const current = this.isCurrent(entry.view);
    return html`<button
      class="nav ${current ? "on" : ""}"
      aria-label=${entry.label}
      aria-current=${current ? "page" : "false"}
      @click=${open}
    >
      <span class="muted">${icon(entry.icon, 18)}</span>${dot ? html`<i class="pipc"></i>` : nothing}
      <span class="tip">${entry.label}</span>
    </button>`;
  }

  private miniGroups() {
    const need = store.needCount > 0;
    const go = (view: View) => () => store.openSection(view);
    const knowledge = NAV_GROUPS.map((group) => group.entries);
    return [
      [
        this.mini({ icon: "deck", label: "Inbox", view: "inbox" }, go("inbox"), need),
        this.mini({ icon: "pulse", label: "Timeline", view: "timeline" }, go("timeline")),
        this.mini({ icon: "chat", label: "All threads", view: "threads" }, go("threads")),
      ],
      [this.mini({ icon: "clock", label: "All workflows", view: "workflows" }, go("workflows"))],
      ...knowledge.map((entries) => entries.map((entry) => this.mini(entry, go(entry.view)))),
    ];
  }

  private themes(short: boolean) {
    return html`<div class="seg" role="group" aria-label="Theme">
      ${THEMES.map(
        ([theme, label]) => html`<button
          aria-pressed=${store.theme === theme}
          title=${label}
          @click=${() => store.setTheme(theme)}
        >
          ${short ? label[0] : label}
        </button>`,
      )}
    </div>`;
  }

  private newTask() {
    return html`<button
      class="buddy"
      aria-label="New task"
      title="New task"
      @click=${() => this.dispatchEvent(new Event("dash-new", { bubbles: true, composed: true }))}
    >
      <dash-buddy .state=${store.buddy} size="34"></dash-buddy>
    </button>`;
  }

  private statusLabel(): string {
    if (store.queueOffline) return "Offline";
    return store.running ? `${store.running} running` : "Online";
  }

  private status() {
    const label = this.statusLabel();
    return html`<button class="status" aria-label="${label}. Open the timeline" title=${label} @click=${() => store.go("timeline")}>
      ${label}
    </button>`;
  }

  private collapsed() {
    return html`
      <div class="top">${this.newTask()}</div>
      <div class="scroll">
        ${this.miniGroups().map((group) => html`<div class="sec">${group}</div>`)}
      </div>
      <div class="foot">${this.themes(true)}</div>
    `;
  }

  render() {
    if (store.railCollapsed) return this.collapsed();
    const need = store.needCount;
    return html`
      <div class="top">
        ${this.newTask()}
        <div class="who">
          <span class="brand">dash</span>
          <span class="fine" role="status">${BUDDY_LABELS[store.buddy]}</span>
        </div>
        ${this.status()}
      </div>
      <div class="scroll">
        <div class="sec">
          ${this.nav("inbox", "Inbox", "deck", need ? html`<span class="need">${need}</span>` : nothing)}
          ${this.nav("timeline", "Timeline", "pulse", html`<span class="n">Today</span>`)}
        </div>
        ${this.threads()} ${this.workflows()}
        ${NAV_GROUPS.map((group) => this.group(group))}
      </div>
      <div class="foot">
        <div class="queue" role="status">${this.queueText()}</div>
        ${this.themes(false)}
      </div>
    `;
  }

  static styles = [
    base,
    css`
      :host {
        position: relative;
        display: flex;
        flex-direction: column;
        min-height: 0;
        height: 100%;
        background: var(--color-rail);
        padding-top: var(--safe-top);
        padding-left: var(--safe-left);
      }
      :host([collapsed]) {
        z-index: 45;
      }
      .top {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 18px 16px 12px;
      }
      .who {
        display: flex;
        flex-direction: column;
        min-width: 0;
        line-height: 1.15;
      }
      .brand {
        font-weight: 650;
        font-size: 18px;
        letter-spacing: -0.02em;
      }
      .buddy {
        width: 44px;
        height: 40px;
        flex: none;
        padding: 0;
        border: 0;
        border-radius: 12px;
        display: grid;
        place-items: center;
        background: none;
        transition: transform 0.2s var(--ease-out);
      }
      .status {
        margin-left: auto;
        flex: none;
        padding: 4px 8px;
        border: 0;
        border-radius: 12px;
        background: none;
        font-size: 11px;
        line-height: 1.1;
        color: var(--color-text-muted);
        white-space: nowrap;
      }
      .status:hover {
        background: var(--color-surface);
        color: var(--color-text);
      }
      .buddy:hover {
        background: var(--color-surface);
        transform: scale(1.06);
      }
      .buddy:active {
        transform: scale(0.94);
      }
      .icon-btn {
        width: 36px;
        height: 36px;
        border: 0;
        border-radius: 10px;
        display: grid;
        place-items: center;
        background: var(--color-bg);
        box-shadow: 0 0 0 1px var(--color-line);
      }
      .icon-btn:hover {
        background: var(--color-surface);
      }
      .icon-btn.quiet {
        background: none;
        box-shadow: none;
        color: var(--color-text-muted);
      }
      .icon-btn.quiet:hover {
        background: var(--color-surface);
        color: var(--color-text);
      }
      :host([collapsed]) .top {
        flex-direction: column;
        padding: 12px 0 8px;
        gap: 8px;
      }
      :host([collapsed]) .scroll {
        overflow: visible;
        padding: 0 7px;
      }
      :host([collapsed]) .sec {
        margin-top: 8px;
        padding-top: 8px;
        border-top: 1px solid var(--color-line);
      }
      :host([collapsed]) .sec:first-child {
        margin-top: 0;
        padding-top: 0;
        border-top: 0;
      }
      :host([collapsed]) .nav {
        position: relative;
        justify-content: center;
        padding: 0;
      }
      :host([collapsed]) .foot {
        padding: 10px 6px;
      }
      :host([collapsed]) .seg {
        grid-auto-flow: row;
      }
      :host([collapsed]) .seg button {
        font-size: 11px;
      }
      .tip {
        position: absolute;
        left: 48px;
        top: 50%;
        transform: translateY(-50%);
        padding: 4px 8px;
        border-radius: 7px;
        background: var(--color-text);
        color: var(--color-bg);
        font-size: 12px;
        font-weight: 600;
        white-space: nowrap;
        opacity: 0;
        pointer-events: none;
        transition: opacity 0.12s;
        z-index: 70;
      }
      .nav:hover .tip,
      .nav:focus-visible .tip {
        opacity: 1;
      }
      .pipc {
        position: absolute;
        top: 6px;
        right: 8px;
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: var(--color-accent);
        box-shadow: 0 0 0 2px var(--color-rail);
      }
      .scroll {
        flex: 1;
        min-height: 0;
        overflow-y: auto;
        padding: 0 8px 12px;
        scrollbar-width: thin;
      }
      .sec {
        margin-top: 18px;
      }
      .sec:first-child {
        margin-top: 4px;
      }
      .sec-h {
        padding: 0 8px 4px;
        font-size: 12px;
        font-weight: 500;
        color: var(--color-text-muted);
      }
      .sec-h.split {
        display: flex;
        align-items: center;
        justify-content: space-between;
      }
      .head {
        padding: 0;
        border: 0;
        background: none;
        font: inherit;
        color: inherit;
        cursor: pointer;
      }
      .head:hover,
      .head[aria-current="page"] {
        color: var(--color-text);
      }
      .add {
        width: 24px;
        height: 24px;
        border: 0;
        border-radius: 6px;
        display: grid;
        place-items: center;
        background: none;
        color: var(--color-text-muted);
      }
      .add:hover {
        background: var(--color-surface);
        color: var(--color-text);
      }
      .nav.stacked {
        min-height: 44px;
      }
      .clip {
        display: block;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .quiet {
        display: block;
        font-size: 12px;
        font-weight: 400;
        color: var(--color-text-muted);
      }
      .none {
        padding: 6px 8px;
        font-size: 13px;
        color: var(--color-text-muted);
      }
      .nav {
        display: flex;
        align-items: center;
        gap: 10px;
        width: 100%;
        min-height: 38px;
        padding: 6px 8px;
        border: 0;
        border-radius: 8px;
        background: none;
        text-align: left;
        font-size: 14px;
      }
      .nav:hover {
        background: var(--color-surface);
      }
      .nav.on,
      .nav[aria-current="page"] {
        background: var(--color-surface-strong);
        font-weight: 600;
      }
      .grow {
        flex: 1;
        min-width: 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .muted {
        color: var(--color-text-muted);
      }
      .n {
        font-size: var(--text-sm);
        color: var(--color-text-muted);
        font-variant-numeric: tabular-nums;
      }
      .need {
        min-width: 20px;
        height: 20px;
        padding: 0 6px;
        border-radius: 10px;
        background: var(--color-accent);
        color: var(--color-accent-text);
        font-size: 11.5px;
        font-weight: 650;
        display: grid;
        place-items: center;
        font-variant-numeric: tabular-nums;
      }
      .dot {
        width: 16px;
        display: grid;
        place-items: center;
        flex: none;
      }
      .foot {
        display: flex;
        flex-direction: column;
        gap: 10px;
        padding: 10px 12px max(14px, var(--safe-bottom));
        border-top: 1px solid var(--color-line);
      }
      .queue {
        font-size: 12.5px;
        color: var(--color-text-muted);
      }
      .seg {
        display: grid;
        grid-auto-flow: column;
        grid-auto-columns: 1fr;
        gap: 3px;
        padding: 3px;
        border-radius: 9px;
        background: var(--color-surface);
      }
      .seg button {
        height: 30px;
        border: 0;
        border-radius: 7px;
        background: none;
        font-size: 12.5px;
        font-weight: 550;
        color: var(--color-text-muted);
        text-align: center;
      }
      .seg button[aria-pressed="true"] {
        background: var(--color-bg);
        color: var(--color-text);
        box-shadow: 0 0 0 1px var(--color-line);
      }
    `,
  ];
}
