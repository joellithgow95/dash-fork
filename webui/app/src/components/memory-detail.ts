import { html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, detail, page } from "../styles.ts";
import type { Memory } from "../types.ts";

@customElement("dash-memory-detail")
export class MemoryDetail extends LitElement {
  @state() private current: Memory | null = null;
  @state() private error = "";
  private shown = "";

  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.memories.load();
  }

  protected willUpdate(): void {
    if (store.itemId !== this.shown) {
      this.shown = store.itemId;
      this.current = null;
    }
    const found = store.memories.items.find((memory) => String(memory.id) === store.itemId);
    if (found) this.current = found;
  }

  private async forget(memory: Memory): Promise<void> {
    try {
      await api(`/api/memories/${memory.id}`, { method: "DELETE" });
      await store.memories.load();
      store.go("memories");
    } catch (error) {
      this.error = describe(error);
    }
  }

  private facts(memory: Memory) {
    return html`<dl class="facts">
      <dt>Source</dt>
      <dd>${memory.source ?? "unknown"}</dd>
      <dt>Saved</dt>
      <dd>${memory.created_at ? memory.created_at.slice(0, 16).replace("T", " ") : "unknown"}</dd>
      ${memory.distance != null
        ? html`<dt>Distance</dt>
            <dd>${memory.distance} from the current search</dd>`
        : nothing}
    </dl>`;
  }

  render() {
    const memory = this.current;
    return html`
      <button class="btn ghost back" @click=${() => store.go("memories")}>All memories</button>
      ${memory
        ? html`
            <h1>Memory</h1>
            <p class="full">${memory.content}</p>
            ${this.facts(memory)}
            <div class="actions">
              <button class="btn" @click=${() => store.searchMemories(memory.content)}>Search related</button>
              <button class="btn danger" @click=${() => this.forget(memory)}>Delete</button>
            </div>
          `
        : store.memories.loaded
          ? html`<h1>Memory</h1>
              <p class="lead">There is no memory ${store.itemId}. It may have been deleted.</p>`
          : nothing}
      ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
    `;
  }

  static styles = [base, controls, page, detail];
}
