import type { Choice, ModelOption } from "./types.ts";

export const DEFAULT_MODEL = "default";

export function activeModel(options: ModelOption[], stored: string | null | undefined): string {
  return stored && options.some((option) => option.id === stored) ? stored : DEFAULT_MODEL;
}

export function modelLabel(options: ModelOption[], stored: string | null | undefined): string {
  const id = activeModel(options, stored);
  return options.find((option) => option.id === id)?.label ?? "Default";
}

export function modelChoices(options: ModelOption[]): Choice[] {
  return choosable(options) ? options : [];
}

export function choosable(options: ModelOption[]): boolean {
  return options.length > 1;
}
