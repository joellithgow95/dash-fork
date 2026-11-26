import assert from "node:assert/strict";
import { test } from "node:test";

import { becomesFish, DIZZY_MS, NO_POKES, nextRun, ohFor, ohStage, POKE_GAP_MS, type PokeRun } from "./poke.ts";

test("pokes in quick succession add up", () => {
  const third = [1000, 1400, 1900].reduce(nextRun, NO_POKES);
  assert.equal(third.count, 3);
  assert.equal(becomesFish(third), true);
});

test("a pause between pokes starts the count over", () => {
  const run = [1000, 1400, 1400 + POKE_GAP_MS + 1].reduce(nextRun, NO_POKES);
  assert.equal(run.count, 1);
  assert.equal(becomesFish(run), false);
});

test("two pokes are only an oh", () => {
  assert.equal(becomesFish([1000, 1300].reduce(nextRun, NO_POKES)), false);
});

test("each poke in a run is a new face, up to the third", () => {
  const runs = [1000, 1300, 1600].reduce<PokeRun[]>((all, at) => [...all, nextRun(all.at(-1) ?? NO_POKES, at)], []);
  assert.deepEqual(runs.map(ohStage), [1, 2, 3]);
  assert.equal(ohStage({ at: 0, count: 7 }), 3);
});

test("later faces last longer and the dizzy one lasts until the morph", () => {
  assert.ok(ohFor(1) < ohFor(2));
  assert.equal(ohFor(3), DIZZY_MS);
});
