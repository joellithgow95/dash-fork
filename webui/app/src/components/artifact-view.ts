import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";
import { unsafeHTML } from "lit/directives/unsafe-html.js";

import { api, describe } from "../api.ts";
import { formatBytes, formatJson, isBinaryKind, KIND_LABELS, lineDiff, parseCsv } from "../artifacts.ts";
import { age } from "../format.ts";
import { icon } from "../icons.ts";
import { renderMarkdown } from "../markdown.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, markdown } from "../styles.ts";
import type { ArtifactDetail, ArtifactVersionOut } from "../types.ts";

type ViewMode = "diff" | "preview" | "source";

@customElement("dash-artifact-view")
export class ArtifactView extends LitElement {
  @state() private current: ArtifactDetail | null = null;
  @state() private mode: ViewMode = "preview";
  @state() private error = "";
  @state() private copied = false;
  @state() private confirming = false;
  @state() private fullscreen = false;
  @state() private baseVersion: number | null = null;
  @state() private baseContent = "";
  @state() private diffError = "";
  private shownId = "";
  private shownRevision = -1;
  private selectedVersion: number | null = null;

  constructor() {
    super();
    new StoreController(this);
  }

  private readonly onKeydown = (event: KeyboardEvent): void => {
    if (event.key === "Escape" && this.fullscreen) {
      this.fullscreen = false;
      event.preventDefault();
    }
  };

  connectedCallback(): void {
    super.connectedCallback();
    window.addEventListener("keydown", this.onKeydown);
  }

  disconnectedCallback(): void {
    window.removeEventListener("keydown", this.onKeydown);
    super.disconnectedCallback();
  }

  protected updated(): void {
    this.toggleAttribute("fullscreen", this.fullscreen);
    const id = store.itemId;
    const rev = store.artifactRevision;
    if (id !== this.shownId) {
      this.shownId = id;
      this.shownRevision = rev;
      this.selectedVersion = null;
      this.current = null;
      this.error = "";
      this.confirming = false;
      this.baseVersion = null;
      this.baseContent = "";
      this.diffError = "";
      if (id) void this.load(id, null);
      return;
    }
    if (rev !== this.shownRevision) {
      this.shownRevision = rev;
      if (id && (this.selectedVersion === null || this.selectedVersion === this.current?.current_version)) {
        this.selectedVersion = null;
        void this.load(id, null);
      }
    }
  }

  private async load(id: string, version: number | null): Promise<void> {
    try {
      const suffix = version ? `?version=${version}` : "";
      const loaded = await api<ArtifactDetail>(`/api/artifacts/${encodeURIComponent(id)}${suffix}`);
      if (store.itemId !== id) return;
      this.current = loaded;
      this.error = "";
      if ((loaded.is_binary || isBinaryKind(loaded.kind)) && this.mode !== "preview") {
        this.mode = "preview";
      } else if (this.mode === "diff") {
        void this.loadDiffBase(loaded);
      }
    } catch (error) {
      if (store.itemId === id) this.error = describe(error);
    }
  }

  private async loadDiffBase(detail: ArtifactDetail, chosen?: number): Promise<void> {
    const target = chosen ?? (detail.version > 1 ? detail.version - 1 : null);
    this.baseVersion = target;
    if (target === null) {
      this.baseContent = "";
      this.diffError = "";
      return;
    }
    try {
      const prior = await api<ArtifactVersionOut>(
        `/api/artifacts/${encodeURIComponent(detail.id)}/versions/${target}`,
      );
      if (this.current?.id === detail.id && this.baseVersion === target) {
        this.baseContent = prior.content;
        this.diffError = "";
      }
    } catch (error) {
      if (this.current?.id === detail.id) this.diffError = describe(error);
    }
  }

  private pickVersion(version: number): void {
    const id = store.itemId;
    if (!id) return;
    this.selectedVersion = version;
    this.confirming = false;
    void this.load(id, version);
  }

