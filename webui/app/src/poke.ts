export type Critter = "face" | "fish";

export interface PokeRun {
  at: number;
  count: number;
}

export const IDLE_BACK_MS = 45_000;
export const DIZZY_MS = 900;
export const OH_MS: readonly number[] = [650, 800, DIZZY_MS];
export const POKE_GAP_MS = 1200;
export const POKES_TO_FISH = 3;

export const NO_POKES: PokeRun = { at: 0, count: 0 };

export function nextRun(run: PokeRun, now: number): PokeRun {
  return { at: now, count: now - run.at <= POKE_GAP_MS ? run.count + 1 : 1 };
}

export function becomesFish(run: PokeRun): boolean {
  return run.count >= POKES_TO_FISH;
}

export function ohStage(run: PokeRun): number {
  return Math.min(run.count, POKES_TO_FISH);
}

export function ohFor(stage: number): number {
  return OH_MS[Math.max(1, stage) - 1] ?? DIZZY_MS;
}
