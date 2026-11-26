import { css, html, LitElement, nothing } from "lit";
import { customElement, state } from "lit/decorators.js";
import { repeat } from "lit/directives/repeat.js";

import { icon } from "../icons.ts";
import { type PanelDefinition, panelDefinition } from "../panels.ts";
import { store, StoreController } from "../store.ts";
import { base } from "../styles.ts";
import { phoneSplit, visibleTools } from "../strip-state.ts";

const DRAG_THRESHOLD = 5;
const MOVES: Record<string, number> = { ArrowDown: 1, ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1 };

@customElement("dash-strip")
export class Strip extends LitElement {
  constructor() {
    super();
    new StoreController(this);
    this.addEventListener("keydown", (event) => this.escape(event));
  }

  @state() private dragging: string | null = null;
  @state() private choosing = false;
  @state() private more = false;
  private suppressClick = false;
  private refocus: string | null = null;

  private readonly closeOutside = (event: Event): void => {
    if (event.composedPath().includes(this)) return;
    this.choosing = false;
    this.more = false;
  };

  connectedCallback(): void {
    super.connectedCallback();
    document.addEventListener("pointerdown", this.closeOutside);
  }

  disconnectedCallback(): void {
    document.removeEventListener("pointerdown", this.closeOutside);
    super.disconnectedCallback();
  }

  private escape(event: KeyboardEvent): void {
    if (event.key !== "Escape" || !(this.choosing || this.more)) return;
    this.choosing = false;
    this.more = false;
    event.preventDefault();
  }

  private overTool(y: number): number {
    const tools = [...this.renderRoot.querySelectorAll<HTMLElement>(".bar .tool[data-tool]")];
    const at = tools.findIndex((tool) => y < tool.getBoundingClientRect().bottom);
    return at < 0 ? tools.length - 1 : at;
  }

  private press(event: PointerEvent, id: string): void {
    if (event.button !== 0 || !store.wide) return;
    const startY = event.clientY;
    let moved = false;
    const move = (next: PointerEvent) => {
      if (!moved && Math.abs(next.clientY - startY) < DRAG_THRESHOLD) return;
      moved = true;
      this.dragging = id;
      store.reorderTool(id, this.overTool(next.clientY));
    };
    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
      window.removeEventListener("pointercancel", stop);
      this.suppressClick = moved;
      this.dragging = null;
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
  }

  private choose(id: string): void {
    this.more = false;
    if (this.suppressClick) this.suppressClick = false;
    else store.toggleTool(id);
  }

  private key(event: KeyboardEvent, id: string): void {
    const step = MOVES[event.key];
    if (step === undefined) return;
    event.preventDefault();
    const shown = visibleTools(store.tools);
    if (event.altKey) {
      this.refocus = id;
      store.moveTool(id, step);
      return;
    }
    const next = shown[(shown.indexOf(id) + step + shown.length) % shown.length];
    if (next) this.renderRoot.querySelector<HTMLElement>(`.bar [data-tool="${next}"]`)?.focus();
  }

  protected updated(): void {
    if (!this.refocus) return;
    this.renderRoot.querySelector<HTMLElement>(`.bar [data-tool="${this.refocus}"]`)?.focus();
    this.refocus = null;
  }

  private marks(definition: PanelDefinition) {
    if (store.tools.active === definition.id) return nothing;
    const count = definition.badge?.(store) ?? 0;
    const pip = definition.pip?.(store) ?? "idle";
    return html`${pip === "idle" ? nothing : html`<i class="pip ${pip}"></i>`}
    ${count ? html`<i class="cnt">${count}</i>` : nothing}`;
  }

  private tool(id: string) {
    const definition = panelDefinition(id);
    if (!definition) return nothing;
    const active = store.tools.active === id;
    const shortcut = visibleTools(store.tools).indexOf(id) + 1;
    return html`<button
      class="tool ${active ? "on" : ""} ${this.dragging === id ? "dragging" : ""}"
      data-tool=${id}
      aria-label=${definition.label}
      aria-pressed=${active}
      @pointerdown=${(event: PointerEvent) => this.press(event, id)}
      @click=${() => this.choose(id)}
      @keydown=${(event: KeyboardEvent) => this.key(event, id)}
    >
      ${icon(definition.icon, 19)}${this.marks(definition)}
      <span class="tip">${definition.label}${shortcut <= 9 ? html`<kbd>Alt ${shortcut}</kbd>` : nothing}</span>
    </button>`;
  }

