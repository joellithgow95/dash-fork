import { css, html, LitElement, type PropertyValues } from "lit";
import { customElement, property, state } from "lit/decorators.js";

import type { BuddyState } from "../buddy.ts";
import "./buddy.ts";

const REACH = 320;
const LOOK_X = 18;
const LOOK_Y = 12;
const ROAM_EVERY_MS = 2600;
const FISH_SIZE = 84;
const FISH_PEEK_SIZE = 52;
const HOME: Spot = { flip: false, x: 50, y: 50 };

interface Spot {
  flip: boolean;
  x: number;
  y: number;
}

@customElement("dash-face")
export class Face extends LitElement {
  @property() state: BuddyState = "idle";
  @property({ type: Boolean, reflect: true }) fish = false;
  @property({ type: Number }) ohStage = 0;
  @property({ type: Boolean, reflect: true }) peek = false;
  @state() private spot: Spot = HOME;
  private roam = 0;
  private frame = 0;
  private pointer: { x: number; y: number } | null = null;
  private readonly still = window.matchMedia("(prefers-reduced-motion: reduce)");

  private readonly onMove = (event: PointerEvent): void => {
    this.pointer = { x: event.clientX, y: event.clientY };
    if (this.fish || this.frame || this.still.matches) return;
    this.frame = requestAnimationFrame(() => this.look());
  };

  connectedCallback(): void {
    super.connectedCallback();
    window.addEventListener("pointermove", this.onMove, { passive: true });
  }

  disconnectedCallback(): void {
    window.removeEventListener("pointermove", this.onMove);
    cancelAnimationFrame(this.frame);
    this.frame = 0;
    window.clearInterval(this.roam);
    super.disconnectedCallback();
  }

  protected updated(changed: PropertyValues<this>): void {
    if (!changed.has("fish")) return;
    window.clearInterval(this.roam);
    this.roam = 0;
    if (!this.fish) {
      this.spot = HOME;
      return;
    }
    if (this.still.matches) return;
    this.wander();
    this.roam = window.setInterval(() => this.wander(), ROAM_EVERY_MS);
  }

  private wander(): void {
    const x = 14 + Math.random() * 72;
    const y = this.peek ? 50 : 32 + Math.random() * 46;
    this.spot = { flip: x < this.spot.x, x, y };
  }

  private look(): void {
    this.frame = 0;
    const eyes = this.renderRoot.querySelector<HTMLElement>(".eyes");
    if (!eyes || !this.pointer) return;
    const box = eyes.getBoundingClientRect();
    const dx = Math.max(-1, Math.min(1, (this.pointer.x - (box.left + box.width / 2)) / REACH));
    const dy = Math.max(-1, Math.min(1, (this.pointer.y - (box.top + box.height / 2)) / REACH));
    eyes.style.setProperty("--look-x", `${(dx * LOOK_X).toFixed(1)}px`);
    eyes.style.setProperty("--look-y", `${(dy * LOOK_Y).toFixed(1)}px`);
  }

  render() {
    const { flip, x, y } = this.spot;
    return html`
      <div class="face" data-state=${this.state} data-oh=${this.ohStage} aria-hidden="true">
        <div class="shine"></div>
        <div class="eyes"><i></i><i></i></div>
        <div class="mouth"></div>
      </div>
      <div class="pen" aria-hidden="true">
        <dash-buddy
          class="critter ${flip ? "flip" : ""}"
          style="left:${x}%;top:${y}%"
          .state=${this.state}
          size=${this.peek ? FISH_PEEK_SIZE : FISH_SIZE}
        ></dash-buddy>
      </div>
    `;
  }

