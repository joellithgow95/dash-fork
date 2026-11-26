import { css, html, LitElement, type PropertyValues, svg } from "lit";
import { customElement, property, state } from "lit/decorators.js";

import { BUDDY_LABELS, BUDDY_WORKING, type BuddyState } from "../buddy.ts";

const BODY = "M32 50C32 22 62 14 84 30C96 38 106 46 108 50C106 54 96 62 84 70C62 86 32 78 32 50Z";
const CHEER_MS = 1800;
const TINY_BELOW = 40;

const DASH = svg`<g class="rig">
  <g class="tail"><path class="skin edge" d="M38 50L16 32Q24 50 16 68Z" /></g>
  <path class="skin edge fin" d="M50 25Q58 6 70 22Z" />
  <path class="skin" d=${BODY} />
  <path fill="url(#shade)" d=${BODY} />
  <g class="eyes">
    <rect class="eye" x="72" y="38" width="6.5" height="16" rx="3.25" />
    <rect class="eye" x="87" y="38" width="6.5" height="16" rx="3.25" />
  </g>
  <path class="mouth" d="M79 62q4.5 3.5 9 0" />
</g>`;

@customElement("dash-buddy")
export class Buddy extends LitElement {
  @property() state: BuddyState = "idle";
  @property({ type: Number }) size = 28;
  @state() private cheering = false;
  private timer = 0;

