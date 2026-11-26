import { css, html, LitElement, nothing } from "lit";
import { customElement, query } from "lit/decorators.js";

import { icon } from "../icons.ts";
import { modeChoices } from "../modes.ts";
import { modelChoices } from "../models.ts";
import { eyeColor } from "../skin.ts";
import { PANE_DEFAULT, store, STRIP_WIDTH, StoreController, type View } from "../store.ts";
import { base } from "../styles.ts";
import { toolForDigit } from "../strip-state.ts";
import type { ChatMode } from "../types.ts";
import "./apps.ts";
import "./artifact-list.ts";
import "./artifact-view.ts";
import "./artifacts.ts";
import "./builtin-detail.ts";
import "./composer.ts";
import "./deck.ts";
import "./drawer.ts";
import "./files.ts";
import "./inbox-list.ts";
import "./memories.ts";
import "./memory-detail.ts";
import "./memory-list.ts";
import "./rail.ts";
import "./rule-detail.ts";
import "./rule-list.ts";
import "./rules.ts";
import "./source-detail.ts";
import "./source-list.ts";
import "./sources.ts";
import "./strip.ts";
import "./thread.ts";
import "./threads.ts";
import "./wiki-page.ts";
import "./wiki.ts";
import "./workflow-detail.ts";
import "./workflow-form.ts";
import "./workflow-list.ts";
import "./workflows.ts";
import "./workspace.ts";
import "./pet.ts";
import "./timeline.ts";
import type { Composer } from "./composer.ts";
import { isBuiltin, NEW_WORKFLOW } from "../workflows.ts";

const TAP_SLOP = 4;

const TITLES: Record<View, string> = {
  inbox: "Inbox",
  timeline: "Timeline",
  memories: "Memories",
  apps: "Apps",
  sources: "Sources",
  rules: "Approval rules",
  wiki: "Wiki",
  artifacts: "Artifacts",
  files: "Files",
  workflows: "Workflows",
  threads: "Threads",
};

@customElement("dash-app")
export class App extends LitElement {
  @query("dash-composer") private composer?: Composer;

  constructor() {
    super();
    new StoreController(this);
    window.addEventListener("keydown", (event) => this.shortcut(event));
    this.addEventListener("dash-new", () => {
      store.about = false;
      store.go("inbox");
      if (store.paneId) store.closePane();
      void this.updateComplete.then(() => this.composer?.focusInput());
    });
  }

  private shortcut(event: KeyboardEvent): void {
    if (event.isComposing) return;
    if (event.key === "Escape" && !event.defaultPrevented && store.drawerOpen) {
      store.closeTool();
      return;
    }
    if ((event.metaKey || event.ctrlKey) && !event.altKey && event.code === "KeyB" && store.wide) {
      event.preventDefault();
      store.toggleRail();
      return;
    }
    const digit = /^Digit([1-9])$/.exec(event.code)?.[1];
    if (!event.altKey || event.metaKey || event.ctrlKey || !digit) return;
    const id = toolForDigit(store.tools, Number(digit));
    if (!id) return;
    event.preventDefault();
    store.toggleTool(id);
  }

  connectedCallback(): void {
    super.connectedCallback();
    const viewport = window.visualViewport;
    const fit = () => {
      const height = viewport?.height ?? window.innerHeight;
      document.documentElement.style.setProperty("--app-height", `${height}px`);
      window.scrollTo(0, 0);
    };
    viewport?.addEventListener("resize", fit);
    fit();
    void store.boot();
  }

  protected updated(): void {
    this.toggleAttribute("drawer-open", store.drawerOpen);
    this.toggleAttribute("rail-collapsed", store.railCollapsed);
    this.style.setProperty("--pane-width", `${store.paneWidth}px`);
    this.style.setProperty("--rail-w", `${store.railWidth}px`);
    this.toggleAttribute("rail-open", store.railOpen);
    const root = document.documentElement;
    if (store.theme === "auto") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", store.theme);
    root.style.setProperty("--dash-skin", store.skin.color);
    root.style.setProperty("--dash-eye", eyeColor(store.skin.color));
  }

