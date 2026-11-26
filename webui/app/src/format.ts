import type { Memory } from "./types.ts";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export function age(iso: string | null, now: number = Date.now()): string {
  if (!iso) return "";
  const elapsed = Math.max(0, now - new Date(iso).getTime());
  if (elapsed < MINUTE) return "now";
  if (elapsed < HOUR) return `${Math.floor(elapsed / MINUTE)}m`;
  if (elapsed < DAY) return `${Math.floor(elapsed / HOUR)}h`;
  return `${Math.floor(elapsed / DAY)}d`;
}

export function clock(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
}

export function dayLabel(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "Earlier";
  const when = new Date(iso);
  const startOf = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((startOf(now) - startOf(when)) / DAY);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  return when.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
}

export function minutes(total: number): string {
  if (total % 1440 === 0) return `${total / 1440} d`;
  if (total % 60 === 0) return `${total / 60} h`;
  return `${total} min`;
}

export function memoryMeta(memory: Memory): string {
  return [
    memory.source,
    memory.created_at?.slice(0, 10),
    memory.distance != null ? `distance ${memory.distance}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function until(iso: string | null, now: number = Date.now()): string {
  if (!iso) return "";
  const remaining = new Date(iso).getTime() - now;
  if (remaining < MINUTE) return "soon";
  if (remaining < HOUR) return `in ${Math.floor(remaining / MINUTE)}m`;
  if (remaining < DAY) return `in ${Math.floor(remaining / HOUR)}h`;
  return `in ${Math.floor(remaining / DAY)}d`;
}

const PREVIEW_CHARS = 140;

export function plainPreview(markdown: string, limit: number = PREVIEW_CHARS): string {
  const text = markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+\.)\s+/gm, "")
    .replace(/(\*\*|__|\*|_|~~)/g, "")
    .replace(/\s+/g, " ")
    .trim();
  return text.length > limit ? `${text.slice(0, limit - 1).trimEnd()}…` : text;
}
