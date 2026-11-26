import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";

import { api, describe } from "../api.ts";
import { minutes } from "../format.ts";
import { icon } from "../icons.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, openRow, page } from "../styles.ts";
import { isBuiltIn, sourceRef } from "../source-ref.ts";
import type { DataSource } from "../types.ts";
import { builtinWhen, stamp } from "./common.ts";

export const EVERY = [15, 60, 360, 1440, 10080];

const HOSTS: Record<string, { kind: string; label: string }> = {
  "news.ycombinator.com": { kind: "hackernews", label: "Hacker News" },
  "bushwickdaily.com": { kind: "bushwick", label: "Bushwick Daily" },
};
const ATOM = { kind: "atom", label: "Atom feed" };
const WEB = { kind: "web", label: "Page" };

export function kindFor(url: string): { kind: string; label: string } {
  const { hostname, pathname } = new URL(url);
  if (pathname.endsWith(".atom")) return ATOM;
  return HOSTS[hostname.replace(/^www\./, "")] ?? WEB;
}

export function labelOf(kind: string): string {
  return [ATOM, WEB, ...Object.values(HOSTS)].find((known) => known.kind === kind)?.label ?? kind;
}

export const BUILT_IN_BADGE = "Built in · set in config";
export const BUILT_IN_NOTE =
  "The operator set this source in the chart (scrape.sources, or upstream.feed for the upstream releases feed), so it keeps running whatever is in the database. Change it there; it cannot be paused or removed here.";

export function sourceMeta(source: DataSource): string {
  const checked = source.checked_at
    ? `checked ${source.checked_at.slice(0, 16).replace("T", " ")}`
    : "not checked yet";
  const schedule = !source.enabled
    ? "paused"
    : source.every_minutes === null
      ? "every run"
      : `every ${minutes(source.every_minutes)}`;
  return [labelOf(source.kind), schedule, checked].join(" · ");
}

@customElement("dash-sources")
export class Sources extends LitElement {
  @state() private error = "";
  @state() private removing: string | null = null;

  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.sources.load();
  }

  private async add(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    const form = event.target as HTMLFormElement;
    const url = (form.elements.namedItem("url") as HTMLInputElement).value.trim();
    const every = Number((form.elements.namedItem("every") as HTMLSelectElement).value);
    try {
      await api("/api/sources", {
        method: "POST",
        body: { kind: kindFor(url).kind, target: url, every_minutes: every },
      });
      form.reset();
      await store.sources.load();
    } catch (error) {
      this.error = describe(error);
    }
  }

  private async toggle(source: DataSource): Promise<void> {
    if (source.id === null) return;
    try {
      await api(`/api/sources/${source.id}`, { method: "PATCH", body: { enabled: !source.enabled } });
      await store.sources.load();
    } catch (error) {
      this.error = describe(error);
    }
  }

  private async confirmRemove(source: DataSource): Promise<void> {
    if (source.id === null) return;
    if (this.removing !== sourceRef(source)) {
      this.removing = sourceRef(source);
      return;
    }
    this.removing = null;
    try {
      await api(`/api/sources/${source.id}`, { method: "DELETE" });
      await store.sources.load();
    } catch (error) {
      this.error = describe(error);
    }
  }

  /** The built-in job that fetches the pages: no page is checked more often than it runs. */
  private job() {
    const job = store.sourcesJob;
    if (!job) return nothing;
    return html`<p class="sub">
      ${job.name}: ${builtinWhen(job)}, next at ${stamp(job.next_run, "not reported")}. Each run
      fetches the pages whose own interval has passed, so none is checked more often than this.
    </p>`;
  }

  render() {
    return html`
      <h1>Sources</h1>
      <p class="lead">
        Dash checks each page on its schedule. Atom feeds, Hacker News and Bushwick Daily pages become
        one memory per new entry; any other page becomes a memory when its visible text changes.
      </p>
      ${this.job()}
      <form class="add" @submit=${this.add}>
        <input type="url" name="url" required placeholder="https://news.ycombinator.com/" aria-label="Page address" />
        <select name="every" aria-label="How often to check">
          ${EVERY.map((n) => html`<option value=${n} ?selected=${n === 60}>every ${minutes(n)}</option>`)}
        </select>
        <button class="btn primary" type="submit">${icon("plus", 15)}Add page</button>
      </form>
      ${this.error || store.sources.error
        ? html`<p class="error">${this.error || store.sources.error}</p>`
        : nothing}
      <div class="list">
        ${store.sources.loaded && !store.sources.items.length ? html`<div class="empty">No pages yet.</div>` : nothing}
        ${store.sources.items.map(
          (source) => html`<div class="row">
            <div class="grow">
              <button class="open" @click=${() => store.openItem("sources", sourceRef(source))}>
                ${source.target}
              </button>
              <div class="sub">${sourceMeta(source)}</div>
              ${isBuiltIn(source) ? html`<span class="pill">${BUILT_IN_BADGE}</span>` : nothing}
            </div>
            ${isBuiltIn(source)
              ? nothing
              : html`<button class="btn" @click=${() => this.toggle(source)}>
                    ${source.enabled ? "Pause" : "Resume"}
                  </button>
                  <button class="btn danger" @click=${() => this.confirmRemove(source)}>
                    ${this.removing === sourceRef(source) ? "Remove?" : "Remove"}
                  </button>`}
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
      .pill {
        margin-top: 6px;
      }
    `,
  ];
}