  private center() {
    switch (store.view) {
      case "inbox":
        return html`<dash-deck></dash-deck>`;
      case "timeline":
        return html`<dash-timeline></dash-timeline>`;
      case "memories":
        return store.itemId ? html`<dash-memory-detail></dash-memory-detail>` : html`<dash-memories></dash-memories>`;
      case "apps":
        return html`<dash-apps></dash-apps>`;
      case "sources":
        return store.itemId ? html`<dash-source-detail></dash-source-detail>` : html`<dash-sources></dash-sources>`;
      case "rules":
        return store.itemId ? html`<dash-rule-detail></dash-rule-detail>` : html`<dash-rules></dash-rules>`;
      case "workflows":
        return this.workflow();
      case "wiki":
        return html`<dash-wiki-page></dash-wiki-page>`;
      case "artifacts":
        return store.itemId
          ? html`<dash-artifact-view></dash-artifact-view>`
          : html`<dash-artifacts></dash-artifacts>`;
      case "files":
        return html`<dash-files></dash-files>`;
      case "threads":
        return html`<dash-threads></dash-threads>`;
    }
  }

  private workflow() {
    if (!store.itemId) return html`<dash-workflows></dash-workflows>`;
    if (store.itemId === NEW_WORKFLOW) return html`<dash-workflow-form></dash-workflow-form>`;
    if (isBuiltin(store.itemId)) return html`<dash-builtin-detail></dash-builtin-detail>`;
    return html`<dash-workflow-detail></dash-workflow-detail>`;
  }

  private drag(event: PointerEvent, move: (x: number) => void, tap?: () => void): void {
    event.preventDefault();
    const grip = event.currentTarget as HTMLElement;
    const start = event.clientX;
    let moved = false;
    grip.setPointerCapture(event.pointerId);
    const track = (next: PointerEvent) => {
      if (!moved && Math.abs(next.clientX - start) < TAP_SLOP) return;
      moved = true;
      move(next.clientX);
    };
    const stop = (end: PointerEvent) => {
      grip.removeEventListener("pointermove", track);
      grip.removeEventListener("pointerup", stop);
      grip.removeEventListener("pointercancel", stop);
      this.toggleAttribute("resizing", false);
      if (!moved && end.type === "pointerup") tap?.();
    };
    this.toggleAttribute("resizing", true);
    grip.addEventListener("pointermove", track);
    grip.addEventListener("pointerup", stop);
    grip.addEventListener("pointercancel", stop);
  }

  private nudge(event: KeyboardEvent): void {
    const step = event.shiftKey ? 80 : 24;
    if (event.key === "ArrowLeft") store.setPaneWidth(store.paneWidth + step);
    else if (event.key === "ArrowRight") store.setPaneWidth(store.paneWidth - step);
    else return;
    event.preventDefault();
  }

  private nudgeRail(event: KeyboardEvent): void {
    const step = event.shiftKey ? 80 : 24;
    if (event.key === "ArrowLeft") store.dragRail(store.railWidth - step);
    else if (event.key === "ArrowRight") store.dragRail(store.railWidth + step);
    else return;
    event.preventDefault();
  }