  private pick(id: string) {
    const definition = panelDefinition(id);
    if (!definition) return nothing;
    return html`<label class="pi">
      <input
        type="checkbox"
        .checked=${!store.tools.hidden.includes(id)}
        @change=${(event: Event) => store.setToolHidden(id, !(event.target as HTMLInputElement).checked)}
      />
      ${icon(definition.icon, 15)}${definition.label}
    </label>`;
  }

  private picker() {
    return html`<div class="pop" role="menu" aria-label="Choose tools">
      <div class="sub">Show in the strip</div>
      ${store.tools.order.map((id) => this.pick(id))}
    </div>`;
  }

  private sheetRow(id: string) {
    const definition = panelDefinition(id);
    if (!definition) return nothing;
    const count = definition.badge?.(store) ?? 0;
    return html`<button
      class="entry ${store.tools.active === id ? "on" : ""}"
      @click=${() => this.choose(id)}
    >
      ${icon(definition.icon, 18)}<span class="grow">${definition.label}</span>
      ${count ? html`<i class="cnt inline">${count}</i>` : nothing}
    </button>`;
  }

  private sheet(rest: string[]) {
    return html`<div class="sheet" role="dialog" aria-label="More tools">
      ${rest.map((id) => this.sheetRow(id))}
      ${rest.length ? html`<hr />` : nothing} ${this.picker()}
    </div>`;
  }

  render() {
    const shown = visibleTools(store.tools);
    const { bar, more } = phoneSplit(shown);
    const phone = !store.wide;
    const ids = phone ? bar : shown;
    const hiddenActive = phone && more.includes(store.tools.active ?? "");
    return html`
      <nav class="bar" aria-label="Tools">
        ${repeat(ids, (id) => id, (id) => this.tool(id))}
        <div class="sp"></div>
        <button
          class="tool plus ${hiddenActive || this.choosing || this.more ? "on" : ""}"
          aria-label=${phone ? "More tools" : "Choose tools"}
          aria-expanded=${phone ? this.more : this.choosing}
          @click=${() => (phone ? (this.more = !this.more) : (this.choosing = !this.choosing))}
        >
          ${icon(phone ? "more" : "plus", 18)}
          <span class="tip">${phone ? "More" : "Choose tools"}</span>
        </button>
        ${!phone && this.choosing ? this.picker() : nothing}
      </nav>
      ${phone && this.more ? this.sheet(more) : nothing}
    `;
  }

