import type { DataSource } from "./types.ts";

const CONFIG_REF = "config-";

export function isBuiltIn(source: DataSource): boolean {
  return source.origin === "config";
}

export function sourceRef(source: DataSource): string {
  if (source.id !== null) return String(source.id);
  const bytes = new TextEncoder().encode(source.key ?? source.target);
  const text = Array.from(bytes, (byte) => String.fromCharCode(byte)).join("");
  return CONFIG_REF + btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
