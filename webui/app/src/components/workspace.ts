import { css, html, LitElement, nothing } from "lit";
import { customElement, property } from "lit/decorators.js";

import { registerPanel, WORKSPACE_PANEL } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base, controls } from "../styles.ts";
import type { MountKind, MountMode, Selection } from "../types.ts";

@customElement("dash-workspace")
export class Workspace extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  @property() chatId = "";

  private mounts(): Selection[] {
    return store.chat(this.chatId).mounts;
  }

  private find(kind: MountKind, name: string): Selection | undefined {
    return this.mounts().find((mount) => mount.kind === kind && mount.name === name);
  }

  private toggle(kind: MountKind, name: string): void {
    const current = this.mounts();
    const next = this.find(kind, name)
      ? current.filter((mount) => !(mount.kind === kind && mount.name === name))
      : [...current, { kind, name, mode: "ro" as MountMode }];
    void store.setMounts(this.chatId, next);
  }

  private writable(name: string, on: boolean): void {
    const mode: MountMode = on ? "rw" : "ro";
    const next = this.mounts().map((mount) =>
      mount.kind === "hub" && mount.name === name ? { ...mount, mode } : mount,
    );
    void store.setMounts(this.chatId, next);
  }

  render() {
    const { hubs, repos } = store.catalog;
    if (!this.chatId) {
      return html`<div class="empty">Open a thread to choose what it can see in its sandbox.</div>`;
    }
    if (hubs.length + repos.length === 0) {
      return html`<div class="empty">This server has no hubs or repositories to load.</div>`;
    }
    return html`
      <p class="lead">
        Choose what this conversation can see in its sandbox. Hubs are git repositories of notes at
        <span class="mono">hubs/&lt;name&gt;</span>; repositories are at
        <span class="mono">repos/&lt;name&gt;</span>.
      </p>
      ${hubs.length ? html`<h3>Hubs</h3>` : nothing}
      ${hubs.map((hub) => {
        const mount = this.find("hub", hub.name);
        return html`<div class="item">
          <label class="pick">
            <input type="checkbox" .checked=${Boolean(mount)} @change=${() => this.toggle("hub", hub.name)} />
            <span class="grow"
              ><span class="name">${hub.name}</span>
              ${hub.summary ? html`<span class="fine">${hub.summary}</span>` : nothing}
              ${hub.repos.length
                ? html`<span class="fine">Also loads ${hub.repos.join(", ")}</span>`
                : nothing}</span
            >
          </label>
          ${mount
            ? html`<label class="rw">
                <input
                  type="checkbox"
                  .checked=${mount.mode === "rw"}
                  @change=${(event: Event) =>
                    this.writable(hub.name, (event.target as HTMLInputElement).checked)}
                />
                Writable
              </label>`
            : nothing}
        </div>`;
      })}
      ${repos.length ? html`<h3>Repositories</h3>` : nothing}
      ${repos.map(
        (repo) => html`<div class="item">
          <label class="pick">
            <input
              type="checkbox"
              .checked=${Boolean(this.find("repo", repo.source))}
              @change=${() => this.toggle("repo", repo.source)}
            />
            <span class="grow"
              ><span class="name">${repo.source}</span>
              ${repo.summary ? html`<span class="fine">${repo.summary}</span>` : nothing}</span
            >
          </label>
        </div>`,
      )}
      <p class="fine note">
        Read-only stops accidents, not a determined agent: the sandbox user has sudo. Publishing a
        writable hub asks you first.
      </p>
      ${store.mountError ? html`<p class="error">${store.mountError}</p>` : nothing}
    `;
  }

  static styles = [
    base,
    controls,
    css`
      :host {
        display: block;
        height: 100%;
        padding: 12px 16px 20px;
        overflow-y: auto;
      }
      .empty {
        padding: 12px 0;
        font-size: 14px;
        color: var(--color-text-muted);
      }
      .lead {
        margin: 0 0 8px;
        font-size: 13px;
        color: var(--color-text-muted);
        line-height: 1.45;
      }
      h3 {
        margin: 14px 0 6px;
        font-size: 12px;
        font-weight: 600;
        color: var(--color-text-muted);
      }
      .item {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 8px 0;
        border-top: 1px solid var(--color-line);
      }
      .pick {
        flex: 1;
        min-width: 0;
        display: flex;
        align-items: flex-start;
        gap: 10px;
      }
      .grow {
        display: flex;
        flex-direction: column;
        gap: 2px;
        min-width: 0;
      }
      .name {
        font-weight: 600;
        overflow-wrap: anywhere;
      }
      .rw {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-size: 13px;
        white-space: nowrap;
      }
      input[type="checkbox"] {
        width: 20px;
        height: 20px;
        margin: 1px 0 0;
        accent-color: var(--color-accent);
        flex: none;
      }
      .note {
        margin: 12px 0 0;
      }
      .error {
        margin: 8px 0 0;
        font-size: 13px;
        color: var(--color-danger);
      }
    `,
  ];
}

registerPanel({
  defaultVisible: true,
  icon: "folder",
  id: WORKSPACE_PANEL,
  label: "Workspace",
  render: () => html`<dash-workspace .chatId=${store.paneId ?? ""}></dash-workspace>`,
});
