import assert from "node:assert/strict";
import { test } from "node:test";

import {
  buildCron,
  choiceFromCron,
  choiceFromSource,
  DEFAULT_CHOICE,
  describeCron,
  describeSchedule,
  type ScheduleChoice,
} from "./schedule.ts";

const choice = (change: Partial<ScheduleChoice>): ScheduleChoice => ({ ...DEFAULT_CHOICE, ...change });

test("common cron patterns read as plain English", () => {
  assert.equal(describeCron("0 14 * * *"), "Every day at 14:00");
  assert.equal(describeCron("5 9 * * *"), "Every day at 09:05");
  assert.equal(describeCron("*/15 * * * *"), "Every 15 minutes");
  assert.equal(describeCron("*/1 * * * *"), "Every minute");
  assert.equal(describeCron("0 * * * *"), "Every hour");
  assert.equal(describeCron("30 * * * *"), "Every hour at :30");
  assert.equal(describeCron("0 */6 * * *"), "Every 6 hours");
  assert.equal(describeCron("0 9 * * 1-5"), "Weekdays at 09:00");
  assert.equal(describeCron("0 10 * * 6,0"), "Weekends at 10:00");
  assert.equal(describeCron("0 8 * * 1"), "Mondays at 08:00");
  assert.equal(describeCron("0 8 * * 1,3,5"), "Mon, Wed, Fri at 08:00");
  assert.equal(describeCron("0 8 * * 7"), "Sundays at 08:00");
});

test("anything unusual falls back to the raw expression", () => {
  assert.equal(describeCron("0 0 1 * *"), "0 0 1 * *");
  assert.equal(describeCron("0 9-17 * * *"), "0 9-17 * * *");
  assert.equal(describeCron("0 25 * * *"), "0 25 * * *");
  assert.equal(describeCron("not a cron"), "not a cron");
  assert.equal(describeCron("0 9 * * 9"), "0 9 * * 9");
});

test("a one-time routine is described in its own zone", () => {
  const text = describeSchedule({ cron: null, run_at: "2026-11-09T14:30:00Z", timezone: "America/New_York" });

  assert.equal(text, "Once on 2026-11-09 at 09:30");
  assert.equal(describeSchedule({ cron: "0 14 * * *", run_at: null, timezone: "UTC" }), "Every day at 14:00");
});

test("the simple choices build cron", () => {
  assert.equal(buildCron(choice({ kind: "daily", time: "14:00" })), "0 14 * * *");
  assert.equal(buildCron(choice({ kind: "daily", time: "09:05" })), "5 9 * * *");
  assert.equal(buildCron(choice({ every: 15, kind: "interval", unit: "minutes" })), "*/15 * * * *");
  assert.equal(buildCron(choice({ every: 1, kind: "interval", unit: "hours" })), "0 * * * *");
  assert.equal(buildCron(choice({ every: 4, kind: "interval", unit: "hours" })), "0 */4 * * *");
  assert.equal(buildCron(choice({ days: [5, 1, 3], kind: "weekly", time: "08:30" })), "30 8 * * 1,3,5");
  assert.equal(buildCron(choice({ days: [], kind: "weekly" })), null);
  assert.equal(buildCron(choice({ cron: " 0 8 * * * ", kind: "cron" })), "0 8 * * *");
  assert.equal(buildCron(choice({ kind: "once" })), null);
});

test("a stored cron opens as the matching simple choice", () => {
  assert.deepEqual(choiceFromCron("0 14 * * *"), choice({ kind: "daily", time: "14:00" }));
  assert.deepEqual(choiceFromCron("*/20 * * * *"), choice({ every: 20, kind: "interval", unit: "minutes" }));
  assert.deepEqual(choiceFromCron("0 */3 * * *"), choice({ every: 3, kind: "interval", unit: "hours" }));
  assert.deepEqual(choiceFromCron("0 9 * * 1-5"), choice({ days: [1, 2, 3, 4, 5], kind: "weekly", time: "09:00" }));
  assert.deepEqual(choiceFromCron("0 0 1 * *"), choice({ cron: "0 0 1 * *", kind: "cron" }));
});

test("a one-time routine opens with its local date and time", () => {
  const opened = choiceFromSource({ cron: null, run_at: "2026-11-09T14:30:00Z", timezone: "UTC" });

  assert.equal(opened.kind, "once");
  assert.equal(opened.at, "2026-11-09T14:30");
});

test("every built choice describes back to what was chosen", () => {
  assert.equal(describeCron(buildCron(choice({ kind: "daily", time: "14:00" })) ?? ""), "Every day at 14:00");
  assert.equal(describeCron(buildCron(choice({ every: 15, kind: "interval" })) ?? ""), "Every 15 minutes");
});
