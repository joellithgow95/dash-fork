import { html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { icon } from "../icons.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, openRow, page } from "../styles.ts";
import type { Memory } from "../types.ts";
import { memoryMeta } from "../format.ts";

@customElement("dash-memories")
export class Memories extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  @state() private error = "";

  connectedCallback(): void {
    super.connectedCallback();
    void store.memories.load();
  }

  private async add(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    const input = (event.target as HTMLFormElement).elements.namedItem("content") as HTMLInputElement;
    const content = input.value.trim();
    if (!content) return;
    try {
      await api("/api/memories", { method: "POST", body: { content } });
      input.value = "";
      store.setMemoryQuery("");
    } catch (error) {
      this.error = describe(error);
    }
  }

  private search(event: SubmitEvent): void {
    event.preventDefault();
    const input = (event.target as HTMLFormElement).elements.namedItem("q") as HTMLInputElement;
    store.setMemoryQuery(input.value.trim());
  }

  private async forget(memory: Memory): Promise<void> {
    try {
      await api(`/api/memories/${memory.id}`, { method: "DELETE" });
      await store.memories.load();
    } catch (error) {
      this.error = describe(error);
    }
  }

  render() {
    return html`
      <h1>Memories</h1>
      <p class="lead">What Dash remembers about you. Delete anything that is wrong.</p>
      <form class="add" @submit=${this.search}>
        <input type="search" name="q" placeholder="Search memories by meaning" aria-label="Search memories" .value=${store.memoryQuery} />
        <button class="btn" type="submit">Search</button>
      </form>
      <form class="add" @submit=${this.add} autocomplete="off">
        <input type="text" name="content" placeholder="Add a memory" aria-label="Add a memory" />
        <button class="btn primary" type="submit">${icon("plus", 15)}Add</button>
      </form>
      ${this.error || store.memories.error
        ? html`<p class="error">${this.error || store.memories.error}</p>`
        : nothing}
      <div class="list">
        ${store.memories.loaded && !store.memories.items.length
          ? html`<div class="empty">${store.memoryQuery ? "No matches." : "Nothing remembered yet."}</div>`
          : nothing}
        ${store.memories.items.map(
          (memory) => html`<div class="row">
            <button class="open grow" @click=${() => store.openItem("memories", String(memory.id))}>
              ${memory.content}
              <div class="sub">${memoryMeta(memory)}</div>
            </button>
            <button class="btn danger" @click=${() => this.forget(memory)}>Delete</button>
          </div>`,
        )}
      </div>
    `;
  }

  static styles = [base, controls, page, openRow];
}