  private pickMode(next: ViewMode): void {
    this.mode = next;
    if (next === "diff" && this.current) void this.loadDiffBase(this.current);
  }

  private async copyContent(): Promise<void> {
    if (!this.current) return;
    try {
      await navigator.clipboard.writeText(this.current.content);
      this.copied = true;
      window.setTimeout(() => {
        this.copied = false;
      }, 1800);
    } catch {
      this.error = "Clipboard copy was blocked by the browser.";
    }
  }

  private async restoreVersion(): Promise<void> {
    if (!this.current) return;
    try {
      const restored = await api<ArtifactDetail>(
        `/api/artifacts/${encodeURIComponent(this.current.id)}/rollback`,
        { method: "POST", body: { version: this.current.version } },
      );
      this.selectedVersion = null;
      this.current = restored;
      this.error = "";
      void store.artifacts.load();
    } catch (error) {
      this.error = describe(error);
    }
  }

  private async deleteArtifact(): Promise<void> {
    if (!this.current) return;
    if (!this.confirming) {
      this.confirming = true;
      return;
    }
    try {
      await api(`/api/artifacts/${encodeURIComponent(this.current.id)}`, { method: "DELETE" });
      await store.artifacts.load();
      store.go("artifacts");
    } catch (error) {
      this.error = describe(error);
    }
  }

  private renderPreview(detail: ArtifactDetail) {
    const rawUrl = `/api/artifacts/${encodeURIComponent(detail.id)}/raw?version=${detail.version}`;
    if (detail.kind === "image") {
      return html`
        <div class="media-wrap">
          <img src=${rawUrl} alt=${detail.title} />
        </div>
      `;
    }
    if (detail.kind === "pdf") {
      return html`
        <div class="frame-wrap">
          <div class="sandbox-bar">
            <span>PDF · ${formatBytes(detail.size)}</span>
            <a href=${rawUrl} target="_blank" rel="noopener noreferrer">${icon("external", 14)}Open tab</a>
          </div>
          <iframe title=${detail.title} src=${rawUrl}></iframe>
        </div>
      `;
    }
    if (detail.kind === "file" || detail.is_binary) {
      return html`
        <div class="file-card">
          <div class="file-name mono">${detail.path}</div>
          <div class="fine">${detail.content_type} · ${formatBytes(detail.size)}</div>
          <a class="btn primary sm" href=${rawUrl} download>${icon("download", 14)}Download file</a>
        </div>
      `;
    }
    if (detail.kind === "markdown") {
      return html`<article class="doc md">${unsafeHTML(renderMarkdown(detail.content))}</article>`;
    }
    if (detail.kind === "html" || detail.kind === "svg") {
      const src = `/api/artifacts/${encodeURIComponent(detail.id)}/preview?version=${detail.version}`;
      return html`
        <div class="frame-wrap">
          <div class="sandbox-bar">
            <span>Sandboxed preview (isolated origin)</span>
            <a href=${src} target="_blank" rel="noopener noreferrer">${icon("external", 14)}Open tab</a>
          </div>
          <iframe
            title=${detail.title}
            sandbox="allow-scripts allow-forms allow-downloads"
            src=${src}
          ></iframe>
        </div>
      `;
    }
    if (detail.kind === "csv") {
      const rows = parseCsv(detail.content);
      const [header, ...body] = rows;
      if (!header) return html`<div class="empty">Empty CSV.</div>`;
      return html`
        <div class="table-wrap">
          <div class="fine">${body.length} ${body.length === 1 ? "row" : "rows"}</div>
          <table>
            <thead>
              <tr>${header.map((cell) => html`<th>${cell}</th>`)}</tr>
            </thead>
            <tbody>
              ${body.map((row) => html`<tr>${row.map((cell) => html`<td>${cell}</td>`)}</tr>`)}
            </tbody>
          </table>
        </div>
      `;
    }
    if (detail.kind === "json") {
      const { error, formatted } = formatJson(detail.content);
      return html`
        ${error ? html`<p class="error">JSON parse error: ${error}</p>` : nothing}
        ${this.renderLines(formatted)}
      `;
    }
    return this.renderLines(detail.content);
  }

