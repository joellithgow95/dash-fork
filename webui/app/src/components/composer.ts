import { css, html, LitElement, nothing } from "lit";
import { customElement, property, query, state } from "lit/decorators.js";

import { icon } from "../icons.ts";
import { base } from "../styles.ts";
import type { Choice } from "../types.ts";

const MAX_HEIGHT = 160;

type Menu = "mode" | "model";

@customElement("dash-composer")
export class Composer extends LitElement {
  @property() placeholder = "Ask dash, or start a new task";
  @property({ attribute: "about-label" }) aboutLabel = "";
  @property({ type: Boolean }) running = false;
  @property({ type: Boolean }) hint = true;
  @property({ attribute: false }) modeChoices: Choice[] = [];
  @property() modeValue = "";
  @property({ attribute: false }) modelChoices: Choice[] = [];
  @property() modelValue = "";
  @state() private open: Menu | null = null;
  @state() private typed = false;
  @query("textarea") private input!: HTMLTextAreaElement;

  connectedCallback(): void {
    super.connectedCallback();
    document.addEventListener("click", this.away);
  }

  disconnectedCallback(): void {
    document.removeEventListener("click", this.away);
    super.disconnectedCallback();
  }

  private away = (event: Event): void => {
    if (!event.composedPath().includes(this)) this.open = null;
  };

  focusInput(): void {
    this.input?.focus();
  }

  private grow(): void {
    this.input.style.height = "auto";
    this.input.style.height = `${Math.min(this.input.scrollHeight, MAX_HEIGHT)}px`;
    this.typed = this.input.value.trim().length > 0;
  }

