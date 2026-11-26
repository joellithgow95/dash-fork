export interface BuddySkin {
  color: string;
}

export const BUDDY_COLORS: readonly [string, string][] = [
  ["Tangerine", "#ff7a3c"],
  ["Dash blue", "#3a77ff"],
  ["Bubblegum", "#ff8fb8"],
  ["Mint", "#57d2a4"],
  ["Butter", "#ffc53d"],
  ["Lilac", "#a58bff"],
  ["Teal", "#2fbfb0"],
  ["Ink", "#2a2a2e"],
];

export const DEFAULT_SKIN: BuddySkin = { color: "#ff7a3c" };

const DARK_SKINS = ["#2a2a2e"];

export function eyeColor(color: string): string {
  return DARK_SKINS.includes(color) ? "#f4f1ea" : "#15110f";
}

function knownColor(value: unknown): value is string {
  return BUDDY_COLORS.some(([, color]) => color === value);
}

export function restoreSkin(raw: unknown): BuddySkin {
  if (typeof raw !== "object" || raw === null) return DEFAULT_SKIN;
  const { character, color, dashColor } = raw as Record<string, unknown>;
  if (knownColor(dashColor)) return { color: dashColor };
  if (character !== "dots" && knownColor(color)) return { color };
  return DEFAULT_SKIN;
}
