export const JOBS_GOAL = 10;

export type PulseKind = "approval" | "new" | "running";

export interface PulseAction {
  chatId: string | null;
  kind: PulseKind;
  label: string;
}

export interface PulseInput {
  needChat: string | null;
  needs: number;
  runningChat: string | null;
}

export interface WorkerLoad {
  in_flight: number;
  workers: number;
}

export function energyFill(queue: WorkerLoad | null, offline: boolean): number {
  if (offline || !queue || queue.workers <= 0) return 0;
  return Math.max(0, Math.min(1, (queue.workers - queue.in_flight) / queue.workers));
}

export function jobsFill(count: number): number {
  return Math.max(0, Math.min(1, count / JOBS_GOAL));
}

export function nextAction(input: PulseInput): PulseAction {
  if (input.needs > 0) {
    return { chatId: input.needChat, kind: "approval", label: input.needs === 1 ? "Open what needs you" : "Open the next one" };
  }
  if (input.runningChat) return { chatId: input.runningChat, kind: "running", label: "Watch a job run" };
  return { chatId: null, kind: "new", label: "Start something" };
}

export function runningJobs(queue: WorkerLoad | null, offline: boolean): number {
  if (offline || !queue) return 0;
  return Math.max(0, queue.in_flight);
}
