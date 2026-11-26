import type { ChatMode, Choice } from "./types.ts";

export interface ModeInfo {
  danger: boolean;
  hint: string;
  label: string;
  mode: ChatMode;
}

export const DEFAULT_MODE: ChatMode = "fast_forward";

export const MODES: ModeInfo[] = [
  { mode: "manual", label: "Manual", hint: "Every tool call asks first.", danger: false },
  {
    mode: "fast_forward",
    label: "Fast forward",
    hint: "Tools you always allowed run; the rest ask.",
    danger: false,
  },
  {
    mode: "auto",
    label: "Auto",
    hint: "A model judges each call. Risky ones, and any doubt, ask.",
    danger: false,
  },
  {
    mode: "plan",
    label: "Plan",
    hint: "Investigates and proposes. Nothing with side effects runs until you approve.",
    danger: false,
  },
  {
    mode: "dangerously_skip",
    label: "Skip approvals",
    hint: "Nothing asks. Every tool runs unattended.",
    danger: true,
  },
];

export function selectable(allowSkip: boolean): ModeInfo[] {
  return MODES.filter((info) => allowSkip || info.mode !== "dangerously_skip");
}

export function modeChoices(allowSkip: boolean): Choice[] {
  return selectable(allowSkip).map((info) => ({
    danger: info.danger,
    hint: info.hint,
    id: info.mode,
    label: info.label,
  }));
}

export function modeInfo(mode: ChatMode | undefined): ModeInfo {
  return MODES.find((info) => info.mode === mode) ?? MODES[1]!;
}
