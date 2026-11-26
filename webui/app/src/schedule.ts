export type ScheduleKind = "cron" | "daily" | "interval" | "once" | "weekly";
export type IntervalUnit = "hours" | "minutes";

export interface ScheduleChoice {
  at: string;
  cron: string;
  days: number[];
  every: number;
  kind: ScheduleKind;
  time: string;
  unit: IntervalUnit;
}

export interface ScheduleSource {
  cron: string | null;
  run_at: string | null;
  timezone: string;
}

export const DEFAULT_CHOICE: ScheduleChoice = {
  at: "",
  cron: "",
  days: [1],
  every: 30,
  kind: "daily",
  time: "09:00",
  unit: "minutes",
};

export const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

const WORKDAYS = [1, 2, 3, 4, 5];
const NUMBER = /^\d+$/;
const STEP = /^\*\/(\d+)$/;

function clock(hour: number, minute: number): string {
  return `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
}

function wholeNumber(field: string, max: number): number | null {
  if (!NUMBER.test(field)) return null;
  const value = Number(field);
  return value <= max ? value : null;
}

function stepOf(field: string): number | null {
  const match = STEP.exec(field);
  const value = match?.[1] ? Number(match[1]) : 0;
  return value > 0 ? value : null;
}

function parseDays(field: string): number[] | null {
  const days: number[] = [];
  for (const part of field.split(",")) {
    const range = /^(\d)-(\d)$/.exec(part);
    const from = range ? Number(range[1]) : wholeNumber(part, 7);
    const to = range ? Number(range[2]) : from;
    if (from === null || to === null || from > to || to > 7) return null;
    for (let day = from; day <= to; day += 1) days.push(day % 7);
  }
  return [...new Set(days)].sort((a, b) => a - b);
}

function sameDays(a: number[], b: number[]): boolean {
  return a.length === b.length && a.every((day, at) => day === b[at]);
}

function dayWords(days: number[]): string {
  if (sameDays(days, WORKDAYS)) return "Weekdays";
  if (sameDays(days, [0, 6])) return "Weekends";
  if (days.length === 1) return `${WEEKDAYS[days[0] ?? 0]}s`;
  return days.map((day) => (WEEKDAYS[day] ?? "").slice(0, 3)).join(", ");
}

export function describeCron(cron: string): string {
  const fields = cron.trim().split(/\s+/);
  if (fields.length !== 5) return cron;
  const [minute = "", hour = "", dom = "", month = "", dow = ""] = fields;
  if (dom !== "*" || month !== "*") return cron;

  const minuteStep = stepOf(minute);
  if (hour === "*" && dow === "*" && minuteStep !== null) {
    return minuteStep === 1 ? "Every minute" : `Every ${minuteStep} minutes`;
  }

  const minuteAt = wholeNumber(minute, 59);
  if (minuteAt === null || (dow !== "*" && parseDays(dow) === null)) return cron;
  if (hour === "*" && dow === "*") return minuteAt === 0 ? "Every hour" : `Every hour at :${String(minuteAt).padStart(2, "0")}`;

  const hourStep = stepOf(hour);
  if (hourStep !== null && minuteAt === 0 && dow === "*") {
    return hourStep === 1 ? "Every hour" : `Every ${hourStep} hours`;
  }

  const hourAt = wholeNumber(hour, 23);
  if (hourAt === null) return cron;
  const time = clock(hourAt, minuteAt);
  if (dow === "*") return `Every day at ${time}`;
  const days = parseDays(dow);
  return days ? `${dayWords(days)} at ${time}` : cron;
}

function zonedStamp(iso: string, timezone: string): string {
  const parts = new Intl.DateTimeFormat("en-US", {
    day: "2-digit",
    hour: "2-digit",
    hour12: false,
    minute: "2-digit",
    month: "2-digit",
    timeZone: timezone,
    year: "numeric",
  }).formatToParts(new Date(iso));
  const part = (type: string) => parts.find((entry) => entry.type === type)?.value ?? "";
  const hour = part("hour") === "24" ? "00" : part("hour");
  return `${part("year")}-${part("month")}-${part("day")} ${hour}:${part("minute")}`;
}

export function describeSchedule(source: ScheduleSource): string {
  if (source.cron) return describeCron(source.cron);
  if (source.run_at) return `Once on ${zonedStamp(source.run_at, source.timezone).replace(" ", " at ")}`;
  return "No schedule";
}

export function rawSchedule(source: ScheduleSource): string {
  if (source.cron) return `${source.cron} (${source.timezone})`;
  if (source.run_at) return `${source.run_at} (${source.timezone})`;
  return "";
}

export function buildCron(choice: ScheduleChoice): string | null {
  const [hour = "", minute = ""] = choice.time.split(":");
  const at = `${Number(minute)} ${Number(hour)}`;
  switch (choice.kind) {
    case "cron":
      return choice.cron.trim() || null;
    case "daily":
      return choice.time ? `${at} * * *` : null;
    case "weekly":
      return choice.time && choice.days.length ? `${at} * * ${[...choice.days].sort((a, b) => a - b).join(",")}` : null;
    case "interval":
      if (choice.every < 1) return null;
      if (choice.unit === "hours") return choice.every === 1 ? "0 * * * *" : `0 */${choice.every} * * *`;
      return `*/${choice.every} * * * *`;
    case "once":
      return null;
  }
}

export function choiceFromCron(cron: string): ScheduleChoice {
  const raw = { ...DEFAULT_CHOICE, cron, kind: "cron" as const };
  const fields = cron.trim().split(/\s+/);
  if (fields.length !== 5) return raw;
  const [minute = "", hour = "", dom = "", month = "", dow = ""] = fields;
  if (dom !== "*" || month !== "*") return raw;

  const minuteStep = stepOf(minute);
  if (minuteStep !== null && hour === "*" && dow === "*") {
    return { ...DEFAULT_CHOICE, every: minuteStep, kind: "interval", unit: "minutes" };
  }
  const hourStep = stepOf(hour);
  if (hourStep !== null && minute === "0" && dow === "*") {
    return { ...DEFAULT_CHOICE, every: hourStep, kind: "interval", unit: "hours" };
  }
  if (minute === "0" && hour === "*" && dow === "*") {
    return { ...DEFAULT_CHOICE, every: 1, kind: "interval", unit: "hours" };
  }

  const minuteAt = wholeNumber(minute, 59);
  const hourAt = wholeNumber(hour, 23);
  if (minuteAt === null || hourAt === null) return raw;
  const time = clock(hourAt, minuteAt);
  if (dow === "*") return { ...DEFAULT_CHOICE, kind: "daily", time };
  const days = parseDays(dow);
  return days ? { ...DEFAULT_CHOICE, days, kind: "weekly", time } : raw;
}

export function choiceFromSource(source: ScheduleSource): ScheduleChoice {
  if (source.cron) return choiceFromCron(source.cron);
  if (source.run_at) {
    return { ...DEFAULT_CHOICE, at: zonedStamp(source.run_at, source.timezone).replace(" ", "T"), kind: "once" };
  }
  return DEFAULT_CHOICE;
}
