import { css, html, LitElement, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { APPS_PANEL, registerPanel } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, page } from "../styles.ts";
import type { Connection, GitHubApp } from "../types.ts";

const NANGO_MODULE = "https://esm.sh/@nangohq/frontend@0.69";

interface NangoEvent {
  type: string;
}

interface NangoClient {
  openConnectUI(options: {
    baseURL?: string;
    apiURL?: string;
    onEvent: (event: NangoEvent) => void;
  }): void;
}

type NangoConstructor = new (options: { host?: string; connectSessionToken: string }) => NangoClient;

@customElement("dash-apps")
export class Apps extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  @property({ type: Boolean, reflect: true }) compact = false;
  @state() private connections: Connection[] = [];
  @state() private github: GitHubApp[] = [];
  @state() private error = "";
  @state() private loaded = false;

  connectedCallback(): void {
    super.connectedCallback();
    void this.load();
  }

  private async load(): Promise<void> {
    const errors: string[] = [];
    if (store.config.nango) {
      try {
        const { connections } = await api<{ connections: Connection[] }>("/api/connections");
        this.connections = connections;
      } catch (error) {
        errors.push(describe(error));
      }
    }
    try {
      this.github = (await api<{ apps: GitHubApp[] }>("/api/github")).apps;
    } catch (error) {
      errors.push(describe(error));
    }
    this.error = errors.join(" ");
    this.loaded = true;
  }

  private async connect(): Promise<void> {
    try {
      const { token } = await api<{ token: string }>("/api/connections/session", { method: "POST" });
      const { default: Nango } = (await import(NANGO_MODULE)) as {
        default: NangoConstructor;
      };
      const client = new Nango({ host: store.config.nango_host, connectSessionToken: token });
      client.openConnectUI({
        baseURL: store.config.nango_connect_url || undefined,
        apiURL: store.config.nango_host,
        onEvent: (event) => {
          if (event.type === "connect" || event.type === "close") void this.load();
        },
      });
    } catch (error) {
      this.error = describe(error);
    }
  }

  private async disconnect(connection: Connection): Promise<void> {
    try {
      await api(`/api/connections/${connection.provider_config_key}/${connection.connection_id}`, {
        method: "DELETE",
      });
      await this.load();
    } catch (error) {
      this.error = describe(error);
    }
  }

  private async sync(): Promise<void> {
    try {
      this.github = (await api<{ apps: GitHubApp[] }>("/api/github/sync", { method: "POST" })).apps;
    } catch (error) {
      this.error = describe(error);
    }
  }

  private async forget(app: GitHubApp): Promise<void> {
    try {
      await api(`/api/github/apps/${app.id}`, { method: "DELETE" });
      await this.load();
    } catch (error) {
      this.error = describe(error);
    }
  }

  private async createApp(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    const org = (new FormData(event.target as HTMLFormElement).get("org") as string).trim() || null;
    try {
      const { action, manifest } = await api<{ action: string; manifest: string }>(
        "/api/github/manifest",
        { method: "POST", body: { org } },
      );
      const form = document.createElement("form");
      form.method = "post";
      form.action = action;
      const field = document.createElement("input");
      field.type = "hidden";
      field.name = "manifest";
      field.value = manifest;
      form.append(field);
      document.body.append(form);
      form.submit();
    } catch (error) {
      this.error = describe(error);
    }
  }

  private connectedApps() {
    return store.config.nango
      ? html`<div class="actions">
            <button class="btn primary" @click=${this.connect}>Connect an app</button>
          </div>
          <div class="list">
            ${this.loaded && !this.connections.length
              ? html`<div class="empty">No apps connected yet.</div>`
              : nothing}
            ${this.connections.map(
              (connection) => html`<div class="row">
                <div class="grow">
                  ${connection.provider_config_key}
                  <div class="sub">
                    ${connection.provider} · ${connection.connection_id} · since
                    ${connection.created?.slice(0, 10) ?? "?"}
                  </div>
                </div>
                <button class="btn danger" @click=${() => this.disconnect(connection)}>Disconnect</button>
              </div>`,
            )}
          </div>`
      : html`<div class="empty">Nango is not configured.</div>`;
  }

  private compactView() {
    return html`
      ${this.error ? html`<p class="error">${this.error}</p>` : nothing} ${this.connectedApps()}
      <div class="more">
        <button class="btn" @click=${() => store.go("apps")}>GitHub Apps and more</button>
      </div>
    `;
  }

  render() {
    if (this.compact) return this.compactView();
    return html`
      <h1>Apps</h1>
      <p class="lead">
        GitHub and the other services Dash can use. Connected apps keep their OAuth tokens in Nango;
        the agent uses them from its sandbox.
      </p>
      ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
      <h2>Connected apps</h2>
      ${this.connectedApps()}
      <h2>GitHub Apps</h2>
      <div class="actions">
        <button class="btn" @click=${this.sync}>Sync installations</button>
      </div>
      <div class="list">
        ${this.loaded && !this.github.length ? html`<div class="empty">No GitHub Apps yet.</div>` : nothing}
        ${this.github.map(
          (app) => html`<div class="row">
            <div class="grow">
              <a href=${app.html_url} target="_blank" rel="noopener noreferrer">${app.name}</a>
              <div class="sub">
                ${app.owner} · app ${app.app_id} ·
                ${app.installations.map((i) => i.account).join(", ") || "not installed"}
              </div>
            </div>
            <a class="btn" href="${app.html_url}/installations/new">Install</a>
            <button class="btn ghost" @click=${() => this.forget(app)}>Forget</button>
          </div>`,
        )}
      </div>
      <form class="add" @submit=${this.createApp}>
        <input type="text" name="org" placeholder="Organization (blank for your account)" aria-label="Organization" />
        <button class="btn primary" type="submit">Create a GitHub App</button>
      </form>
    `;
  }

  static styles = [
    base,
    controls,
    page,
    css`
      :host([compact]) {
        max-width: none;
        margin: 0;
        padding: 12px 14px 20px;
        height: 100%;
        overflow-y: auto;
      }
      .more {
        margin: var(--space-4) 0 0;
      }
      .actions {
        margin: 0 0 var(--space-3);
      }
      a {
        color: inherit;
      }
      a.btn {
        text-decoration: none;
      }
    `,
  ];
}

registerPanel({
  defaultVisible: false,
  icon: "apps",
  id: APPS_PANEL,
  label: "Apps",
  render: () => html`<dash-apps compact></dash-apps>`,
});
