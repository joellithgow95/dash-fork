export interface RailSize {
  collapsed: boolean;
  width: number;
}

export const RAIL_DEFAULT = 256;
export const RAIL_MIN = 200;
export const RAIL_MAX = 420;
export const RAIL_COLLAPSED = 52;
export const RAIL_EXPAND_AT = 120;

export const DEFAULT_RAIL: RailSize = { collapsed: false, width: RAIL_DEFAULT };

export function clampRail(width: number): number {
  if (!Number.isFinite(width)) return RAIL_DEFAULT;
  return Math.round(Math.max(RAIL_MIN, Math.min(RAIL_MAX, width)));
}

export function dragRail(x: number, collapsed: boolean): RailSize | null {
  if (collapsed && x <= RAIL_EXPAND_AT) return null;
  return { collapsed: false, width: clampRail(x) };
}

export function railColumn(size: RailSize): number {
  return size.collapsed ? RAIL_COLLAPSED : size.width;
}

export function restoreRail(raw: unknown): RailSize {
  if (typeof raw !== "object" || raw === null) return DEFAULT_RAIL;
  const { collapsed, width } = raw as { collapsed?: unknown; width?: unknown };
  return {
    collapsed: collapsed === true,
    width: typeof width === "number" ? clampRail(width) : RAIL_DEFAULT,
  };
}