  private keydown(event: KeyboardEvent): void {
    if (event.key === "Escape" && this.open) {
      this.open = null;
      event.preventDefault();
      return;
    }
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      this.submit();
    }
  }

  private submit(): void {
    const content = this.input.value.trim();
    if (!content) return;
    this.input.value = "";
    this.grow();
    this.dispatchEvent(
      new CustomEvent("dash-send", { detail: content, bubbles: true, composed: true }),
    );
  }

  private choose(menu: Menu, id: string): void {
    this.open = null;
    this.dispatchEvent(
      new CustomEvent(`dash-${menu}-change`, { detail: id, bubbles: true, composed: true }),
    );
  }

  private picker(menu: Menu, choices: Choice[], value: string) {
    if (choices.length === 0) return nothing;
    const current = choices.find((choice) => choice.id === value) ?? choices[0]!;
    const open = this.open === menu;
    return html`<span class="pick">
      <button
        type="button"
        class="pill ${current.danger ? "danger" : ""}"
        aria-haspopup="menu"
        aria-expanded=${open}
        aria-label=${menu === "mode" ? "Mode" : "Model"}
        @click=${() => (this.open = open ? null : menu)}
      >
        ${current.label}${icon("chevron", 11)}
      </button>
      ${open
        ? html`<div class="menu" role="menu">
            ${choices.map(
              (choice) => html`<button
                type="button"
                class="item ${choice.danger ? "danger" : ""} ${choice.id === current.id ? "on" : ""}"
                role="menuitemradio"
                aria-checked=${choice.id === current.id}
                @click=${() => this.choose(menu, choice.id)}
              >
                <b>${choice.label}</b>
                ${choice.hint ? html`<span>${choice.hint}</span>` : nothing}
              </button>`,
            )}
          </div>`
        : nothing}
    </span>`;
  }

  private clearAbout(): void {
    this.dispatchEvent(new Event("dash-about-clear", { bubbles: true, composed: true }));
  }

  private stop(): void {
    this.dispatchEvent(new Event("dash-stop", { bubbles: true, composed: true }));
  }

  render() {
    return html`
      <div class="box">
        ${this.aboutLabel
          ? html`<span class="about"
              ><span>About: ${this.aboutLabel}</span
              ><button type="button" aria-label="Stop talking about this" @click=${this.clearAbout}>
                ${icon("close", 12)}
              </button></span
            >`
          : nothing}
        <textarea
          rows="1"
          enterkeyhint="send"
          aria-label="Message dash"
          placeholder=${this.placeholder}
          @input=${this.grow}
          @keydown=${this.keydown}
        ></textarea>
        <div class="foot">
          <div class="tools">
            ${this.picker("mode", this.modeChoices, this.modeValue)}
            ${this.picker("model", this.modelChoices, this.modelValue)}
          </div>
          <div class="bar">
            ${this.running
              ? html`<button class="stop" type="button" aria-label="Stop the reply" @click=${this.stop}>
                  ${icon("stop", 16)}Stop
                </button>`
              : nothing}
            <button
              class="send"
              type="button"
              aria-label="Send"
              ?disabled=${!this.typed}
              @click=${this.submit}
            >
              ${icon("send", 17)}
            </button>
          </div>
        </div>
      </div>
      ${this.hint ? html`<p class="hint">Enter to send · Shift+Enter for a new line</p>` : nothing}
    `;
  }

  static styles = [
    base,
    css`
      :host {
        display: block;
        width: 100%;
        max-width: var(--composer-max, 760px);
        margin: 0 auto;
        padding: var(--composer-pad, 8px var(--space-5) max(18px, var(--safe-bottom)));
      }
      .box {
        display: flex;
        flex-direction: column;
        border-radius: 20px;
        background: var(--color-bg);
        box-shadow:
          0 0 0 1px var(--color-line),
          0 8px 24px -8px rgba(0, 0, 0, 0.16),
          0 2px 6px rgba(0, 0, 0, 0.06);
        transition: box-shadow 0.2s ease;
      }
      .box:focus-within {
        box-shadow:
          0 0 0 1.5px var(--color-accent),
          0 10px 28px -8px rgba(0, 0, 0, 0.2),
          0 2px 6px rgba(0, 0, 0, 0.06);
      }
      .foot {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        padding: 0 8px 8px 10px;
      }
      .tools {
        display: flex;
        align-items: center;
        gap: 2px;
        min-width: 0;
      }
      .pick {
        position: relative;
      }
      .pill {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        height: 28px;
        padding: 0 8px;
        border: 0;
        border-radius: 14px;
        background: none;
        color: var(--color-text-muted);
        font: inherit;
        font-size: 13px;
        font-weight: 600;
        white-space: nowrap;
      }
      .pill:hover,
      .pill[aria-expanded="true"] {
        background: var(--color-surface);
        color: var(--color-text);
      }
      .pill.danger {
        color: var(--color-danger);
      }
      .menu {
        position: absolute;
        bottom: calc(100% + 8px);
        left: 0;
        z-index: 6;
        width: min(300px, 80vw);
        padding: 4px;
        border-radius: 12px;
        background: var(--color-bg);
        box-shadow:
          0 0 0 1px var(--color-line),
          0 12px 28px -8px rgba(0, 0, 0, 0.25);
      }
      .item {
        width: 100%;
        display: grid;
        gap: 2px;
        padding: 8px 10px;
        border: 0;
        border-radius: 8px;
        background: none;
        color: var(--color-text);
        font: inherit;
        font-size: 14px;
        text-align: left;
      }
      .item span {
        color: var(--color-text-muted);
        font-size: 12.5px;
        line-height: 1.35;
      }
      .item:hover,
      .item.on {
        background: var(--color-surface);
      }
      .item.danger b {
        color: var(--color-danger);
      }
      .about {
        align-self: flex-start;
        display: inline-flex;
        align-items: center;
        gap: 2px;
        max-width: calc(100% - 24px);
        height: 26px;
        margin: 12px 0 0 12px;
        padding: 0 2px 0 10px;
        border-radius: 13px;
        background: var(--color-accent-soft);
        color: var(--color-accent);
        font-size: 12.5px;
        font-weight: 600;
        white-space: nowrap;
      }
      .about span {
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .about button {
        width: 22px;
        height: 22px;
        border: 0;
        border-radius: 11px;
        display: grid;
        place-items: center;
        background: none;
        color: inherit;
      }
      textarea {
        display: block;
        flex: 1;
        min-width: 0;
        min-height: 24px;
        max-height: 160px;
        padding: 14px 16px 6px;
        border: 0;
        outline: none;
        resize: none;
        background: transparent;
        color: inherit;
        font: inherit;
        font-size: 16px;
        line-height: 1.45;
      }
      textarea:focus-visible {
        outline: none;
      }
      textarea::placeholder {
        color: var(--color-text-muted);
      }
      .bar {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      .send,
      .stop {
        height: 36px;
        border: 0;
        border-radius: 18px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
      }
      .send {
        width: 36px;
        background: var(--color-accent);
        color: var(--color-accent-text);
        transition: transform 0.15s ease;
      }
      .send:hover {
        transform: scale(1.05);
      }
      .send[disabled] {
        background: var(--color-surface-strong);
        color: var(--color-text-muted);
        cursor: default;
        transform: none;
      }
      .stop {
        padding: 0 14px;
        background: var(--color-danger-soft);
        color: var(--color-danger);
        font-weight: 600;
        font-size: 14px;
      }
      .hint {
        margin: 8px 0 0;
        text-align: center;
        font-size: 12px;
        color: var(--color-text-muted);
      }
      @media (max-width: 799px) {
        :host {
          padding: var(--composer-pad, 8px var(--space-4) max(14px, var(--safe-bottom)));
        }
        .hint {
          display: none;
        }
      }
    `,
  ];
}
