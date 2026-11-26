import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { ARTIFACT_KINDS, KIND_LABELS } from "../artifacts.ts";
import { age } from "../format.ts";
import { icon } from "../icons.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, openRow, page } from "../styles.ts";
import type { ArtifactKind, ArtifactSummary } from "../types.ts";

@customElement("dash-artifacts")
export class Artifacts extends LitElement {
  @state() private error = "";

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

  private pickKind(kind: ArtifactKind | ""): void {
    store.setArtifactFilter(store.artifactQuery, kind);
  }

  private async deleteArtifact(artifact: ArtifactSummary): Promise<void> {
    try {
      await api(`/api/artifacts/${encodeURIComponent(artifact.id)}`, { method: "DELETE" });
      await store.artifacts.load();
      this.error = "";
    } catch (error) {
      this.error = describe(error);
    }
  }

  render() {
    const { error, items, loaded } = store.artifacts;
    return html`
      <div class="head">
        <div>
          <h1>Artifacts</h1>
          <p class="lead">Durable plans, specs, interactive previews, diagrams and tables.</p>
        </div>
        <button class="btn ghost" aria-label="Refresh" @click=${() => void store.artifacts.load()}>
          ${icon("refresh", 15)}
        </button>
      </div>
      <form class="add" @submit=${this.search}>
        <input
          type="search"
          name="q"
          placeholder="Search artifacts by title or id"
          aria-label="Search artifacts"
          .value=${store.artifactQuery}
        />
        <button class="btn" type="submit">Search</button>
      </form>
      <div class="filters" role="group" aria-label="Filter by kind">
        <button
          type="button"
          class="chip ${store.artifactKind === "" ? "on" : ""}"
          @click=${() => this.pickKind("")}
        >
          All
        </button>
        ${ARTIFACT_KINDS.map(
          (kind) => html`<button
            type="button"
            class="chip ${store.artifactKind === kind ? "on" : ""}"
            @click=${() => this.pickKind(kind)}
          >
            ${KIND_LABELS[kind]}
          </button>`,
        )}
      </div>
      ${this.error || error ? html`<p class="error">${this.error || error}</p>` : nothing}
      <div class="list">
        ${loaded && !items.length
          ? html`<div class="empty">
              ${store.artifactQuery || store.artifactKind
                ? "No artifacts match these filters."
                : "No artifacts yet. Ask dash to draft a plan, explainer or visualization."}
            </div>`
          : nothing}
        ${items.map(
          (artifact) => html`<div class="row">
            <button class="open grow" @click=${() => store.openArtifact(artifact.id)}>
              <span class="title-line">
                <span class="title">${artifact.title}</span>
                <span class="pill">${KIND_LABELS[artifact.kind]}</span>
                <span class="pill">v${artifact.current_version}</span>
              </span>
              <div class="sub">${artifact.id} · updated ${age(artifact.updated_at)}</div>
            </button>
            ${artifact.conversation_id
              ? html`<button
                  class="btn ghost"
                  @click=${() => store.openChat(artifact.conversation_id as string)}
                >
                  Thread
                </button>`
              : nothing}
            <button class="btn danger" @click=${() => void this.deleteArtifact(artifact)}>Delete</button>
          </div>`,
        )}
      </div>
    `;
  }

  static styles = [
    base,
    controls,
    page,
    openRow,
    css`
      .head {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: var(--space-3);
      }
      .head button {
        margin-top: var(--space-5);
      }
      .filters {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: var(--space-4);
      }
      .chip {
        height: 30px;
        padding: 0 11px;
        border: 0;
        border-radius: var(--radius-pill);
        background: var(--color-surface);
        color: var(--color-text-muted);
        font-size: 13px;
        font-weight: 550;
      }
      .chip:hover {
        color: var(--color-text);
      }
      .chip.on {
        background: var(--color-accent-soft);
        color: var(--color-accent);
      }
      .title-line {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
      }
      .title {
        font-weight: 600;
      }
    `,
  ];
}
