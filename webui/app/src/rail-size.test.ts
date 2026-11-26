import assert from "node:assert/strict";
import { test } from "node:test";

import { clampRail, DEFAULT_RAIL, dragRail, railColumn, restoreRail } from "./rail-size.ts";

test("the width stays between 200 and 420", () => {
  assert.equal(clampRail(100), 200);
  assert.equal(clampRail(300.4), 300);
  assert.equal(clampRail(900), 420);
  assert.equal(clampRail(Number.NaN), 256);
});

test("dragging an expanded edge resizes and never collapses", () => {
  assert.deepEqual(dragRail(310, false), { collapsed: false, width: 310 });
  assert.deepEqual(dragRail(40, false), { collapsed: false, width: 200 });
});

test("dragging a collapsed edge past 120px expands it", () => {
  assert.equal(dragRail(90, true), null);
  assert.equal(dragRail(120, true), null);
  assert.deepEqual(dragRail(260, true), { collapsed: false, width: 260 });
});

test("the column is 52px when collapsed", () => {
  assert.equal(railColumn({ collapsed: true, width: 300 }), 52);
  assert.equal(railColumn({ collapsed: false, width: 300 }), 300);
});

test("restoring clamps the width and ignores bad shapes", () => {
  assert.deepEqual(restoreRail({ collapsed: true, width: 999 }), { collapsed: true, width: 420 });
  assert.deepEqual(restoreRail({ collapsed: "yes", width: "wide" }), DEFAULT_RAIL);
  assert.deepEqual(restoreRail(null), DEFAULT_RAIL);
});
