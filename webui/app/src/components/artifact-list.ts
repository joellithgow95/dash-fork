import { html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";

import { KIND_LABELS } from "../artifacts.ts";
import { age } from "../format.ts";
import { icon } from "../icons.ts";
import { ARTIFACTS_PANEL, registerPanel } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, picker } from "../styles.ts";

@customElement("dash-artifact-list")
export class ArtifactList extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.artifacts.load();
  }

  private search(event: SubmitEvent): void {
    event.preventDefault();
    const input = (event.target as HTMLFormElement).elements.namedItem("q") as HTMLInputElement;
    store.setArtifactFilter(input.value.trim(), store.artifactKind);
  }

  render() {
    const current = store.view === "artifacts" ? store.itemId : "";
    const { error, items, loaded } = store.artifacts;
    return html`
      <div class="head">
        <h1>Artifacts</h1>
        <button class="btn ghost" aria-label="Refresh" @click=${() => void store.artifacts.load()}>
          ${icon("refresh", 15)}
        </button>
      </div>
      <form class="find" @submit=${(event: SubmitEvent) => this.search(event)}>
        <input
          type="search"
          name="q"
          placeholder="Filter artifacts"
          aria-label="Filter artifacts"
          .value=${store.artifactQuery}
        />
        <button class="btn" type="submit">Go</button>
      </form>
      ${error ? html`<p class="error">${error}</p>` : nothing}
      <div class="list">
        ${loaded && !items.length
          ? html`<div class="empty">No artifacts yet.</div>`
          : nothing}
        ${items.map(
          (artifact) => html`<button
            class="item ${artifact.id === current ? "on" : ""}"
            aria-current=${artifact.id === current ? "page" : "false"}
            @click=${() => store.openArtifact(artifact.id)}
          >
            <div class="clip">${artifact.title}</div>
            <div class="sub">
              ${KIND_LABELS[artifact.kind]} · v${artifact.current_version} · ${age(artifact.updated_at)}
            </div>
          </button>`,
        )}
      </div>
    `;
  }

  static styles = [base, controls, picker];
}

registerPanel({
  defaultVisible: true,
  icon: "doc",
  id: ARTIFACTS_PANEL,
  label: "Artifacts",
  render: () => html`<dash-artifact-list></dash-artifact-list>`,
});
