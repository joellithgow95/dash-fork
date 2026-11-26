import { css, html, LitElement, nothing } from "lit";
import { customElement, property } from "lit/decorators.js";

import { unsafeHTML } from "lit/directives/unsafe-html.js";

import { age, plainPreview } from "../format.ts";
import { icon } from "../icons.ts";
import { renderMarkdown } from "../markdown.ts";
import { store } from "../store.ts";
import { base, controls, markdown } from "../styles.ts";
import type { Decision, InboxItem } from "../types.ts";

@customElement("dash-card")
export class Card extends LitElement {
  @property({ attribute: false }) item!: InboxItem;
  @property({ type: Boolean, reflect: true }) selected = false;

  private decide(decision: Decision): void {
    void store.answer(this.item.id, decision, this.item.conversation_id);
  }

  private approval() {
    return html`
      <div class="cmd">${this.item.body}</div>
      <div class="fine">${this.item.data.tool ?? "tool"} · asks before it runs</div>
      <div class="actions">
        <button class="btn primary" @click=${() => this.decide("allow")}>
          ${icon("check", 16)}Allow
        </button>
        <button class="btn" @click=${() => this.decide("allow_always")}>Always allow</button>
        <button class="btn danger" @click=${() => this.decide("deny")}>Deny</button>
        <button class="btn ghost" @click=${() => store.later(this.item.id)}>Later</button>
      </div>
    `;
  }

  private message() {
    const sources = this.item.data.sources ?? [];
    const artifactId = this.item.data.artifact_id;
    const artifactTitle = this.item.data.artifact_title || "artifact";
    return html`
      <div class="full md">${unsafeHTML(renderMarkdown(this.item.body))}</div>
      ${sources.map(
        (url) =>
          html`<a class="fine" href=${url} target="_blank" rel="noopener noreferrer">${url}</a>`,
      )}
      <div class="actions">
        ${artifactId
          ? html`<button class="btn primary" @click=${() => store.openArtifact(artifactId)}>
              ${icon("doc", 15)}Open ${artifactTitle}
            </button>`
          : nothing}
        ${this.item.conversation_id
          ? html`<button
              class="btn ${artifactId ? "" : "primary"}"
              @click=${() => store.openChat(this.item.conversation_id as string)}
            >
              Open thread
            </button>`
          : nothing}
        <button class="btn" @click=${() => void store.dismiss(this.item.id)}>
          ${icon("check", 16)}Mark read
        </button>
      </div>
    `;
  }

  render() {
    const item = this.item;
    const needs = item.kind === "approval";
    return html`
      <div class="card">
        <button
          class="main"
          aria-expanded=${this.selected}
          @click=${() => store.toggle(item.id)}
        >
          <span class="icon ${needs ? "needs" : ""}" aria-hidden="true"
            >${icon(needs ? "terminal" : "mail", 17)}</span
          >
          <span class="text">
            <span class="top"
              ><span class="title">${item.title}</span
              ><span class="age">${age(item.created_at)}</span></span
            >
            ${this.selected
              ? nothing
              : html`<span class="preview ${needs ? "mono" : ""}">${needs ? item.body : plainPreview(item.body)}</span>`}
          </span>
        </button>
        ${this.selected
          ? html`<div class="detail">${needs ? this.approval() : this.message()}</div>`
          : nothing}
      </div>
    `;
  }

  static styles = [
    base,
    controls,
    markdown,
    css`
      :host {
        display: block;
      }
      .card {
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        background: var(--color-bg);
      }
      :host([selected]) .card {
        border-color: transparent;
        box-shadow: 0 0 0 1.5px var(--color-accent);
      }
      .main {
        display: flex;
        align-items: center;
        gap: var(--space-3);
        width: 100%;
        padding: 11px 14px;
        border: 0;
        border-radius: var(--radius-md);
        background: none;
        text-align: left;
      }
      .main:hover {
        background: var(--color-surface);
      }
      :host([selected]) .main:hover {
        background: none;
      }
      .icon {
        width: 34px;
        height: 34px;
        border-radius: 9px;
        display: grid;
        place-items: center;
        flex: none;
        background: var(--color-surface);
      }
      .icon.needs {
        background: var(--color-accent);
        color: var(--color-accent-text);
      }
      .text {
        flex: 1;
        min-width: 0;
        display: block;
      }
      .top {
        display: flex;
        align-items: baseline;
        gap: var(--space-2);
      }
      .title {
        flex: 1;
        min-width: 0;
        font-weight: 600;
        font-size: var(--text-md);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .age {
        font-size: var(--text-sm);
        color: var(--color-text-muted);
        font-variant-numeric: tabular-nums;
      }
      .preview {
        display: block;
        font-size: 14px;
        color: var(--color-text-muted);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .preview.mono {
        font-size: var(--text-sm);
        color: var(--color-text);
        opacity: 0.85;
      }
      .detail {
        display: flex;
        flex-direction: column;
        gap: 10px;
        padding: 0 14px 14px 60px;
      }
      .full {
        line-height: 1.5;
        overflow-wrap: anywhere;
      }
      .cmd {
        font-family: var(--font-mono);
        font-size: var(--text-sm);
        padding: 9px 11px;
        border-radius: var(--radius-sm);
        background: var(--color-surface);
        overflow-x: auto;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
      }
      .actions {
        display: flex;
        gap: var(--space-2);
        flex-wrap: wrap;
        align-items: center;
      }
      a {
        color: var(--color-accent);
      }
      @media (max-width: 600px) {
        .detail {
          padding-left: 14px;
        }
      }
    `,
  ];
}
