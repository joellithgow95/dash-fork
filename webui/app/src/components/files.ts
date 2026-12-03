import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";
import { unsafeHTML } from "lit/directives/unsafe-html.js";

import { api, describe } from "../api.ts";
import { formatBytes, formatJson, parseCsv } from "../artifacts.ts";
import { age } from "../format.ts";
import { icon } from "../icons.ts";
import { renderMarkdown } from "../markdown.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, markdown } from "../styles.ts";
import type {
  FileDiffResponse,
  FileLogEntry,
  FileTreeEntry,
  FileTreeResponse,
  HubInfo,
} from "../types.ts";

type FileMode = "preview" | "source" | "history";

type MediaKind = "markdown" | "html" | "svg" | "csv" | "json" | "image" | "pdf" | "text" | "binary";

function classifyFile(path: string, contentType: string | null): MediaKind {
  const ct = (contentType ?? "").toLowerCase();
  const lower = path.toLowerCase();
  if (ct.startsWith("text/markdown") || lower.endsWith(".md") || lower.endsWith(".markdown")) return "markdown";
  if (ct.startsWith("text/html") || lower.endsWith(".html") || lower.endsWith(".htm")) return "html";
  if (ct.startsWith("image/svg+xml") || lower.endsWith(".svg")) return "svg";
  if (ct.startsWith("text/csv") || lower.endsWith(".csv")) return "csv";
  if (ct.startsWith("application/json") || lower.endsWith(".json")) return "json";
  if (ct.startsWith("image/")) return "image";
  if (ct === "application/pdf" || lower.endsWith(".pdf")) return "pdf";
  if (ct.startsWith("text/")) return "text";
  return "binary";
}

function isTextMedia(kind: MediaKind): boolean {
  return kind !== "image" && kind !== "pdf" && kind !== "binary";
}

function entryName(path: string): string {
  const index = path.lastIndexOf("/");
  return index >= 0 ? path.slice(index + 1) : path;
}

