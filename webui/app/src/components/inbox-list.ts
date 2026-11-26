import { css, html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";

import { age, plainPreview } from "../format.ts";
import { icon } from "../icons.ts";
import { INBOX_PANEL, registerPanel } from "../panels.ts";
import { type DeckGroup, store, StoreController } from "../store.ts";
import { base, controls } from "../styles.ts";
import type { Decision, InboxItem } from "../types.ts";
import "./thread-list.ts";

@customElement("dash-inbox-list")
export class InboxList extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  private decide(item: InboxItem, decision: Decision): void {
    void store.answer(item.id, decision, item.conversation_id);
  }

  private approval(item: InboxItem) {
    return html`<div class="item">
      <div class="title">${item.title}<span class="age">${age(item.created_at)}</span></div>
      <div class="cmd">${item.body}</div>
      <div class="actions">
        <button class="btn primary" @click=${() => this.decide(item, "allow")}>${icon("check", 15)}Allow</button>
        <button class="btn" @click=${() => this.decide(item, "allow_always")}>Always</button>
        <button class="btn danger" @click=${() => this.decide(item, "deny")}>Deny</button>
      </div>
    </div>`;
  }

  private message(item: InboxItem) {
    const chat = item.conversation_id;
    return html`<div class="item">
      <button class="open" ?disabled=${!chat} @click=${() => chat && store.openChat(chat)}>
        <span class="title">${item.title}<span class="age">${age(item.created_at)}</span></span>
        <span class="preview">${plainPreview(item.body)}</span>
      </button>
      <div class="actions">
        ${chat
          ? html`<button class="btn" @click=${() => store.openChat(chat)}>Open thread</button>`
          : nothing}
        <button class="btn ghost" @click=${() => void store.dismiss(item.id)}>Mark read</button>
      </div>
    </div>`;
  }

  private group(group: DeckGroup) {
    const chat = group.chatId;
    return html`<section>
      ${chat
        ? html`<button class="head" @click=${() => store.openChat(chat)}>
            <span class="name">${group.title}</span>
            ${group.needs
              ? html`<span class="pill need">Needs you</span>`
              : group.running
                ? html`<span class="pill"><span class="sdot running"></span>Working</span>`
                : nothing}
          </button>`
        : html`<div class="head static"><span class="name">${group.title}</span></div>`}
      ${group.items.map((item) => (item.kind === "approval" ? this.approval(item) : this.message(item)))}
    </section>`;
  }


  private resume() {
    const { unread, recent } = store.resume;
    return html`
      ${unread.length
        ? html`<h2 class="sec">New replies</h2>
            <dash-thread-list .items=${unread}></dash-thread-list>`
        : nothing}
      ${recent.length
        ? html`<h2 class="sec">Recent</h2>
            <dash-thread-list .items=${recent}></dash-thread-list>`
        : nothing}
    `;
  }

  render() {
    const groups = store.groups;
    const { unread, recent } = store.resume;
    const clear = !groups.length && !unread.length && !recent.length;
    return html`
      ${clear ? html`<div class="empty">All clear. Go enjoy it!</div>` : nothing}
      ${groups.map((group) => this.group(group))}
      ${this.resume()}
      <div class="status" role="status">${store.note}</div>
    `;
  }

  static styles = [
    base,
    controls,
    css`
      :host {
        display: block;
        padding: 8px 14px 20px;
        overflow-y: auto;
        height: 100%;
      }
      section {
        padding: 8px 0;
      }
      .head {
        display: flex;
        align-items: center;
        gap: 8px;
        width: 100%;
        padding: 6px 8px;
        border: 0;
        border-radius: 10px;
        background: none;
        font-size: 13px;
        font-weight: 600;
        color: var(--color-text-muted);
        text-align: left;
      }
      button.head:hover {
        background: var(--color-surface);
        color: var(--color-text);
      }
      .name {
        flex: 1;
        min-width: 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .item {
        margin: 4px 0 8px;
        padding: 10px 12px;
        border-radius: var(--radius-md);
        box-shadow: 0 0 0 1px var(--color-line);
      }
      .title {
        display: flex;
        gap: 8px;
        font-weight: 600;
        font-size: 14px;
      }
      .age {
        margin-left: auto;
        font-size: var(--text-sm);
        font-weight: 400;
        color: var(--color-text-muted);
      }
      .cmd {
        margin: 6px 0 0;
        padding: 6px 8px;
        border-radius: 8px;
        background: var(--color-surface);
        font-family: var(--font-mono);
        font-size: 12.5px;
        overflow-wrap: anywhere;
        display: -webkit-box;
        -webkit-line-clamp: 4;
        -webkit-box-orient: vertical;
        overflow: hidden;
      }
      .open {
        display: block;
        width: 100%;
        padding: 0;
        border: 0;
        background: none;
        text-align: left;
      }
      .preview {
        display: -webkit-box;
        margin-top: 2px;
        font-size: 13px;
        color: var(--color-text-muted);
        -webkit-line-clamp: 3;
        -webkit-box-orient: vertical;
        overflow: hidden;
        overflow-wrap: anywhere;
      }
      .actions {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-top: 10px;
      }
      .actions .btn {
        min-height: 32px;
        padding: 0 11px;
        font-size: 13px;
      }
      .sec {
        margin: 14px 8px 4px;
        font-size: var(--text-sm);
        font-weight: 600;
        letter-spacing: 0.02em;
        color: var(--color-text-muted);
      }
      .empty {
        padding: 16px 8px;
        color: var(--color-text-muted);
      }
      .status {
        min-height: 1.4em;
        padding: 0 8px;
        font-size: 13px;
        color: var(--color-text-muted);
      }
    `,
  ];
}

registerPanel({
  badge: (current) => current.needCount,
  defaultVisible: true,
  icon: "deck",
  id: INBOX_PANEL,
  label: "Inbox",
  render: () => html`<dash-inbox-list></dash-inbox-list>`,
});