  render() {
    const selected = store.selected;
    const about = store.about && store.view === "inbox" && selected ? selected.title : "";
    return html`
      <dash-rail></dash-rail>
      <main>
        <div class="bar">
          <button class="menu" aria-label="Open navigation" @click=${() => store.openRail()}>
            ${icon("menu", 18)}
          </button>
          <span class="tab">${TITLES[store.view]}</span>
          ${store.view === "inbox"
            ? html`<button class="switch" @click=${() => store.go("timeline")}>
                ${icon("pulse", 14)}Timeline
              </button>`
            : html`<button class="switch ${store.needCount ? "need" : ""}" @click=${() => store.go("inbox")}>
                ${store.needCount ? `${store.needCount} need you` : "Inbox"}
              </button>`}
        </div>
        <div class="scroll">${this.center()}</div>
        ${store.view === "inbox"
          ? html`<dash-composer
              .placeholder=${about ? "Ask about this card" : "Ask dash, or start a new task"}
              about-label=${about}
              .modeChoices=${modeChoices(store.allowSkip)}
              modeValue=${store.talkMode}
              .modelChoices=${modelChoices(store.models)}
              modelValue=${store.talkModel}
              @dash-mode-change=${(event: CustomEvent<ChatMode>) => void store.pickTalkMode(event.detail)}
              @dash-model-change=${(event: CustomEvent<string>) => void store.pickTalkModel(event.detail)}
              @dash-send=${(event: CustomEvent<string>) => void store.talk(event.detail)}
              @dash-about-clear=${() => {
                store.about = false;
                store.emit();
              }}
            ></dash-composer>`
          : nothing}
      </main>
      <dash-drawer></dash-drawer>
      <dash-strip></dash-strip>
      ${store.drawerOpen
        ? html`<div
            class="grip"
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize drawer"
            aria-valuenow=${store.paneWidth}
            tabindex="0"
            @pointerdown=${(event: PointerEvent) =>
              this.drag(event, (x) => store.setPaneWidth(window.innerWidth - STRIP_WIDTH - x))}
            @keydown=${(event: KeyboardEvent) => this.nudge(event)}
            @dblclick=${() => store.setPaneWidth(PANE_DEFAULT)}
          ></div>`
        : nothing}
      <div
        class="rgrip"
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize sidebar, click to collapse"
        title="Drag to resize, click to collapse (Ctrl/Cmd+B)"
        aria-valuenow=${store.railWidth}
        tabindex="0"
        @pointerdown=${(event: PointerEvent) => this.drag(
            event,
            (x) => store.dragRail(x),
            () => store.toggleRail(),
          )}
        @keydown=${(event: KeyboardEvent) => this.nudgeRail(event)}
        @dblclick=${() => store.resetRail()}
      ></div>
      <div class="scrim" @click=${() => store.closeOverlays()}></div>
    `;
  }

