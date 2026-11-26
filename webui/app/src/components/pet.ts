import { css, html, LitElement, nothing, type PropertyValues } from "lit";
import { customElement, state } from "lit/decorators.js";

import { BUDDY_WORKING, buddyLine, type BuddyState } from "../buddy.ts";
import type { ClayDash } from "../clay.ts";
import { PET_PANEL, registerPanel } from "../panels.ts";
import { energyFill, jobsFill, nextAction, type PulseAction } from "../pulse.ts";
import { BUDDY_COLORS, eyeColor } from "../skin.ts";
import { store, StoreController } from "../store.ts";
import { base } from "../styles.ts";
import "./buddy.ts";

const CHEER_MS = 1800;

type Stage = "loading" | "clay" | "flat";

@customElement("dash-pet")
export class Pet extends LitElement {
  @state() private stage: Stage = "loading";
  private clay: ClayDash | null = null;
  private shown: BuddyState = "idle";
  private cheer = 0;

  constructor() {
    super();
    new StoreController(this);
  }

  protected firstUpdated(): void {
    void this.load();
  }

  private async load(): Promise<void> {
    const host = this.renderRoot.querySelector<HTMLElement>(".stage");
    if (!host) return;
    try {
      const { mountClay } = await import("../clay.ts");
      this.clay = mountClay(host);
      this.clay.setState(store.buddy);
      this.stage = "clay";
      this.sync();
    } catch {
      this.stage = "flat";
    }
  }

  protected updated(_changed: PropertyValues<this>): void {
    this.sync();
  }

  private sync(): void {
    const next = store.buddy;
    if (next === "idle" && BUDDY_WORKING.includes(this.shown)) {
      window.clearTimeout(this.cheer);
      this.clay?.setState("done");
      this.cheer = window.setTimeout(() => this.clay?.setState(store.buddy), CHEER_MS);
    } else if (next !== this.shown) {
      this.clay?.setState(next);
    }
    this.shown = next;
    this.clay?.setOh(store.ohStage);
    this.clay?.setRoam(store.critter === "fish");
    const { color } = store.skin;
    this.clay?.setSkin(color, eyeColor(color));
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    window.clearTimeout(this.cheer);
    this.clay?.dispose();
    this.clay = null;
    this.stage = "loading";
  }

  connectedCallback(): void {
    super.connectedCallback();
    if (this.hasUpdated && !this.clay) void this.load();
  }

  private go(action: PulseAction): void {
    if (action.kind === "new") {
      this.dispatchEvent(new Event("dash-new", { bubbles: true, composed: true }));
      return;
    }
    if (action.chatId) store.openChat(action.chatId);
    else store.go("inbox");
  }

  private meter(label: string, value: string, fill: number) {
    return html`<div class="meter" role="meter" aria-label=${label} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${Math.round(fill * 100)}>
      <div class="meter-head"><span>${label}</span><b>${value}</b></div>
      <i style="--fill:${Math.round(fill * 100)}%"></i>
    </div>`;
  }

  private hud() {
    const active = store.skin.color;
    return html`<div class="hud" @click=${(event: Event) => event.stopPropagation()}>
      <div class="swatches" role="group" aria-label="Dash colour">
        ${BUDDY_COLORS.map(
          ([name, swatch]) => html`<button
            class="swatch"
            style="background:${swatch}"
            title=${name}
            aria-label="${name}"
            aria-pressed=${active === swatch}
            @click=${() => store.setSkin({ color: swatch })}
          ></button>`,
        )}
      </div>
    </div>`;
  }