  static styles = css`
    :host {
      display: block;
      position: relative;
      overflow: hidden;
      border-radius: 28px;
      --skin: var(--dash-skin, #ff7a3c);
      --eye: var(--dash-eye, #15110f);
      aspect-ratio: 4 / 3;
      max-height: min(46dvh, 520px);
      background: transparent;
      transition: background 0.5s;
    }
    :host(:not([fish])) {
      cursor: pointer;
    }
    :host([fish]) {
      background: var(--color-surface);
    }
    :host([peek]) {
      aspect-ratio: auto;
      max-height: none;
      height: 132px;
      border-radius: 22px;
    }
    .pen {
      position: absolute;
      inset: 0;
      cursor: pointer;
      pointer-events: none;
    }
    :host([fish]) .pen {
      pointer-events: auto;
    }
    .critter {
      position: absolute;
      translate: -50% -50%;
      opacity: 0;
      transform: scale(0.2);
      transition:
        left 2.4s ease-in-out,
        top 2.4s ease-in-out,
        opacity 0.3s,
        transform 0.45s cubic-bezier(0.3, 1.5, 0.5, 1);
    }
    .critter.flip {
      scale: -1 1;
    }
    :host([fish]) .critter {
      opacity: 1;
      transform: scale(1);
      transition-delay: 0s, 0s, 0.3s, 0.3s;
    }
    .face {
      position: absolute;
      inset: 0;
      background: var(--skin);
      transform-origin: 50% 50%;
      transition:
        transform 0.6s cubic-bezier(0.3, 1.35, 0.5, 1),
        border-radius 0.45s,
        opacity 0.3s 0.2s;
      --eh: 1;
      --ew: 1;
      --er: 0deg;
    }
    :host([fish]) .face {
      transform: scale(0.06);
      border-radius: 50%;
      opacity: 0;
      pointer-events: none;
      transition:
        transform 0.5s cubic-bezier(0.6, -0.2, 0.4, 1),
        border-radius 0.4s,
        opacity 0.25s 0.3s;
    }
    .shine {
      position: absolute;
      inset: 0;
      background:
        radial-gradient(90% 70% at 30% 18%, rgba(255, 255, 255, 0.32), transparent 55%),
        radial-gradient(120% 90% at 70% 120%, rgba(0, 0, 0, 0.22), transparent 60%);
    }
    .eyes {
      position: absolute;
      left: 50%;
      top: 44%;
      display: flex;
      gap: clamp(48px, 14vw, 140px);
      transform: translate(-50%, -50%) translate(var(--look-x, 0px), var(--look-y, 0px));
      transition: transform 0.18s linear;
    }
    :host([peek]) .eyes {
      top: 50%;
      gap: 64px;
    }
    .eyes i {
      display: block;
      width: clamp(22px, 5vw, 40px);
      height: clamp(72px, 16vw, 132px);
      border-radius: 999px;
      background: var(--eye);
      transform: rotate(var(--er)) scale(var(--ew), var(--eh));
      transition: transform 0.3s var(--ease-out);
      animation: blink 5.2s infinite;
    }
    .eyes i + i {
      transform: rotate(calc(var(--er) * -1)) scale(var(--ew), var(--eh));
    }
    :host([peek]) .eyes i {
      width: 16px;
      height: 54px;
    }
    .mouth {
      position: absolute;
      left: 50%;
      top: 66%;
      width: clamp(36px, 7vw, 64px);
      height: clamp(14px, 3vw, 26px);
      transform: translateX(-50%);
      border: 4px solid var(--eye);
      border-top: 0;
      border-radius: 0 0 999px 999px;
      opacity: 0.85;
    }
    :host([peek]) .mouth {
      display: none;
    }
    .face[data-oh="1"] {
      --ew: 1.5;
      --eh: 0.5;
      --er: 0deg !important;
    }
    .face[data-oh="1"] .eyes {
      --look-y: -10px !important;
    }
    .face[data-oh="1"] .mouth {
      width: clamp(24px, 4vw, 40px);
      height: clamp(24px, 4vw, 40px);
      border-top: 4px solid var(--eye);
      border-radius: 50%;
      top: 62%;
    }
    .face[data-oh="2"] {
      --ew: 1.35;
      --eh: 0.22;
      --er: 14deg !important;
      animation: jolt 0.16s 4;
    }
    .face[data-oh="2"] .mouth {
      width: clamp(50px, 9vw, 86px);
      height: 0;
      border: 0;
      border-top: 5px solid var(--eye);
      border-radius: 4px;
      top: 66%;
    }
    .face[data-oh="3"] {
      animation: face-wobble 0.45s ease-in-out infinite;
    }
    .face[data-oh="3"] .eyes i {
      width: clamp(40px, 9vw, 76px);
      height: clamp(40px, 9vw, 76px);
      transform: none;
      background: radial-gradient(
        circle,
        var(--eye) 0 16%,
        transparent 16% 30%,
        var(--eye) 30% 44%,
        transparent 44% 58%,
        var(--eye) 58% 72%,
        transparent 72%
      );
    }
    .face[data-oh="3"] .eyes {
      animation: swirl 0.5s linear infinite;
    }
    .face[data-oh="3"] .mouth {
      width: clamp(34px, 7vw, 60px);
      height: clamp(18px, 3.6vw, 30px);
      border: 4px solid var(--eye);
      border-radius: 50%;
      animation: wobble 0.3s ease-in-out infinite;
    }
    :host([peek]) [data-oh="1"] .mouth,
    :host([peek]) [data-oh="2"] .mouth,
    :host([peek]) [data-oh="3"] .mouth {
      display: block;
      width: 22px;
      height: 10px;
      top: 68%;
    }
    :host([peek]) [data-oh="3"] .eyes i {
      width: 34px;
      height: 34px;
    }
    [data-state="waiting"] {
      --eh: 1.15;
    }
    [data-state="waiting"] .eyes {
      animation: hop 1.4s var(--ease-out) infinite;
    }
    [data-state="thinking"] .eyes,
    [data-state="reading"] .eyes,
    [data-state="searching"] .eyes,
    [data-state="tool"] .eyes,
    [data-state="writing"] .eyes {
      --look-y: -14px !important;
    }
    [data-state="searching"] .eyes i {
      animation: dart 1s ease-in-out infinite;
    }
    [data-state="tool"] {
      --eh: 0.55;
    }
    [data-state="done"] {
      --er: 90deg;
      --eh: 0.7;
      --ew: 0.6;
    }
    [data-state="error"] {
      --er: 45deg;
      filter: saturate(0.5);
    }
    [data-state="offline"] {
      --er: 90deg;
      --eh: 0.75;
      --ew: 0.45;
      filter: grayscale(1);
      opacity: 0.55;
    }
    .face[data-oh] .eyes i {
      animation: none;
    }
    .face[data-oh="0"] .eyes i {
      animation: blink 5.2s infinite;
    }
    [data-state="offline"] .eyes i,
    [data-state="done"] .eyes i,
    [data-state="error"] .eyes i {
      animation: none;
    }
    @keyframes blink {
      0%,
      94%,
      100% {
        scale: 1 1;
      }
      97% {
        scale: 1 0.08;
      }
    }
    @keyframes dart {
      0%,
      100% {
        translate: -8px 0;
      }
      50% {
        translate: 8px 0;
      }
    }
    @keyframes hop {
      0%,
      60%,
      100% {
        translate: 0 0;
      }
      30% {
        translate: 0 -10px;
      }
    }
    @keyframes jolt {
      0%,
      100% {
        translate: 0 0;
      }
      25% {
        translate: -7px 0;
      }
      75% {
        translate: 7px 0;
      }
    }
    @keyframes wobble {
      0%,
      100% {
        rotate: -2.5deg;
      }
      50% {
        rotate: 2.5deg;
      }
    }
    @keyframes face-wobble {
      0%,
      100% {
        rotate: -2deg;
        scale: 1.06;
      }
      50% {
        rotate: 2deg;
        scale: 1.06;
      }
    }
    @keyframes swirl {
      0% {
        translate: 8px 0;
      }
      25% {
        translate: 0 8px;
      }
      50% {
        translate: -8px 0;
      }
      75% {
        translate: 0 -8px;
      }
      100% {
        translate: 8px 0;
      }
    }
    @media (prefers-reduced-motion: reduce) {
      .eyes,
      .eyes i,
      .face,
      .critter,
      :host {
        animation: none !important;
        transition: none !important;
      }
    }
  `;
}
