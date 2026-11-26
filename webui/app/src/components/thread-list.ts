import { css, html, LitElement, nothing } from "lit";
import { customElement, property } from "lit/decorators.js";

import { age } from "../format.ts";
import { ORIGIN_LABELS, originOf } from "../origins.ts";
import { store, StoreController } from "../store.ts";
import { base } from "../styles.ts";
import { progressText, STATE_LABELS } from "../thread-state.ts";
import type { Conversation, ThreadState } from "../types.ts";

const DOTS: Record<ThreadState, string> = {
  idle: "idle",
  needs_you: "waiting",
  resolved: "idle",
  unread: "unread",
  working: "running",
};

@customElement("dash-thread-list")
export class ThreadList extends LitElement {
  @property({ attribute: false }) items: Conversation[] = [];
  @property() empty = "No threads yet.";
  @property({ type: Boolean }) markers = true;

  constructor() {
    super();
    new StoreController(this);
  }

  private row(conversation: Conversation) {
    const state = store.stateOf(conversation.id);
    const on = store.chatOpenId === conversation.id;
    const progress = progressText(conversation.tasks);
    return html`<button
      class="row ${on ? "on" : ""} ${state}"
      aria-current=${on ? "true" : "false"}
      @click=${() => store.openChat(conversation.id)}
    >
      <span class="mark"><i class="sdot ${DOTS[state]}"></i></span>
      <span class="title">${conversation.title}</span>
      ${progress ? html`<span class="progress">${progress}</span>` : nothing}
      ${this.markers
        ? html`<span class="origin">${ORIGIN_LABELS[originOf(conversation)]}</span>`
        : nothing}
      ${state === "idle" ? nothing : html`<span class="state ${state}">${STATE_LABELS[state]}</span>`}
      <span class="age">${age(conversation.updated_at)}</span>
    </button>`;
  }

  render() {
    if (!this.items.length) return html`<div class="empty">${this.empty}</div>`;
    return html`<div class="list">${this.items.map((conversation) => this.row(conversation))}</div>`;
  }

  static styles = [
    base,
    css`
      :host {
        display: block;
      }
      .list {
        display: flex;
        flex-direction: column;
        gap: 2px;
      }
      .row {
        display: flex;
        align-items: center;
        gap: 10px;
        width: 100%;
        min-height: 42px;
        padding: 6px 10px;
        border: 0;
        border-radius: 10px;
        background: none;
        text-align: left;
        font-size: 14px;
      }
      .row:hover {
        background: var(--color-surface);
      }
      .row.on {
        background: var(--color-surface-strong);
      }
      .mark {
        width: 14px;
        display: grid;
        place-items: center;
        flex: none;
      }
      .title {
        flex: 1;
        min-width: 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .origin {
        flex: none;
        padding: 1px 7px;
        border-radius: var(--radius-pill);
        background: var(--color-surface);
        font-size: 12px;
        color: var(--color-text-muted);
      }
      .state {
        flex: none;
        font-size: 12.5px;
        color: var(--color-text-muted);
      }
      .state.needs_you,
      .state.unread {
        color: var(--color-accent);
        font-weight: 600;
      }
      .row.unread .title {
        font-weight: 600;
      }
      .row.resolved .title {
        color: var(--color-text-muted);
      }
      .sdot.unread {
        background: var(--color-accent);
      }
      .progress {
        flex: none;
        font-size: 12.5px;
        color: var(--color-text-muted);
        font-variant-numeric: tabular-nums;
      }
      .age {
        flex: none;
        min-width: 28px;
        text-align: right;
        font-size: var(--text-sm);
        color: var(--color-text-muted);
        font-variant-numeric: tabular-nums;
      }
      .empty {
        padding: 14px 10px;
        color: var(--color-text-muted);
        font-size: 14px;
      }
      @media (max-width: 799px) {
        .state {
          display: none;
        }
      }
    `,
  ];
}