@customElement("dash-files")
export class FilesBrowser extends LitElement {
  @state() private hubs: HubInfo[] = [];
  @state() private hubsLoaded = false;
  @state() private hubsError = "";
  @state() private activeHub = "";
  @state() private dirPath = "";
  @state() private tree: FileTreeResponse | null = null;
  @state() private treeError = "";
  @state() private selectedFile: FileTreeEntry | null = null;
  @state() private rev = "main";
  @state() private fileText = "";
  @state() private fileLoading = false;
  @state() private fileError = "";
  @state() private mode: FileMode = "preview";
  @state() private logEntries: FileLogEntry[] = [];
  @state() private logError = "";
  @state() private diffFrom = "";
  @state() private diffText = "";
  @state() private diffError = "";
  private syncedItemId = "";

  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void this.loadHubs();
  }

  protected updated(): void {
    if (store.view === "files" && store.itemId !== this.syncedItemId) {
      this.syncedItemId = store.itemId;
      if (store.itemId && store.itemId !== this.activeHub) {
        this.selectHub(store.itemId, false);
      }
    }
  }

  private async loadHubs(): Promise<void> {
    try {
      const hubs = await api<HubInfo[]>("/api/files");
      this.hubs = hubs;
      this.hubsError = "";
      const requested = store.itemId;
      const initial =
        (requested && hubs.some((hub) => hub.name === requested) ? requested : "") ||
        (this.activeHub && hubs.some((hub) => hub.name === this.activeHub) ? this.activeHub : "") ||
        hubs[0]?.name ||
        "";
      if (initial) this.selectHub(initial, false);
    } catch (error) {
      this.hubsError = describe(error);
    }
    this.hubsLoaded = true;
  }

  private selectHub(name: string, pushRoute = true): void {
    this.activeHub = name;
    this.dirPath = "";
    this.selectedFile = null;
    this.rev = "main";
    this.fileText = "";
    this.fileError = "";
    this.logEntries = [];
    this.diffFrom = "";
    this.diffText = "";
    this.diffError = "";
    this.syncedItemId = name;
    if (pushRoute && store.itemId !== name) store.openItem("files", name);
    void this.loadTree(name, "");
  }

  private async loadTree(hub: string, path: string): Promise<void> {
    this.dirPath = path;
    this.treeError = "";
    try {
      const qs = new URLSearchParams();
      if (path) qs.set("path", path);
      const query = qs.toString();
      const loaded = await api<FileTreeResponse>(
        `/api/files/${encodeURIComponent(hub)}/tree${query ? `?${query}` : ""}`,
      );
      if (this.activeHub === hub && this.dirPath === path) this.tree = loaded;
    } catch (error) {
      if (this.activeHub === hub) {
        this.tree = null;
        this.treeError = describe(error);
      }
    }
  }

  private openEntry(entry: FileTreeEntry): void {
    if (entry.type === "dir") {
      this.selectedFile = null;
      void this.loadTree(this.activeHub, entry.path);
      return;
    }
    if (entry.type === "symlink") return;
    this.selectedFile = entry;
    this.rev = "main";
    this.mode = "preview";
    this.diffFrom = "";
    this.diffText = "";
    this.diffError = "";
    void this.loadFile(this.activeHub, entry, "main");
    void this.loadLog(this.activeHub, entry.path);
  }

  private rawUrl(hub: string, path: string, rev: string): string {
    const qs = new URLSearchParams({ path, rev });
    return `/api/files/${encodeURIComponent(hub)}/raw?${qs.toString()}`;
  }

  private previewUrl(hub: string, path: string, rev: string): string {
    const qs = new URLSearchParams({ path, rev });
    return `/api/files/${encodeURIComponent(hub)}/preview?${qs.toString()}`;
  }

  private downloadLink(path: string, buttonClass: string) {
    const remote = this.hubs.some((hub) => hub.name === this.activeHub && hub.remote);
    if (remote) {
      const qs = new URLSearchParams({ path, rev: this.rev });
      const url = `/api/files/${encodeURIComponent(this.activeHub)}/original?${qs}`;
      return html`<a class=${buttonClass} href=${url} target="_blank" rel="noopener noreferrer">${icon("external", 14)}Open original</a>`;
    }
    return html`<a class=${buttonClass} href=${this.rawUrl(this.activeHub, path, this.rev)} download>${icon("download", 14)}Download</a>`;
  }

  private async loadFile(hub: string, entry: FileTreeEntry, rev: string): Promise<void> {
    const kind = classifyFile(entry.path, entry.content_type);
    this.fileError = "";
    this.fileText = "";
    if (entry.lfs || !isTextMedia(kind)) {
      this.fileLoading = false;
      return;
    }
    this.fileLoading = true;
    try {
      const response = await fetch(this.rawUrl(hub, entry.path, rev));
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const text = await response.text();
      if (this.selectedFile?.path === entry.path && this.rev === rev) this.fileText = text;
    } catch (error) {
      if (this.selectedFile?.path === entry.path) this.fileError = describe(error);
    } finally {
      if (this.selectedFile?.path === entry.path) this.fileLoading = false;
    }
  }

  private async loadLog(hub: string, path: string): Promise<void> {
    this.logError = "";
    try {
      const qs = new URLSearchParams({ path });
      const entries = await api<FileLogEntry[]>(`/api/files/${encodeURIComponent(hub)}/log?${qs.toString()}`);
      if (this.activeHub === hub && this.selectedFile?.path === path) this.logEntries = entries;
    } catch (error) {
      if (this.selectedFile?.path === path) this.logError = describe(error);
    }
  }

  private pickRev(rev: string): void {
    if (!this.selectedFile) return;
    this.rev = rev;
    this.diffFrom = "";
    this.diffText = "";
    void this.loadFile(this.activeHub, this.selectedFile, rev);
  }

  private async loadDiff(fromRev: string, toRev: string): Promise<void> {
    if (!this.selectedFile) return;
    this.diffFrom = fromRev;
    this.diffText = "";
    this.diffError = "";
    try {
      const qs = new URLSearchParams({ from: fromRev, path: this.selectedFile.path, to: toRev });
      const res = await api<FileDiffResponse>(`/api/files/${encodeURIComponent(this.activeHub)}/diff?${qs.toString()}`);
      if (this.diffFrom === fromRev) this.diffText = res.diff;
    } catch (error) {
      if (this.diffFrom === fromRev) this.diffError = describe(error);
    }
  }

  private renderLines(text: string) {
    const lines = text.split("\n");
    return html`<div class="code-wrap">
      <ol class="code">
        ${lines.map((line) => html`<li><span>${line || " "}</span></li>`)}
      </ol>
    </div>`;
  }

  private renderFileBody(entry: FileTreeEntry) {
    if (this.fileLoading) return html`<div class="pad"><span class="spin"></span> Loading…</div>`;
    if (this.fileError) return html`<p class="error">${this.fileError}</p>`;
    const kind = classifyFile(entry.path, entry.content_type);
    const raw = this.rawUrl(this.activeHub, entry.path, this.rev);
    if (this.mode === "history") return this.renderHistory(entry, kind);
    if (entry.lfs) {
      return html`<div class="file-card">
        <div class="mono">${entryName(entry.path)}</div>
        <div class="fine">${formatBytes(entry.size)}</div>
        ${this.downloadLink(entry.path, "btn primary sm")}
      </div>`;
    }
    if (this.mode === "source" && isTextMedia(kind)) return this.renderLines(this.fileText);
    if (kind === "image") {
      return html`<div class="media-wrap"><img src=${raw} alt=${entryName(entry.path)} /></div>`;
    }
    if (kind === "pdf") {
      return html`
        <div class="frame-wrap">
          <div class="sandbox-bar">
            <span>PDF · ${formatBytes(entry.size)}</span>
            <a href=${raw} target="_blank" rel="noopener noreferrer">${icon("external", 14)}Open tab</a>
          </div>
          <iframe title=${entryName(entry.path)} src=${raw}></iframe>
        </div>
      `;
    }
    if (kind === "binary") {
      return html`
        <div class="file-card">
          <div class="mono">${entry.path}</div>
          <div class="fine">${entry.content_type ?? "application/octet-stream"} · ${formatBytes(entry.size)}</div>
          ${this.downloadLink(entry.path, "btn primary sm")}
        </div>
      `;
    }
    if (kind === "markdown") {
      return html`<article class="doc md">${unsafeHTML(renderMarkdown(this.fileText))}</article>`;
    }
    if (kind === "html" || kind === "svg") {
      const src = this.previewUrl(this.activeHub, entry.path, this.rev);
      return html`
        <div class="frame-wrap">
          <div class="sandbox-bar">
            <span>Sandboxed preview (isolated origin)</span>
            <a href=${src} target="_blank" rel="noopener noreferrer">${icon("external", 14)}Open tab</a>
          </div>
          <iframe
            title=${entryName(entry.path)}
            sandbox="allow-scripts allow-forms allow-downloads"
            src=${src}
          ></iframe>
        </div>
      `;
    }
    if (kind === "csv") {
      const rows = parseCsv(this.fileText);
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
    if (kind === "json") {
      const { error, formatted } = formatJson(this.fileText);
      return html`
        ${error ? html`<p class="error">JSON parse error: ${error}</p>` : nothing}
        ${this.renderLines(formatted)}
      `;
    }
    return this.renderLines(this.fileText);
  }

  private renderHistory(entry: FileTreeEntry, kind: MediaKind) {
    const canDiff = isTextMedia(kind);
    return html`
      ${this.logError ? html`<p class="error">${this.logError}</p>` : nothing}
      ${!this.logEntries.length
        ? html`<div class="empty">No commit history found for ${entry.path}.</div>`
        : html`<div class="history">
            ${this.logEntries.map((item, idx) => {
              const previous = this.logEntries[idx + 1];
              const active = this.rev === item.rev || (this.rev === "main" && idx === 0);
              return html`<div class="hrow ${active ? "on" : ""}">
                <div class="hmain">
                  <span class="pill">v${item.version}</span>
                  <span class="pill mono">${item.rev.slice(0, 7)}</span>
                  <span class="pill">${item.status}</span>
                  <span class="hsum">${item.summary || "Commit"}</span>
                  <span class="fine">${age(item.time)}</span>
                </div>
                <div class="hact">
                  ${item.conversation_id
                    ? html`<button
                        class="btn ghost sm"
                        @click=${() => store.openChat(item.conversation_id as string)}
                      >
                        Thread
                      </button>`
                    : nothing}
                  ${item.status !== "deleted"
                    ? html`<button
                        class="btn sm"
                        @click=${() => {
                          this.mode = "preview";
                          this.pickRev(item.rev);
                        }}
                      >
                        View
                      </button>`
                    : nothing}
                  ${canDiff && previous
                    ? html`<button
                        class="btn ghost sm"
                        @click=${() => void this.loadDiff(previous.rev, item.rev)}
                      >
                        Diff vs v${previous.version}
                      </button>`
                    : nothing}
                </div>
              </div>`;
            })}
          </div>`}
      ${this.diffError ? html`<p class="error">${this.diffError}</p>` : nothing}
      ${this.diffText ? html`<pre class="patch">${this.diffText}</pre>` : nothing}
    `;
  }

  private renderBreadcrumbs() {
    const parts = this.dirPath ? this.dirPath.split("/") : [];
    return html`<div class="crumbs">
      <button class="crumb" @click=${() => void this.loadTree(this.activeHub, "")}>
        ${this.activeHub}
      </button>
      ${parts.map((part, idx) => {
        const target = parts.slice(0, idx + 1).join("/");
        return html`<span class="sep">/</span>
          <button class="crumb" @click=${() => void this.loadTree(this.activeHub, target)}>
            ${part}
          </button>`;
      })}
    </div>`;
  }

  render() {
    const activeInfo = this.hubs.find((hub) => hub.name === this.activeHub);
    const selected = this.selectedFile;
    const selectedKind = selected ? classifyFile(selected.path, selected.content_type) : null;
    return html`
      <div class="head">
        <div>
          <h1>Files</h1>
          <p class="lead">Browse git-backed hubs, wiki pages, and artifact repositories.</p>
        </div>
        <button
          class="btn ghost"
          aria-label="Refresh"
          @click=${() => {
            void this.loadHubs();
            if (this.activeHub) void this.loadTree(this.activeHub, this.dirPath);
          }}
        >
          ${icon("refresh", 15)}
        </button>
      </div>
      ${this.hubsError ? html`<p class="error">${this.hubsError}</p>` : nothing}
      ${this.hubsLoaded && !this.hubs.length && !this.hubsError
        ? html`<div class="empty">No hubs available. Configure the files sidecar and sandbox.</div>`
        : nothing}
      ${this.hubs.length
        ? html`
            <div class="hubs" role="tablist" aria-label="Hubs">
              ${this.hubs.map(
                (hub) => html`<button
                  type="button"
                  role="tab"
                  class="chip ${hub.name === this.activeHub ? "on" : ""}"
                  aria-selected=${hub.name === this.activeHub}
                  @click=${() => this.selectHub(hub.name)}
                >
                  ${icon("folder", 14)} ${hub.name}
                  ${hub.builtin ? html`<span class="tag">built-in</span>` : nothing}
                </button>`,
              )}
            </div>
            ${activeInfo?.summary ? html`<p class="fine hub-sum">${activeInfo.summary}</p>` : nothing}
            <div class="grid">
              <section class="tree-pane">
                ${this.renderBreadcrumbs()}
                ${this.treeError ? html`<p class="error">${this.treeError}</p>` : nothing}
                ${this.tree?.truncated
                  ? html`<p class="fine">Showing the first ${this.tree.entries.length} entries.</p>`
                  : nothing}
                <div class="entries">
                  ${this.dirPath
                    ? html`<button
                        class="entry"
                        @click=${() => {
                          const parent = this.dirPath.includes("/")
                            ? this.dirPath.slice(0, this.dirPath.lastIndexOf("/"))
                            : "";
                          void this.loadTree(this.activeHub, parent);
                        }}
                      >
                        <span class="etype">${icon("folder", 15)}</span>
                        <span class="ename">..</span>
                      </button>`
                    : nothing}
                  ${(this.tree?.entries ?? []).map(
                    (entry) => html`<button
                      class="entry ${selected?.path === entry.path ? "on" : ""} ${entry.type === "symlink" ? "muted" : ""}"
                      ?disabled=${entry.type === "symlink"}
                      @click=${() => this.openEntry(entry)}
                    >
                      <span class="etype">${icon(entry.type === "dir" ? "folder" : "doc", 15)}</span>
                      <span class="ename">${entryName(entry.path)}</span>
                      <span class="emeta">
                        ${entry.type === "dir"
                          ? "dir"
                          : entry.type === "symlink"
                            ? "symlink"
                            : formatBytes(entry.size)}
                      </span>
                    </button>`,
                  )}
                  ${this.tree && !this.tree.entries.length
                    ? html`<div class="empty">Empty directory.</div>`
                    : nothing}
                </div>
              </section>
              <section class="viewer-pane">
                ${selected
                  ? html`
                      <div class="vtop">
                        <div class="vhead">
                          <span class="mono vpath">${selected.path}</span>
                          <span class="pill">${formatBytes(selected.size)}</span>
                          ${this.logEntries.length
                            ? html`<select
                                aria-label="Revision"
                                @change=${(event: Event) =>
                                  this.pickRev((event.target as HTMLSelectElement).value)}
                              >
                                <option value="main" ?selected=${this.rev === "main"}>main (latest)</option>
                                ${this.logEntries
                                  .filter((item) => item.status !== "deleted")
                                  .map(
                                    (item) => html`<option
                                      value=${item.rev}
                                      ?selected=${this.rev === item.rev}
                                    >
                                      v${item.version} · ${item.rev.slice(0, 7)}
                                    </option>`,
                                  )}
                              </select>`
                            : nothing}
                        </div>
                        <div class="vbar">
                          <div class="seg" role="tablist" aria-label="File view mode">
                            <button
                              type="button"
                              role="tab"
                              aria-selected=${this.mode === "preview"}
                              @click=${() => (this.mode = "preview")}
                            >
                              Preview
                            </button>
                            ${selectedKind && !selected.lfs && isTextMedia(selectedKind)
                              ? html`<button
                                  type="button"
                                  role="tab"
                                  aria-selected=${this.mode === "source"}
                                  @click=${() => (this.mode = "source")}
                                >
                                  Source
                                </button>`
                              : nothing}
                            <button
                              type="button"
                              role="tab"
                              aria-selected=${this.mode === "history"}
                              @click=${() => (this.mode = "history")}
                            >
                              History (${this.logEntries.length})
                            </button>
                          </div>
                          <div class="spacer"></div>
                          ${this.downloadLink(selected.path, "btn sm")}
                        </div>
                      </div>
                      <div class="vbody">${this.renderFileBody(selected)}</div>
                    `
                  : html`<div class="empty">Select a file from ${this.activeHub} to inspect it.</div>`}
              </section>
            </div>
          `
        : nothing}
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
      .head {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: var(--space-3);
      }
      h1 {
        margin: 0 0 4px;
        font-size: var(--text-xl);
        font-weight: 600;
        letter-spacing: -0.025em;
      }
      .lead {
        margin: 0;
        color: var(--color-text-muted);
      }
      .hubs {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
      }
      .hub-sum {
        margin: 0;
      }
      .chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        height: 32px;
        padding: 0 12px;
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
      .tag {
        font-size: 11px;
        opacity: 0.8;
      }
      .grid {
        display: grid;
        grid-template-columns: minmax(220px, 300px) minmax(0, 1fr);
        gap: var(--space-4);
        flex: 1;
        min-height: 0;
      }
      @media (max-width: 900px) {
        .grid {
          grid-template-columns: minmax(0, 1fr);
        }
      }
      .tree-pane {
        display: flex;
        flex-direction: column;
        gap: 8px;
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        padding: 10px;
        background: var(--color-rail);
        min-height: 320px;
      }
      .crumbs {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 4px;
        padding-bottom: 6px;
        border-bottom: 1px solid var(--color-line);
        font-size: 13px;
      }
      .crumb {
        border: 0;
        padding: 2px 6px;
        border-radius: 6px;
        background: none;
        font-weight: 600;
      }
      .crumb:hover {
        background: var(--color-surface);
      }
      .sep {
        color: var(--color-text-muted);
      }
      .entries {
        display: flex;
        flex-direction: column;
        gap: 2px;
        overflow-y: auto;
      }
      .entry {
        display: flex;
        align-items: center;
        gap: 8px;
        width: 100%;
        padding: 7px 8px;
        border: 0;
        border-radius: 8px;
        background: none;
        text-align: left;
        font-size: 13.5px;
      }
      .entry:hover:not([disabled]),
      .entry.on {
        background: var(--color-surface);
      }
      .entry.on {
        box-shadow: inset 2px 0 0 var(--color-accent);
        font-weight: 600;
      }
      .entry.muted {
        color: var(--color-text-muted);
        cursor: default;
      }
      .etype {
        color: var(--color-text-muted);
      }
      .ename {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .emeta {
        font-size: 12px;
        color: var(--color-text-muted);
      }
      .viewer-pane {
        display: flex;
        flex-direction: column;
        gap: 12px;
        min-width: 0;
      }
      .vtop {
        display: flex;
        flex-direction: column;
        gap: 8px;
        padding-bottom: 10px;
        border-bottom: 1px solid var(--color-line);
      }
      .vhead {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
      }
      .vpath {
        font-size: 14px;
        font-weight: 600;
        word-break: break-all;
      }
      .vhead select {
        margin-left: auto;
        height: 30px;
        padding: 0 8px;
        border: 1px solid var(--color-line);
        border-radius: 7px;
        background: var(--color-surface);
        font-size: 13px;
      }
      .vbar {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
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
      .vbody {
        flex: 1;
        min-height: 0;
      }
      .doc {
        max-width: 780px;
        line-height: 1.6;
      }
      .frame-wrap {
        display: flex;
        flex-direction: column;
        min-height: 60vh;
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
        min-height: 58vh;
        border: 0;
        background: #ffffff;
      }
      .media-wrap {
        display: flex;
        justify-content: center;
        padding: var(--space-4);
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        background: var(--color-surface);
      }
      .media-wrap img {
        max-width: 100%;
        max-height: 70vh;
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
        width: 44px;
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
      .history {
        display: flex;
        flex-direction: column;
        border-top: 1px solid var(--color-line);
      }
      .hrow {
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 8px;
        padding: 10px 6px;
        border-bottom: 1px solid var(--color-line);
      }
      .hrow.on {
        background: var(--color-surface);
      }
      .hmain,
      .hact {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px;
      }
      .hsum {
        font-size: 13.5px;
      }
      .patch {
        margin-top: 12px;
        padding: 12px;
        border: 1px solid var(--color-line);
        border-radius: var(--radius-md);
        background: var(--color-surface);
        font-family: var(--font-mono);
        font-size: 12.5px;
        line-height: 1.5;
        overflow: auto;
      }
      .pad {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: var(--space-4);
        color: var(--color-text-muted);
      }
      .empty {
        padding: var(--space-4);
        color: var(--color-text-muted);
      }
      .error {
        margin: 4px 0;
        color: var(--color-danger);
        font-size: 13.5px;
      }
    `,
  ];
}