  protected willUpdate(changed: PropertyValues<this>): void {
    const before = changed.get("state");
    if (!before || this.state !== "idle" || !BUDDY_WORKING.includes(before)) return;
    this.cheering = true;
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => (this.cheering = false), CHEER_MS);
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    window.clearTimeout(this.timer);
  }

  render() {
    const shown: BuddyState = this.cheering && this.state === "idle" ? "done" : this.state;
    const tiny = this.size < TINY_BELOW;
    return html`<svg
      class=${tiny ? "tiny" : ""}
      viewBox=${tiny ? "8 12 104 76" : "-6 -4 132 104"}
      width=${this.size}
      data-state=${shown}
      role="img"
      aria-label=${BUDDY_LABELS[shown]}
    >
      <defs>
        <radialGradient id="shade" cx=".38" cy=".28" r=".8">
          <stop offset="0" stop-color="#fff" stop-opacity=".38" />
          <stop offset=".42" stop-color="#fff" stop-opacity="0" />
          <stop offset=".62" stop-color="#000" stop-opacity="0" />
          <stop offset="1" stop-color="#000" stop-opacity=".24" />
        </radialGradient>
      </defs>
      ${DASH}
      <g class="fx">
        <rect class="zip" x="2" y="38" width="12" height="3.5" rx="1.75" />
        <rect class="zip" x="-2" y="49" width="14" height="3.5" rx="1.75" />
        <rect class="zip" x="3" y="60" width="11" height="3.5" rx="1.75" />
        <circle class="dot" cx="98" cy="22" r="2.6" />
        <circle class="dot" cx="106" cy="14" r="3.2" />
        <circle class="dot" cx="114" cy="5" r="3.8" />
        <text class="zz" x="98" y="24">z</text>
        <ellipse class="ping" cx="62" cy="50" rx="56" ry="44" />
      </g>
    </svg>`;
  }

  static styles = css`
    :host {
      display: inline-block;
      line-height: 0;
    }
    svg {
      --skin: var(--dash-skin, #ff7a3c);
      --eye: var(--dash-eye, #15110f);
      display: block;
      height: auto;
      overflow: visible;
      --eh: 1;
      --ex: 0px;
      --ey: 0px;
      --er: 0deg;
      transition:
        filter 0.3s,
        opacity 0.3s;
    }
    .skin {
      fill: var(--skin);
    }
    .edge {
      stroke: var(--skin);
      stroke-width: 7;
      stroke-linejoin: round;
    }
    .rig {
      transform-box: view-box;
      transform-origin: 60px 55px;
      animation: bob 3.2s ease-in-out infinite;
    }
    .tail {
      transform-box: fill-box;
      transform-origin: 100% 50%;
      animation: wag 1.6s ease-in-out infinite;
    }
    .eyes {
      transform-box: fill-box;
      transform-origin: 50% 50%;
      animation: blink 4.6s infinite;
    }
    .eye {
      fill: var(--eye);
      transform-box: fill-box;
      transform-origin: 50% 50%;
      transform: translate(var(--ex), var(--ey)) rotate(var(--er)) scaleY(var(--eh));
      transition: transform 0.25s var(--ease-out);
    }
    .eye + .eye {
      transform: translate(var(--ex), var(--ey)) rotate(calc(var(--er) * -1)) scaleY(var(--eh));
    }
    .mouth {
      fill: none;
      stroke: var(--eye);
      stroke-width: 2.2;
      stroke-linecap: round;
    }
    .fx > * {
      opacity: 0;
    }
    .zip,
    .dot,
    .zz {
      fill: var(--color-text-muted);
    }
    .zz {
      font: 700 13px var(--font-sans);
    }
    .ping {
      fill: none;
      stroke: var(--color-accent);
      stroke-width: 2.5;
      transform-box: fill-box;
      transform-origin: center;
    }
    .tiny .mouth,
    .tiny .fin,
    .tiny .dot,
    .tiny .zz,
    .tiny .zip {
      display: none;
    }
    .tiny .eye {
      stroke: var(--eye);
      stroke-width: 2.5;
    }
    .tiny .ping {
      stroke-width: 6;
    }
    [data-state="thinking"] {
      --ex: -2px;
      --ey: -4px;
    }
    [data-state="thinking"] .rig {
      animation: tilt 2.6s ease-in-out infinite;
    }
    [data-state="thinking"] .dot {
      animation: rise 1.5s ease-out infinite;
    }
    [data-state="thinking"] .dot:nth-of-type(2) {
      animation-delay: 0.25s;
    }
    [data-state="thinking"] .dot:nth-of-type(3) {
      animation-delay: 0.5s;
    }
    [data-state="searching"] .eyes {
      animation: dart 1s ease-in-out infinite;
    }
    [data-state="searching"] .tail {
      animation-duration: 0.5s;
    }
    [data-state="reading"] {
      --eh: 0.8;
    }
    [data-state="reading"] .eyes {
      animation: scan 1.8s linear infinite;
    }
    [data-state="tool"] {
      --eh: 0.55;
    }
    [data-state="tool"] .rig {
      animation: wobble 0.6s ease-in-out infinite;
    }
    [data-state="writing"] .rig {
      animation: zoom 0.35s ease-in-out infinite;
    }
    [data-state="writing"] .tail {
      animation-duration: 0.22s;
    }
    [data-state="writing"] .zip {
      animation: zip 0.5s linear infinite;
    }
    [data-state="writing"] .zip:nth-of-type(2) {
      animation-delay: 0.17s;
    }
    [data-state="writing"] .zip:nth-of-type(3) {
      animation-delay: 0.33s;
    }
    [data-state="waiting"] {
      --eh: 1.25;
    }
    [data-state="waiting"] .rig {
      animation: hop 1.2s var(--ease-out) infinite;
    }
    [data-state="waiting"] .ping {
      animation: ping 1.2s ease-out infinite;
    }
    [data-state="done"] {
      --er: 90deg;
      --ey: -1px;
    }
    [data-state="done"] .rig {
      animation: pop 0.7s var(--ease-out) 1;
    }
    [data-state="done"] .eyes {
      animation: none;
    }
    [data-state="error"] {
      --er: 45deg;
      filter: saturate(0.45);
    }
    [data-state="error"] .rig {
      animation: none;
      transform: rotate(180deg) translateY(4px);
      transition: transform 0.6s var(--ease-out);
    }
    [data-state="error"] .tail,
    [data-state="error"] .eyes {
      animation: none;
    }
    [data-state="offline"] {
      --er: 90deg;
      filter: grayscale(1);
      opacity: 0.6;
    }
    [data-state="offline"] .rig,
    [data-state="offline"] .tail,
    [data-state="offline"] .eyes {
      animation: none;
    }
    [data-state="offline"] .zz {
      animation: rise 2.4s ease-out infinite;
    }
    @keyframes bob {
      50% {
        transform: translateY(-3px);
      }
    }
    @keyframes wag {
      0%,
      100% {
        transform: rotate(-14deg);
      }
      50% {
        transform: rotate(14deg);
      }
    }
    @keyframes blink {
      0%,
      93%,
      100% {
        transform: scaleY(1);
      }
      96% {
        transform: scaleY(0.1);
      }
    }
    @keyframes tilt {
      0%,
      100% {
        transform: rotate(-7deg);
      }
      50% {
        transform: rotate(-3deg) translateY(-2px);
      }
    }
    @keyframes rise {
      0% {
        opacity: 0;
        transform: translateY(6px);
      }
      30% {
        opacity: 1;
      }
      100% {
        opacity: 0;
        transform: translateY(-8px);
      }
    }
    @keyframes dart {
      0%,
      100% {
        transform: translateX(-4px);
      }
      50% {
        transform: translateX(3px);
      }
    }
    @keyframes scan {
      0% {
        transform: translate(-4px, -2px);
      }
      45% {
        transform: translate(3px, -2px);
      }
      50% {
        transform: translate(-4px, 2px);
      }
      95% {
        transform: translate(3px, 2px);
      }
      100% {
        transform: translate(-4px, -2px);
      }
    }
    @keyframes wobble {
      25% {
        transform: rotate(-8deg);
      }
      75% {
        transform: rotate(8deg);
      }
    }
    @keyframes zoom {
      50% {
        transform: translate(3px, -1px) scaleX(1.04);
      }
    }
    @keyframes zip {
      0% {
        opacity: 0;
        transform: translateX(14px);
      }
      30% {
        opacity: 1;
      }
      100% {
        opacity: 0;
        transform: translateX(-10px);
      }
    }
    @keyframes hop {
      0%,
      55%,
      100% {
        transform: translateY(0) scale(1);
      }
      20% {
        transform: translateY(2px) scale(1.06, 0.92);
      }
      38% {
        transform: translateY(-9px) scale(0.96, 1.05);
      }
    }
    @keyframes ping {
      0% {
        opacity: 0.8;
        transform: scale(0.7);
      }
      100% {
        opacity: 0;
        transform: scale(1.15);
      }
    }
    @keyframes pop {
      0% {
        transform: scale(0.7);
      }
      45% {
        transform: translateY(-12px) scale(1.12) rotate(-12deg);
      }
      100% {
        transform: none;
      }
    }
    @media (prefers-reduced-motion: reduce) {
      svg * {
        animation: none !important;
      }
    }
  `;
}