  static styles = [
    base,
    css`
      :host {
        display: grid;
        grid-template-columns: var(--rail-w, 256px) minmax(0, 1fr) 0 48px;
        grid-template-rows: minmax(0, 1fr);
        height: var(--app-height, 100dvh);
        background: var(--color-bg);
        transition: grid-template-columns 0.18s var(--ease-out);
      }
      :host([drawer-open]) {
        grid-template-columns: var(--rail-w, 256px) minmax(0, 1fr) var(--pane-width, 440px) 48px;
      }
      :host([resizing]) {
        transition: none;
        cursor: col-resize;
        user-select: none;
      }
      dash-rail {
        grid-column: 1;
        grid-row: 1;
        border-right: 1px solid var(--color-line);
      }
      main {
        grid-column: 2;
        grid-row: 1;
        display: flex;
        flex-direction: column;
        min-width: 0;
        min-height: 0;
        padding-top: var(--safe-top);
      }
      dash-drawer {
        grid-column: 3;
        grid-row: 1;
        display: none;
        min-width: 0;
        border-left: 1px solid var(--color-line);
      }
      :host([drawer-open]) dash-drawer {
        display: flex;
      }
      dash-strip {
        grid-column: 4;
        grid-row: 1;
        width: 48px;
        min-height: 0;
      }
      .bar {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 14px var(--space-5) 0;
      }
      .menu {
        display: none;
        width: 38px;
        height: 38px;
        border: 0;
        border-radius: 10px;
        place-items: center;
        background: var(--color-bg);
        box-shadow: 0 0 0 1px var(--color-line);
      }
      .tab {
        height: 32px;
        padding: 0 12px;
        border-radius: 8px;
        display: inline-flex;
        align-items: center;
        background: var(--color-surface);
        font-weight: 550;
        font-size: 14px;
      }
      .switch {
        margin-left: auto;
        height: 32px;
        padding: 0 12px;
        border: 0;
        border-radius: var(--radius-pill);
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: var(--color-surface);
        color: var(--color-text);
        font-size: 13px;
        font-weight: 600;
      }
      .switch.need {
        background: var(--color-accent-soft);
        color: var(--color-accent);
      }
      .scroll {
        flex: 1;
        min-height: 0;
        overflow-y: auto;
        overscroll-behavior: contain;
        scrollbar-width: thin;
      }
      .grip,
      .rgrip {
        position: fixed;
        top: 0;
        bottom: 0;
        width: 8px;
        z-index: 60;
        cursor: col-resize;
        touch-action: none;
      }
      .grip {
        right: calc(48px + min(var(--pane-width, 440px), 100vw - 48px) - 4px);
      }
      .rgrip {
        left: calc(var(--rail-w, 256px) - 4px);
        z-index: 46;
      }
      .grip::after,
      .rgrip::after {
        content: "";
        position: absolute;
        top: 0;
        bottom: 0;
        left: 3px;
        width: 2px;
        background: transparent;
        transition: background 0.15s ease;
      }
      .grip:hover::after,
      .grip:focus-visible::after,
      .rgrip:hover::after,
      .rgrip:focus-visible::after,
      :host([resizing]) .grip::after,
      :host([resizing]) .rgrip::after {
        background: var(--color-accent);
      }
      .scrim {
        display: none;
      }
      @media (max-width: 1199px) {
        dash-drawer {
          position: fixed;
          top: 0;
          right: 48px;
          bottom: 0;
          width: min(var(--pane-width, 440px), 100vw - 48px);
          height: var(--app-height, 100dvh);
          z-index: 50;
          box-shadow: -12px 0 28px -16px rgba(0, 0, 0, 0.3);
          animation: drawer-in 0.22s var(--ease-out);
        }
        .scrim {
          display: block;
          position: fixed;
          inset: 0;
          z-index: 40;
          background: var(--color-scrim);
          opacity: 0;
          visibility: hidden;
          transition:
            opacity 0.2s ease,
            visibility 0s 0.2s;
        }
        :host([drawer-open]) .scrim,
        :host([rail-open]) .scrim {
          opacity: 1;
          visibility: visible;
          transition: opacity 0.2s ease;
        }
      }
      @keyframes drawer-in {
        from {
          transform: translateX(24px);
          opacity: 0;
        }
      }
      @media (max-width: 799px) {
        :host,
        :host([drawer-open]) {
          grid-template-columns: minmax(0, 1fr);
          grid-template-rows: minmax(0, 1fr) auto;
        }
        main,
        dash-drawer,
        dash-strip {
          grid-column: 1;
        }
        dash-strip {
          grid-row: 2;
          width: auto;
        }
        dash-rail {
          position: fixed;
          top: 0;
          bottom: 0;
          left: 0;
          width: min(300px, 86vw);
          z-index: 50;
          transform: translateX(-102%);
          transition: transform 0.28s var(--ease-out);
        }
        :host([rail-open]) dash-rail {
          transform: none;
        }
        dash-drawer {
          /* Size from --app-height (the visual viewport) rather than pinning
             the bottom: a fixed bottom edge stays behind the on-screen
             keyboard, which hides the composer while typing. */
          inset: 0 0 auto 0;
          width: auto;
          height: calc(var(--app-height, 100dvh) - 56px - var(--safe-bottom));
          z-index: 35;
          border-left: 0;
          box-shadow: none;
        }
        :host([drawer-open]) .scrim {
          opacity: 0;
          visibility: hidden;
        }
        :host([drawer-open][rail-open]) .scrim {
          opacity: 1;
          visibility: visible;
        }
        .menu {
          display: grid;
        }
        .grip,
        .rgrip {
          display: none;
        }
        .bar {
          padding: 12px var(--space-4) 0;
        }
      }
      @media (prefers-reduced-motion: reduce) {
        * {
          transition-duration: 0.01ms !important;
        }
        dash-drawer {
          animation: none;
        }
      }
    `,
  ];
}
