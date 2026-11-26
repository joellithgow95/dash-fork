export interface ToolStrip {
  active: string | null;
  hidden: string[];
  order: string[];
}

export interface PhoneSplit {
  bar: string[];
  more: string[];
}

export const EMPTY_STRIP: ToolStrip = { active: null, hidden: [], order: [] };
export const PHONE_BAR_SLOTS = 5;
export const SHORTCUT_SLOTS = 9;

export function visibleTools(state: ToolStrip): string[] {
  return state.order.filter((id) => !state.hidden.includes(id));
}

export function openTool(state: ToolStrip, id: string): ToolStrip {
  return state.active === id ? state : { ...state, active: id };
}

export function closeTool(state: ToolStrip): ToolStrip {
  return state.active === null ? state : { ...state, active: null };
}

export function toggleTool(state: ToolStrip, id: string): ToolStrip {
  return state.active === id ? closeTool(state) : openTool(state, id);
}

export function setToolHidden(state: ToolStrip, id: string, hidden: boolean): ToolStrip {
  if (!state.order.includes(id) || state.hidden.includes(id) === hidden) return state;
  const next = hidden ? [...state.hidden, id] : state.hidden.filter((other) => other !== id);
  return { ...state, active: hidden && state.active === id ? null : state.active, hidden: next };
}

export function reorderTool(state: ToolStrip, id: string, to: number): ToolStrip {
  const shown = visibleTools(state);
  const from = shown.indexOf(id);
  if (from < 0) return state;
  const target = Math.max(0, Math.min(shown.length - 1, to));
  if (target === from) return state;
  const moved = shown.filter((other) => other !== id);
  moved.splice(target, 0, id);
  const queue = [...moved];
  const order = state.order.map((other) => (state.hidden.includes(other) ? other : (queue.shift() ?? other)));
  return { ...state, order };
}

export function moveTool(state: ToolStrip, id: string, step: number): ToolStrip {
  return reorderTool(state, id, visibleTools(state).indexOf(id) + step);
}

export function toolForDigit(state: ToolStrip, digit: number): string | null {
  if (!Number.isInteger(digit) || digit < 1 || digit > SHORTCUT_SLOTS) return null;
  return visibleTools(state)[digit - 1] ?? null;
}

export function phoneSplit(shown: string[], slots: number = PHONE_BAR_SLOTS): PhoneSplit {
  return { bar: shown.slice(0, slots), more: shown.slice(slots) };
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function unique(ids: string[], known: string[]): string[] {
  return ids.filter((id, at) => known.includes(id) && ids.indexOf(id) === at);
}

function withMissing(order: string[], known: string[]): string[] {
  const merged = [...order];
  known.forEach((id, at) => {
    if (merged.includes(id)) return;
    const before = known.slice(0, at).reverse().find((other) => merged.includes(other));
    merged.splice(before === undefined ? 0 : merged.indexOf(before) + 1, 0, id);
  });
  return merged;
}

export function restoreTools(raw: unknown, known: string[], defaultHidden: string[]): ToolStrip {
  const saved = typeof raw === "object" && raw !== null ? (raw as Record<string, unknown>) : null;
  const savedOrder = unique(strings(saved?.["order"]), known);
  const order = withMissing(savedOrder, known);
  const fresh = known.filter((id) => !savedOrder.includes(id) && defaultHidden.includes(id));
  const hidden = saved ? [...unique(strings(saved["hidden"]), known), ...fresh] : unique(defaultHidden, known);
  const active = typeof saved?.["active"] === "string" && known.includes(saved["active"]) ? saved["active"] : null;
  return { active, hidden: unique(hidden, known), order };
}