  render() {
    const queue = store.queue;
    const free = queue ? Math.max(0, queue.workers - queue.in_flight) : 0;
    const energyText = store.queueOffline || !queue ? "Offline" : `${free} of ${queue.workers} free`;
    const action = nextAction({
      needChat: store.groups.find((group) => group.needs)?.chatId ?? null,
      needs: store.needCount,
      runningChat: store.conversations.find((conversation) => store.isRunning(conversation.id))?.id ?? null,
    });
    return html`
      <div class="stage ${this.stage}" @click=${() => store.poke()}>
        ${this.stage === "clay"
          ? nothing
          : html`<dash-buddy .state=${store.buddy} size="150"></dash-buddy>`}
        ${this.hud()}
      </div>
      <p class="now" role="status">${buddyLine(store.buddy, "Dash")}</p>
      <div class="meters">
        ${this.meter("Energy", energyText, energyFill(queue, store.queueOffline))}
        ${this.meter("Jobs today", String(store.touchedToday), jobsFill(store.touchedToday))}
      </div>
      <button class="go" @click=${() => this.go(action)}>${action.label}</button>
    `;
  }

  static styles = [
    base,
    css`
      :host {
        display: flex;
        flex-direction: column;
        gap: var(--space-3);
        padding: var(--space-3) var(--space-4) var(--space-5);
      }
      .stage {
        position: relative;
        aspect-ratio: 5 / 4;
        border-radius: 18px;
        overflow: hidden;
        display: grid;
        place-items: center;
        cursor: pointer;
        background: radial-gradient(120% 90% at 50% 100%, var(--color-surface-strong), var(--color-surface) 60%);
      }
      .stage canvas {
        position: absolute;
        inset: 0;
        width: 100% !important;
        height: 100% !important;
      }
      .hud {
        position: absolute;
        inset: 8px;
        z-index: 1;
        display: flex;
        justify-content: flex-end;
        align-items: flex-start;
        pointer-events: none;
      }
      .swatches {
        display: flex;
        gap: 4px;
        padding: 4px;
        border-radius: 999px;
        pointer-events: auto;
        background: color-mix(in srgb, var(--color-bg) 62%, transparent);
        backdrop-filter: blur(8px);
      }
      .swatches {
        flex-direction: column;
        gap: 6px;
        padding: 7px 5px;
      }
      .swatch {
        width: 16px;
        height: 16px;
        padding: 0;
        border: 2px solid var(--color-bg);
        border-radius: 50%;
        box-shadow: 0 0 0 1px var(--color-line);
      }
      .swatch[aria-pressed="true"] {
        box-shadow: 0 0 0 2px var(--color-text);
      }
      .now {
        margin: 0;
        font-weight: 650;
        font-size: var(--text-lg);
      }
      .meters {
        display: grid;
        gap: var(--space-3);
      }
      .meter {
        display: flex;
        flex-direction: column;
        gap: 4px;
        font-size: var(--text-sm);
        color: var(--color-text-muted);
      }
      .meter-head {
        display: flex;
        justify-content: space-between;
        gap: var(--space-2);
      }
      .meter-head b {
        font-weight: 600;
        color: var(--color-text);
        font-variant-numeric: tabular-nums;
      }
      .meter i {
        display: block;
        height: 6px;
        border-radius: 6px;
        overflow: hidden;
        background: var(--color-surface-strong);
      }
      .meter i::after {
        content: "";
        display: block;
        height: 100%;
        width: var(--fill);
        border-radius: 6px;
        background: var(--color-accent);
        transition: width 0.4s var(--ease-out);
      }
      .go {
        border: 0;
        border-radius: var(--radius-md);
        padding: 10px 12px;
        font-weight: 600;
        background: var(--color-surface-strong);
        color: var(--color-text);
      }
      .go:hover {
        background: var(--color-surface);
      }
    `,
  ];
}

registerPanel({
  defaultVisible: true,
  icon: "fish",
  id: PET_PANEL,
  keepAlive: true,
  label: "Dash",
  pip: () => (store.buddy === "waiting" ? "waiting" : BUDDY_WORKING.includes(store.buddy) ? "running" : "idle"),
  render: () => html`<dash-pet></dash-pet>`,
});
