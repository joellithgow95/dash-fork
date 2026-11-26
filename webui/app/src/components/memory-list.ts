import { html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";

import { memoryMeta } from "../format.ts";
import { MEMORIES_PANEL, registerPanel } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, picker } from "../styles.ts";

@customElement("dash-memory-list")
export class MemoryList extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.memories.load();
  }

  private search(event: SubmitEvent): void {
    event.preventDefault();
    const input = (event.target as HTMLFormElement).elements.namedItem("q") as HTMLInputElement;
    store.setMemoryQuery(input.value.trim());
  }

  render() {
    const current = store.view === "memories" ? store.itemId : "";
    const { error, items, loaded } = store.memories;
    return html`
      <div class="head"><h1>Memories</h1></div>
      <form class="find" @submit=${(event: SubmitEvent) => this.search(event)}>
        <input
          type="search"
          name="q"
          placeholder="Search by meaning"
          aria-label="Search memories"
          .value=${store.memoryQuery}
        />
        <button class="btn" type="submit">Search</button>
      </form>
      ${error ? html`<p class="error">${error}</p>` : nothing}
      <div class="list">
        ${loaded && !items.length
          ? html`<div class="empty">${store.memoryQuery ? "No matches." : "Nothing remembered yet."}</div>`
          : nothing}
        ${items.map(
          (memory) => html`<button
            class="item ${String(memory.id) === current ? "on" : ""}"
            aria-current=${String(memory.id) === current ? "page" : "false"}
            @click=${() => store.openItem("memories", String(memory.id))}
          >
            <div class="clip">${memory.content}</div>
            <div class="sub">${memoryMeta(memory)}</div>
          </button>`,
        )}
      </div>
    `;
  }

  static styles = [base, controls, picker];
}

registerPanel({
  defaultVisible: true,
  icon: "brain",
  id: MEMORIES_PANEL,
  label: "Memories",
  render: () => html`<dash-memory-list></dash-memory-list>`,
});
