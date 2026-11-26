import { css, html, LitElement, nothing } from "lit";
import { customElement } from "lit/decorators.js";

import { dreamRuns } from "../runs.ts";
import { store, StoreController, type View } from "../store.ts";
import { base, controls, detail, page } from "../styles.ts";
import type { Builtin, BuiltinId } from "../types.ts";
import { SOURCES_JOB } from "../workflows.ts";
import { builtinWhen, chipStyles, stamp } from "./common.ts";
import "./thread-list.ts";

interface Explainer {
  chart: string;
  how: string;
  lastRun: string;
  link: { label: string; view: View };
}

const EXPLAINERS: Record<BuiltinId, Explainer> = {
  scrape: {
    chart: "scrape.schedule",
    how: "A Kubernetes CronJob runs `dash scrape` on this schedule. It fetches each data source that is due, queues every new item as an `update` job, and the worker stores it as a memory.",
    lastRun: "Last run is the last time a check found something new, not the last time the job ran.",
    link: { label: "Open Sources", view: "sources" },
  },
  dream: {
    chart: "wiki.schedule",
    how: "A Kubernetes CronJob runs `dash dream` on this schedule. The worker reads recent conversations and memories and folds what matters into the wiki, a git repository of markdown pages in the sandbox.",
    lastRun: "",
    link: { label: "Open the Wiki", view: "wiki" },
  },
};

function inlineCode(text: string) {
  return text.split("`").map((part, at) => (at % 2 ? html`<code>${part}</code>` : part));
}

@customElement("dash-builtin-detail")
export class BuiltinDetail extends LitElement {
  constructor() {
    super();
    new StoreController(this);
  }

  connectedCallback(): void {
    super.connectedCallback();
    void store.loadRoutines();
  }

  private facts(builtin: Builtin, explainer: Explainer) {
    return html`<dl class="facts">
      <dt>Schedule</dt>
      <dd>${builtinWhen(builtin)}</dd>
      <dt>Raw</dt>
      <dd><code>${builtin.schedule || "not reported"}</code></dd>
      <dt>Last run</dt>
      <dd>${stamp(builtin.last_run, "never")}</dd>
      <dt>Next run</dt>
      <dd>${stamp(builtin.next_run, "not reported")}</dd>
    </dl>
    ${explainer.lastRun ? html`<p class="sub">${explainer.lastRun}</p>` : nothing}`;
  }

  private runs(builtin: Builtin) {
    if (builtin.id === SOURCES_JOB) {
      return html`<h2>Runs</h2>
        <p class="how">
          This job makes no conversations. Its checks show on the
          <button class="link" @click=${() => store.go("timeline")}>Timeline</button>.
        </p>`;
    }
    return html`<h2>Runs</h2>
      <dash-thread-list
        .items=${dreamRuns(store.conversations)}
        .markers=${false}
        empty="No runs yet"
      ></dash-thread-list>`;
  }

  private body(builtin: Builtin) {
    const explainer = EXPLAINERS[builtin.id];
    return html`
      <h1>${builtin.name}<span class="chips"><span class="pill">Built in</span></span></h1>
      <p class="lead">${builtin.description}</p>
      <h2>How it works</h2>
      <p class="how">${inlineCode(explainer.how)}</p>
      ${this.facts(builtin, explainer)} ${this.runs(builtin)}
      <p class="notice">
        Set in the chart (<code>${explainer.chart}</code>); you can't change or delete it here.
      </p>
      <div class="actions">
        <button class="btn" @click=${() => store.openSection(explainer.link.view)}>${explainer.link.label}</button>
      </div>
    `;
  }

  render() {
    const builtin = store.builtins.find((item) => item.id === store.itemId);
    return html`
      <button class="btn ghost back" @click=${() => store.go("workflows")}>All workflows</button>
      ${builtin
        ? this.body(builtin)
        : store.routinesLoaded
          ? html`<h1>Built in</h1>
              <p class="lead">There is no built-in job ${store.itemId}.</p>`
          : nothing}
      ${store.routinesError ? html`<p class="error">${store.routinesError}</p>` : nothing}
    `;
  }

  static styles = [
    base,
    controls,
    page,
    detail,
    chipStyles,
    css`
      code {
        font-family: var(--font-mono, ui-monospace, monospace);
        font-size: 0.92em;
        padding: 1px 5px;
        border-radius: 5px;
        background: var(--color-surface);
      }
      .how {
        margin: 0 0 var(--space-4);
        line-height: 1.6;
      }
      .notice {
        margin: var(--space-4) 0 0;
        padding: 10px 12px;
        border-radius: 10px;
        background: var(--color-surface);
        color: var(--color-text-muted);
        font-size: 13.5px;
      }
      h2 {
        margin-top: var(--space-4);
      }
      .link {
        padding: 0;
        border: 0;
        background: none;
        color: var(--color-accent);
        font: inherit;
        text-decoration: underline;
        cursor: pointer;
      }
    `,
  ];
}