  static styles = [
    base,
    css`
      :host {
        display: block;
        position: relative;
        z-index: 55;
        background: var(--color-rail);
        border-left: 1px solid var(--color-line);
      }
      .bar {
        height: 100%;
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 4px;
        padding: calc(10px + var(--safe-top)) 0 10px;
      }
      .sp {
        flex: 1;
      }
      .tool {
        position: relative;
        flex: none;
        width: 38px;
        height: 38px;
        display: grid;
        place-items: center;
        border: 0;
        border-radius: 10px;
        background: none;
        color: var(--color-text-muted);
        touch-action: none;
        user-select: none;
      }
      .tool:hover {
        background: var(--color-surface);
        color: var(--color-text);
      }
      .tool.on {
        background: var(--color-surface-strong);
        color: var(--color-text);
      }
      .tool.on::before {
        content: "";
        position: absolute;
        right: -5px;
        top: 9px;
        bottom: 9px;
        width: 3px;
        border-radius: 3px;
        background: var(--color-accent);
      }
      .tool.dragging {
        opacity: 0.45;
      }
      .pip {
        position: absolute;
        top: 5px;
        right: 5px;
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: var(--color-accent);
        box-shadow: 0 0 0 2px var(--color-rail);
      }
      .pip.running {
        animation: pulse 1.2s ease-in-out infinite;
      }
      .pip.waiting {
        background: #e8890c;
      }
      @keyframes pulse {
        50% {
          opacity: 0.35;
        }
      }
      .cnt {
        position: absolute;
        top: 3px;
        right: 2px;
        min-width: 15px;
        height: 15px;
        padding: 0 3px;
        border-radius: 8px;
        display: grid;
        place-items: center;
        background: var(--color-accent);
        color: var(--color-accent-text);
        font-size: 10px;
        font-style: normal;
        font-weight: 700;
        box-shadow: 0 0 0 2px var(--color-rail);
      }
      .tip {
        position: absolute;
        right: 48px;
        top: 50%;
        transform: translateY(-50%);
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 4px 8px;
        border-radius: 7px;
        background: var(--color-text);
        color: var(--color-bg);
        font-size: 12px;
        font-weight: 600;
        white-space: nowrap;
        opacity: 0;
        pointer-events: none;
        transition: opacity 0.12s;
        z-index: 40;
      }
      .tip kbd {
        font: inherit;
        font-weight: 500;
        opacity: 0.6;
      }
      .tool:hover .tip,
      .tool:focus-visible .tip {
        opacity: 1;
      }
      .pop {
        position: absolute;
        right: 52px;
        bottom: 8px;
        width: 220px;
        padding: 6px;
        border-radius: 12px;
        background: var(--color-bg);
        box-shadow:
          0 0 0 1px var(--color-line),
          0 14px 30px -8px rgba(0, 0, 0, 0.35);
        z-index: 60;
      }
      .pop .sub {
        padding: 4px 8px 6px;
        font-size: var(--text-sm);
        color: var(--color-text-muted);
      }
      .pi {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 6px 8px;
        border-radius: 8px;
        font-size: 13.5px;
        cursor: pointer;
      }
      .pi:hover {
        background: var(--color-surface);
      }
      .pi input {
        width: 16px;
        height: 16px;
        margin: 0;
        accent-color: var(--color-accent);
      }
      .sheet {
        display: none;
      }
      @media (max-width: 799px) {
        :host {
          border-left: 0;
          border-top: 1px solid var(--color-line);
          height: calc(56px + var(--safe-bottom));
          padding: 0 var(--safe-right) var(--safe-bottom) var(--safe-left);
        }
        .bar {
          height: 56px;
          flex-direction: row;
          justify-content: space-around;
          padding: 6px 8px;
          gap: 0;
        }
        .sp,
        .tip {
          display: none;
        }
        .tool {
          width: 48px;
          height: 44px;
        }
        .tool.on::before {
          left: 10px;
          right: 10px;
          top: -7px;
          bottom: auto;
          height: 3px;
          width: auto;
        }
        .sheet {
          position: fixed;
          left: 8px;
          right: 8px;
          bottom: calc(60px + var(--safe-bottom));
          z-index: 60;
          display: block;
          max-height: 70vh;
          overflow-y: auto;
          padding: 6px;
          border-radius: 14px;
          background: var(--color-bg);
          box-shadow:
            0 0 0 1px var(--color-line),
            0 14px 30px -8px rgba(0, 0, 0, 0.35);
        }
        .sheet .pop {
          position: static;
          width: auto;
          padding: 0;
          box-shadow: none;
        }
        .entry {
          width: 100%;
          min-height: 44px;
          display: flex;
          align-items: center;
          gap: 12px;
          padding: 0 10px;
          border: 0;
          border-radius: 10px;
          background: none;
          font-size: 15px;
          text-align: left;
        }
        .entry.on {
          background: var(--color-surface-strong);
        }
        .entry .grow {
          flex: 1;
        }
        .cnt.inline {
          position: static;
          box-shadow: none;
        }
        hr {
          margin: 6px 8px;
          border: 0;
          border-top: 1px solid var(--color-line);
        }
        .pi {
          min-height: 40px;
          font-size: 15px;
        }
      }
    `,
  ];
}