  private renderLines(text: string) {
    const lines = text.split("\n");
    return html`<div class="code-wrap">
      <ol class="code">
        ${lines.map((line) => html`<li><span>${line || " "}</span></li>`)}
      </ol>
    </div>`;
  }

  private renderDiff(detail: ArtifactDetail) {
    if (detail.versions.length < 2) {
      return html`<div class="empty">Only version 1 exists — nothing to diff yet.</div>`;
    }
    const others = detail.versions.filter((item) => item.version !== detail.version);
    const lines = lineDiff(this.baseContent, detail.content);
    return html`
      <div class="diff-bar">
        <label>
          Compare
          <select
            aria-label="Base version for diff"
            @change=${(event: Event) =>
              void this.loadDiffBase(detail, Number((event.target as HTMLSelectElement).value))}
          >
            ${others.map(
              (item) => html`<option
                value=${item.version}
                ?selected=${item.version === this.baseVersion}
              >
                v${item.version}${item.summary ? ` · ${item.summary}` : ""}
              </option>`,
            )}
          </select>
          → v${detail.version}
        </label>
      </div>
      ${this.diffError ? html`<p class="error">${this.diffError}</p>` : nothing}
      <div class="diff">
        ${lines.map(
          (line) => html`<div class="dl ${line.type}">
            <span class="ln">${line.oldLine ?? ""}</span>
            <span class="ln">${line.newLine ?? ""}</span>
            <span class="mark">${line.type === "add" ? "+" : line.type === "del" ? "−" : " "}</span>
            <span class="tx">${line.text || " "}</span>
          </div>`,
        )}
      </div>
    `;
  }

  render() {
    if (!store.itemId) {
      return html`<div class="empty">Select an artifact to view it.</div>`;
    }
    if (this.error && !this.current) {
      return html`<div class="pad">
        <button class="btn ghost" @click=${() => store.go("artifacts")}>← All artifacts</button>
        <p class="error">${this.error}</p>
      </div>`;
    }
    const detail = this.current;
    if (!detail) {
      return html`<div class="pad"><span class="spin"></span> Loading artifact…</div>`;
    }
    const viewingOlder = detail.version !== detail.current_version;
    const binary = detail.is_binary || isBinaryKind(detail.kind);
    const rawUrl = `/api/artifacts/${encodeURIComponent(detail.id)}/raw?version=${detail.version}`;
    return html`
      <div class="top">
        <div class="crumbs">
          <button class="btn ghost sm" @click=${() => store.go("artifacts")}>← Artifacts</button>
          <span class="pill">${KIND_LABELS[detail.kind]}${detail.language ? ` · ${detail.language}` : ""}</span>
          <button
            class="pill mono link-pill"
            title="Browse hub ${detail.hub}"
            @click=${() => store.openItem("files", detail.hub)}
          >
            ${detail.hub}/${detail.path}
          </button>
          <span class="pill">${formatBytes(detail.size)}</span>
          ${detail.conversation_id
            ? html`<button
                class="btn ghost sm"
                @click=${() => store.openChat(detail.conversation_id as string)}
              >
                Open thread
              </button>`
            : nothing}
        </div>
        <div class="title-row">
          <h1>${detail.title}</h1>
          <div class="ver-select">
            <select
              aria-label="Version"
              @change=${(event: Event) =>
                this.pickVersion(Number((event.target as HTMLSelectElement).value))}
            >
              ${detail.versions.map(
                (item) => html`<option value=${item.version} ?selected=${item.version === detail.version}>
                  v${item.version}${item.version === detail.current_version ? " (latest)" : ""} · ${age(item.created_at)}
                </option>`,
              )}
            </select>
          </div>
        </div>
        ${detail.summary ? html`<p class="summary">${detail.summary}</p>` : nothing}
        <div class="toolbar">
          ${binary
            ? nothing
            : html`<div class="seg" role="tablist" aria-label="View mode">
                ${(["preview", "source", "diff"] as const).map(
                  (tab) => html`<button
                    type="button"
                    role="tab"
                    aria-selected=${this.mode === tab}
                    @click=${() => this.pickMode(tab)}
                  >
                    ${tab === "preview" ? "Preview" : tab === "source" ? "Source" : "Diff"}
                  </button>`,
                )}
              </div>`}
          <div class="spacer"></div>
          <button class="btn primary sm" @click=${() => void store.askAboutArtifact(detail)}>
            ${icon("chat", 14)}Ask dash
          </button>
          ${viewingOlder
            ? html`<button class="btn sm" @click=${() => void this.restoreVersion()}>
                Restore v${detail.version}
              </button>`
            : nothing}
          ${binary
            ? nothing
            : html`<button class="btn sm" @click=${() => void this.copyContent()}>
                ${icon("copy", 14)}${this.copied ? "Copied" : "Copy"}
              </button>`}
          <a class="btn sm" href=${rawUrl} download>${icon("download", 14)}Download</a>
          <button
            class="btn ghost sm"
            aria-label=${this.fullscreen ? "Exit fullscreen" : "Fullscreen"}
            title=${this.fullscreen ? "Exit fullscreen (Esc)" : "Fullscreen"}
            @click=${() => (this.fullscreen = !this.fullscreen)}
          >
            ${icon(this.fullscreen ? "shrink" : "expand", 15)}
          </button>
          <button
            class="btn ${this.confirming ? "danger" : "ghost"} sm"
            @click=${() => void this.deleteArtifact()}
          >
            ${icon("trash", 14)}${this.confirming ? "Confirm" : ""}
          </button>
        </div>
        ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
      </div>
      <div class="stage">
        ${this.mode === "preview"
          ? this.renderPreview(detail)
          : this.mode === "source"
            ? this.renderLines(detail.content)
            : this.renderDiff(detail)}
      </div>
    `;
  }

