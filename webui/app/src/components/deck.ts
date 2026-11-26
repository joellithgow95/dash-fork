import { css, html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";
import { repeat } from "lit/directives/repeat.js";

import { age } from "../format.ts";
import { icon } from "../icons.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, page } from "../styles.ts";
import { progressText } from "../thread-state.ts";
import "./card.ts";
import "./face.ts";
import "./thread-list.ts";

const COUNTS = ["Nothing", "One thing", "Two things", "Three things", "Four things", "Five things", "Six things"];

@customElement("dash-deck")
export class Deck extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }


  private readonly onKey = (event: KeyboardEvent): void => {
    const target = event.composedPath()[0] as HTMLElement | undefined;
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(target?.tagName ?? "")) return;
    const key = event.key.toLowerCase();
    if (key === "j") return store.move(1);
    if (key === "k") return store.move(-1);
    const item = store.selected;
    if (!item) return;
    const approval = item.kind === "approval";
    if (key === "y" && approval) void store.answer(item.id, "allow", item.conversation_id);
    else if (key === "n" && approval) void store.answer(item.id, "deny", item.conversation_id);
    else if (key === "l") store.later(item.id);
    else if (key === "e" && !approval) void store.dismiss(item.id);
    else if (key === "enter" && item.conversation_id) store.openChat(item.conversation_id);
  };

  connectedCallback(): void {
    super.connectedCallback();
    window.addEventListener("keydown", this.onKey);
  }

  disconnectedCallback(): void {
    window.removeEventListener("keydown", this.onKey);
    super.disconnectedCallback();
  }

  private headline(): string {
    const need = store.needCount;
    const running = store.conversations
      .filter((conversation) => store.isWorking(conversation.id))
      .map((conversation) => `“${conversation.title}”`);
    if (need) return `Hey! ${COUNTS[Math.min(need, COUNTS.length - 1)]} could use a quick look from you.`;
    if (running.length) return `Busy bee! I’m on ${running.join(" and ")}.`;
    return "All clear! What shall we do next?";
  }

  render() {
    const groups = store.groups;
    return html`
      ${groups.length ? html`<dash-face
        peek
        .state=${store.buddy}
        .fish=${store.critter === "fish"}
        .ohStage=${store.ohStage}
        @click=${() => store.poke()}
      ></dash-face>` : nothing}
      <h1>${this.headline()}</h1>
      <div class="hint">
        <span>${store.inbox.length} waiting</span>
        <span class="keys"
          ><kbd>J</kbd> <kbd>K</kbd> move · <kbd>Y</kbd> allow · <kbd>N</kbd> deny · <kbd>L</kbd> later ·
          <kbd>E</kbd> mark read</span
        >
      </div>
      ${groups.length
        ? nothing
        : html`<div class="clear ${store.critter}">
            <dash-face
              .state=${store.buddy}
              .fish=${store.critter === "fish"}
              .ohStage=${store.ohStage}
              @click=${() => store.poke()}
            ></dash-face>
            <p>You’re clear. Start something below.</p>
          </div>`}
      ${repeat(
        groups,
        (group) => group.key,
        (group) => html`
          <section class="thread">
            ${group.chatId
              ? html`<button
                  class="head ${group.chatId === store.chatOpenId ? "cur" : ""}"
                  @click=${() => store.openChat(group.chatId as string)}
                >
                  <span class="tile ${group.running ? "ink" : ""}">${icon("chat", 17)}</span>
                  <span class="grow"
                    ><span class="t">${group.title}</span
                    ><span class="s"
                      >${this.subtitle(group.chatId, group.running)}</span
                    ></span
                  >
                  ${group.needs
                    ? html`<span class="pill need">Needs you</span>`
                    : group.running
                      ? html`<span class="pill"><span class="sdot running"></span>Working</span>`
                      : nothing}
                </button>`
              : html`<div class="head static">
                  <span class="tile">${icon("mail", 17)}</span>
                  <span class="grow"
                    ><span class="t">${group.title}</span
                    ><span class="s">Updates that are not part of a thread</span></span
                  >
                </div>`}
            ${group.items.length
              ? html`<div class="items">
                  ${repeat(
                    group.items,
                    (item) => item.id,
                    (item) =>
                      html`<dash-card .item=${item} ?selected=${item.id === store.selectedId}></dash-card>`,
                  )}
                </div>`
              : nothing}
          </section>
        `,
      )}
      ${this.resume()}
      <div class="status" role="status">${store.note}</div>
    `;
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

  private subtitle(id: string, running: boolean): string {
    const progress = progressText(store.progressOf(id));
    const text = running ? "Working…" : this.updatedText(id);
    return progress ? `${text} · ${progress} tasks` : text;
  }

  private updatedText(id: string): string {
    const conversation = store.conversations.find((entry) => entry.id === id);
    return conversation ? `Updated ${age(conversation.updated_at)} ago` : "";
  }

  static styles = [
    base,
    controls,
    page,
    css`
      .hint {
        display: flex;
        justify-content: space-between;
        gap: var(--space-3);
        margin: var(--space-4) 2px var(--space-2);
        font-size: var(--text-sm);
        color: var(--color-text-muted);
      }
      kbd {
        font-family: var(--font-mono);
        font-size: 11px;
        padding: 1px 5px;
        border-radius: 5px;
        box-shadow: inset 0 0 0 1px var(--color-line);
      }
      dash-face[peek] {
        margin-bottom: var(--space-4);
      }
      .clear {
        position: relative;
        /* The face is 4:3 and capped at min(46dvh, 520px) tall, so on a wide
           column it is narrower than the column. Size the box to the face so
           the label centres on the face, not on the column. */
        width: min(100%, calc(min(46dvh, 520px) * 4 / 3));
        margin-top: var(--space-2);
      }
      .clear p {
        position: absolute;
        left: 0;
        right: 0;
        bottom: 22px;
        margin: 0;
        text-align: center;
        font-weight: 600;
        pointer-events: none;
        color: var(--dash-eye, #15110f);
      }
      .clear.fish p {
        color: var(--color-text-muted);
      }
      .thread {
        padding: 14px 0;
        border-top: 1px solid var(--color-line);
      }
      .head {
        display: flex;
        align-items: center;
        gap: var(--space-3);
        width: calc(100% + 12px);
        margin: 0 -6px;
        padding: 4px 6px;
        border: 0;
        border-radius: 10px;
        background: none;
        text-align: left;
      }
      button.head:hover,
      .head.cur {
        background: var(--color-surface);
      }
      .tile {
        width: 34px;
        height: 34px;
        border-radius: 9px;
        display: grid;
        place-items: center;
        background: var(--color-surface);
        flex: none;
      }
      .head:hover .tile,
      .head.cur .tile {
        background: var(--color-bg);
      }
      .tile.ink {
        background: var(--color-text) !important;
        color: var(--color-bg);
      }
      .grow {
        flex: 1;
        min-width: 0;
        display: block;
      }
      .t {
        display: block;
        font-weight: 600;
        font-size: var(--text-lg);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .s {
        display: block;
        font-size: 13px;
        color: var(--color-text-muted);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .items {
        display: flex;
        flex-direction: column;
        gap: var(--space-2);
        margin: 10px 0 0 17px;
        padding-left: 28px;
        border-left: 1px solid var(--color-line);
      }
      .sec {
        margin: var(--space-4) 2px 4px;
        font-size: var(--text-sm);
        font-weight: 600;
        letter-spacing: 0.02em;
        color: var(--color-text-muted);
      }
      .status {
        min-height: 1.4em;
        margin-top: var(--space-3);
        font-size: 13px;
        color: var(--color-text-muted);
      }
      @media (max-width: 799px) {
        .items {
          margin-left: 8px;
          padding-left: 12px;
        }
        .keys {
          display: none;
        }
      }
    `,
  ];
}
