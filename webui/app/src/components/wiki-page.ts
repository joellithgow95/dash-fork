import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";
import { unsafeHTML } from "lit/directives/unsafe-html.js";

import { api, describe } from "../api.ts";
import { renderMarkdown } from "../markdown.ts";
import { WIKI_PANEL } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base, controls, markdown, page } from "../styles.ts";
import type { WikiPage } from "../types.ts";

const PAGE_LINK = /^([A-Za-z0-9_-]+)\.md$/;

@customElement("dash-wiki-page")
export class WikiPageView extends LitElement {
  @state() private current: WikiPage | null = null;
  @state() private error = "";
  private shown = "";

  constructor() {
    super();
    new StoreController(this);
  }

  protected updated(): void {
    const name = store.itemId;
    if (name === this.shown) return;
    this.shown = name;
    this.current = null;
    this.error = "";
    if (name) void this.load(name);
  }

  private async load(name: string): Promise<void> {
    try {
      const loaded = await api<WikiPage>(`/api/wiki/${encodeURIComponent(name)}`);
      if (store.itemId === name) this.current = loaded;
    } catch (error) {
      if (store.itemId === name) this.error = describe(error);
    }
  }

  private follow(event: MouseEvent): void {
    const link = (event.target as HTMLElement).closest("a");
    const target = PAGE_LINK.exec(link?.getAttribute("href") ?? "")?.[1];
    if (!target) return;
    event.preventDefault();
    store.openItem("wiki", target);
  }

  render() {
    if (!store.itemId) {
      return html`
        <h1>Wiki</h1>
        <p class="lead">Choose a page from the Wiki panel.</p>
        <button class="btn" @click=${() => store.openTool(WIKI_PANEL)}>Open the Wiki panel</button>
      `;
    }
    return html`
      <h1>${this.current?.title ?? store.itemId}</h1>
      ${this.current
        ? html`<p class="sub">${this.current.name}.md · updated ${this.current.updated_at.slice(0, 10)}</p>`
        : nothing}
      ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
      ${this.current
        ? html`<div class="md" @click=${(event: MouseEvent) => this.follow(event)}>
            ${unsafeHTML(renderMarkdown(this.current.content))}
          </div>`
        : nothing}
    `;
  }

  static styles = [
    base,
    controls,
    page,
    markdown,
    css`
      .sub {
        margin: 0 0 var(--space-4);
        color: var(--color-text-muted);
        font-size: var(--text-sm);
      }
      .md > h1:first-child {
        display: none;
      }
      .md h1,
      .md h2,
      .md h3 {
        margin: 1.3em 0 0.4em;
        line-height: 1.25;
      }
    `,
  ];
}