  static styles = [
    base,
    controls,
    markdown,
    css`
      :host {
        display: flex;
        flex-direction: column;
        min-height: 100%;
        padding: var(--space-4) var(--space-5) var(--space-5);
        gap: var(--space-3);
      }
      :host([fullscreen]) {
        position: fixed;
        inset: 0;
        z-index: 80;
        background: var(--color-bg);
        overflow-y: auto;
      }
      .pad {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: var(--space-5);
        color: var(--color-text-muted);
      }
      .top {
        display: flex;
        flex-direction: column;
        gap: 8px;
        border-bottom: 1px solid var(--color-line);
        padding-bottom: var(--space-3);
      }
      .crumbs {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
      }
      .title-row {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 12px;
      }
      h1 {
        flex: 1;
        min-width: 200px;
        margin: 0;
        font-size: 22px;
        line-height: 1.2;
        font-weight: 650;
        letter-spacing: -0.02em;
      }
      .ver-select select {
        height: 32px;
        padding: 0 10px;
        border: 1px solid var(--color-line);
        border-radius: 8px;
        background: var(--color-surface);
        font-size: 13px;
      }
      .summary {
        margin: 0;
        font-size: 13.5px;
        color: var(--color-text-muted);
      }
      .toolbar {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px;
      }
      .spacer {
        flex: 1;
      }
      .sm {
        min-height: 32px;
        padding: 0 10px;
        font-size: 13px;
        text-decoration: none;
      }
      .seg {
        display: inline-flex;
        gap: 2px;
        padding: 3px;
        border-radius: 9px;
        background: var(--color-surface);
      }
      .seg button {
        height: 28px;
        padding: 0 11px;
        border: 0;
        border-radius: 7px;
        background: none;
        font-size: 13px;
        font-weight: 550;
        color: var(--color-text-muted);
      }
      .seg button[aria-selected="true"] {
        background: var(--color-bg);
        color: var(--color-text);
        box-shadow: 0 0 0 1px var(--color-line);
      }
      .stage {
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
      }
      .doc {
        max-width: 780px;
        line-height: 1.6;
        padding: 4px 0 var(--space-5);
      }
      .frame-wrap {
        flex: 1;
        display: flex;
        flex-direction: column;
        min-height: 62vh;
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        overflow: hidden;
        background: #ffffff;
      }
      .sandbox-bar {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 6px 12px;
        background: var(--color-surface);
        border-bottom: 1px solid var(--color-line);
        font-size: 12px;
        color: var(--color-text-muted);
      }
      .sandbox-bar a {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        color: var(--color-accent);
        text-decoration: none;
        font-weight: 600;
      }
      iframe {
        flex: 1;
        width: 100%;
        min-height: 60vh;
        border: 0;
        background: #ffffff;
      }
      .code-wrap {
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        background: var(--color-surface);
        overflow: auto;
      }
      .code {
        margin: 0;
        padding: 12px 0;
        list-style: none;
        counter-reset: line;
        font-family: var(--font-mono);
        font-size: 13px;
        line-height: 1.5;
      }
      .code li {
        counter-increment: line;
        display: flex;
        padding: 0 14px 0 0;
      }
      .code li::before {
        content: counter(line);
        width: 48px;
        flex: none;
        padding-right: 12px;
        text-align: right;
        color: var(--color-text-muted);
        user-select: none;
        opacity: 0.65;
      }
      .code li span {
        white-space: pre;
      }
      .table-wrap {
        overflow: auto;
        display: flex;
        flex-direction: column;
        gap: 8px;
      }
      table {
        border-collapse: collapse;
        width: 100%;
        font-size: 13.5px;
      }
      th,
      td {
        padding: 7px 10px;
        border: 1px solid var(--color-line);
        text-align: left;
      }
      th {
        background: var(--color-surface);
        font-weight: 600;
      }
      .diff-bar {
        margin-bottom: 10px;
        font-size: 13px;
        color: var(--color-text-muted);
      }
      .diff-bar select {
        height: 30px;
        margin: 0 6px;
        padding: 0 8px;
        border: 1px solid var(--color-line);
        border-radius: 7px;
        background: var(--color-surface);
        font-size: 13px;
      }
      .diff {
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        overflow: auto;
        font-family: var(--font-mono);
        font-size: 12.5px;
        line-height: 1.5;
      }
      .dl {
        display: flex;
        gap: 6px;
        padding: 0 10px;
        white-space: pre;
      }
      .dl.add {
        background: rgba(34, 197, 94, 0.14);
      }
      .dl.del {
        background: rgba(239, 68, 68, 0.14);
      }
      .dl .ln {
        width: 34px;
        flex: none;
        text-align: right;
        color: var(--color-text-muted);
        user-select: none;
        opacity: 0.7;
      }
      .dl .mark {
        width: 12px;
        flex: none;
        text-align: center;
        user-select: none;
      }
      .empty {
        padding: var(--space-5);
        color: var(--color-text-muted);
      }
      .link-pill {
        border: 0;
        cursor: pointer;
      }
      .link-pill:hover {
        background: var(--color-surface-strong);
        color: var(--color-text);
      }
      .media-wrap {
        display: flex;
        justify-content: center;
        align-items: center;
        padding: var(--space-4);
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        background: var(--color-surface);
        overflow: auto;
      }
      .media-wrap img {
        max-width: 100%;
        max-height: 75vh;
        object-fit: contain;
        border-radius: 6px;
      }
      .file-card {
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: 10px;
        max-width: 480px;
        padding: var(--space-5);
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        background: var(--color-surface);
      }
      .file-name {
        font-size: 14px;
        font-weight: 600;
        word-break: break-all;
      }
      .error {
        margin: 4px 0;
        color: var(--color-danger);
        font-size: 13.5px;
      }
    `,
  ];
}
