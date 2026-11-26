import assert from "node:assert/strict";
import { test } from "node:test";

import { energyFill, JOBS_GOAL, jobsFill, nextAction, runningJobs } from "./pulse.ts";

test("energy is the share of workers that are free", () => {
  assert.equal(energyFill({ in_flight: 1, workers: 4 }, false), 0.75);
  assert.equal(energyFill({ in_flight: 5, workers: 4 }, false), 0);
});

test("energy is empty when the queue is offline or unknown", () => {
  assert.equal(energyFill({ in_flight: 0, workers: 4 }, true), 0);
  assert.equal(energyFill(null, false), 0);
  assert.equal(energyFill({ in_flight: 0, workers: 0 }, false), 0);
});

test("jobs today fills toward the daily goal and stops at full", () => {
  assert.equal(jobsFill(JOBS_GOAL / 2), 0.5);
  assert.equal(jobsFill(JOBS_GOAL * 3), 1);
});

test("the button opens what needs you first, then a running job, then a new task", () => {
  assert.equal(nextAction({ needChat: "a", needs: 2, runningChat: "b" }).kind, "approval");
  assert.equal(nextAction({ needChat: null, needs: 0, runningChat: "b" }).chatId, "b");
  assert.equal(nextAction({ needChat: null, needs: 0, runningChat: null }).kind, "new");
});

test("running jobs are the jobs in flight, and none when offline", () => {
  assert.equal(runningJobs(null, false), 0);
  assert.equal(runningJobs({ in_flight: 0, workers: 4 }, false), 0);
  assert.equal(runningJobs({ in_flight: 2, workers: 4 }, false), 2);
  assert.equal(runningJobs({ in_flight: 9, workers: 4 }, false), 9);
  assert.equal(runningJobs({ in_flight: 2, workers: 4 }, true), 0);
});
