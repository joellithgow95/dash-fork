import { css } from "lit";

import { ApiError, describe } from "../api.ts";
import { describeCron } from "../schedule.ts";
import type { Builtin } from "../types.ts";

export function stamp(iso: string | null, empty: string): string {
  return iso ? `${iso.slice(0, 16).replace("T", " ")} UTC` : empty;
}

interface ProblemBody {
  detail?: string | { msg: string }[];
}

export function problem(error: unknown): string {
  if (!(error instanceof ApiError)) return describe(error);
  const raw = error.message.replace(/^\d+ /, "");
  try {
    const { detail } = JSON.parse(raw) as ProblemBody;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((item) => item.msg).join(" ");
  } catch {
    return raw;
  }
  return raw;
}

export const chipStyles = css`
  .pill.live {
    background: var(--color-accent-soft);
    color: var(--color-accent);
  }
  .pill.warn {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }
  .chips {
    display: inline-flex;
    gap: 6px;
    margin-left: 6px;
    vertical-align: middle;
  }
`;

export function builtinWhen(builtin: Builtin): string {
  return builtin.schedule ? describeCron(builtin.schedule) : "Schedule not reported";
}
