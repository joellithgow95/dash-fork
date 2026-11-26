import assert from "node:assert/strict";
import { test } from "node:test";

import {
  closeTool,
  EMPTY_STRIP,
  moveTool,
  openTool,
  phoneSplit,
  reorderTool,
  restoreTools,
  setToolHidden,
  toggleTool,
  toolForDigit,
  type ToolStrip,
  visibleTools,
} from "./strip-state.ts";

const strip: ToolStrip = { active: "b", hidden: ["c"], order: ["a", "b", "c", "d", "e"] };
const known = ["a", "b", "c", "d", "e"];

test("visible tools keep the order and drop the hidden ones", () => {
  assert.deepEqual(visibleTools(strip), ["a", "b", "d", "e"]);
  assert.deepEqual(visibleTools(EMPTY_STRIP), []);
});

test("opening, closing and toggling keep one active tool", () => {
  assert.equal(openTool(strip, "d").active, "d");
  assert.equal(openTool(strip, "b"), strip);
  assert.equal(closeTool(strip).active, null);
  assert.equal(closeTool(EMPTY_STRIP), EMPTY_STRIP);
  assert.equal(toggleTool(strip, "b").active, null);
  assert.equal(toggleTool(strip, "a").active, "a");
});

test("hiding the active tool closes it and showing it again keeps its place", () => {
  const hidden = setToolHidden(strip, "b", true);
  assert.equal(hidden.active, null);
  assert.deepEqual(hidden.hidden, ["c", "b"]);
  const shown = setToolHidden(hidden, "b", false);
  assert.deepEqual(visibleTools(shown), ["a", "b", "d", "e"]);
  assert.equal(setToolHidden(strip, "zzz", true), strip);
  assert.equal(setToolHidden(strip, "c", true), strip);
});

test("reordering works on visible positions and leaves hidden tools in place", () => {
  assert.deepEqual(reorderTool(strip, "a", 2).order, ["b", "d", "c", "a", "e"]);
  assert.deepEqual(reorderTool(strip, "e", -4).order, ["e", "a", "c", "b", "d"]);
  assert.equal(reorderTool(strip, "b", 1), strip);
  assert.equal(reorderTool(strip, "c", 0), strip);
  assert.equal(reorderTool(strip, "zzz", 0), strip);
});

test("moving steps over hidden tools and stops at the ends", () => {
  assert.deepEqual(visibleTools(moveTool(strip, "b", 1)), ["a", "d", "b", "e"]);
  assert.deepEqual(visibleTools(moveTool(strip, "b", -1)), ["b", "a", "d", "e"]);
  assert.equal(moveTool(strip, "a", -1), strip);
  assert.equal(moveTool(strip, "e", 1), strip);
});

test("Alt plus a digit picks the Nth visible tool", () => {
  assert.equal(toolForDigit(strip, 1), "a");
  assert.equal(toolForDigit(strip, 3), "d");
  assert.equal(toolForDigit(strip, 5), null);
  assert.equal(toolForDigit(strip, 0), null);
  assert.equal(toolForDigit(strip, 10), null);
});

test("the phone bar shows the first five tools and the rest go under More", () => {
  const ids = ["1", "2", "3", "4", "5", "6", "7"];
  assert.deepEqual(phoneSplit(ids), { bar: ["1", "2", "3", "4", "5"], more: ["6", "7"] });
  assert.deepEqual(phoneSplit(["1", "2"]), { bar: ["1", "2"], more: [] });
  assert.deepEqual(phoneSplit(ids, 2), { bar: ["1", "2"], more: ["3", "4", "5", "6", "7"] });
});

test("restoring uses the defaults when nothing usable was saved", () => {
  const expected = { active: null, hidden: ["c"], order: known };
  assert.deepEqual(restoreTools(null, known, ["c"]), expected);
  assert.deepEqual(restoreTools("nope", known, ["c"]), expected);
  assert.deepEqual(restoreTools({ order: 3, hidden: "x" }, known, ["c"]).order, known);
});

test("restoring drops unknown and repeated ids and a stale active tool", () => {
  const restored = restoreTools(
    { active: "gone", hidden: ["d", "gone", "d"], order: ["e", "gone", "a", "e", "b", "c", "d"] },
    known,
    ["c"],
  );
  assert.deepEqual(restored, { active: null, hidden: ["d"], order: ["e", "a", "b", "c", "d"] });
});

test("restoring keeps a saved choice to show a tool that is hidden by default", () => {
  const restored = restoreTools({ active: "a", hidden: [], order: known }, known, ["c"]);
  assert.deepEqual(restored, { active: "a", hidden: [], order: known });
});

test("a tool added after the state was saved appears at its default place and visibility", () => {
  const saved = { active: "a", hidden: [], order: ["a", "b", "d"] };
  const restored = restoreTools(saved, known, ["c", "e"]);
  assert.deepEqual(restored.order, ["a", "b", "c", "d", "e"]);
  assert.deepEqual(restored.hidden, ["c", "e"]);
  const shown = restoreTools(saved, known, []);
  assert.deepEqual(shown.hidden, []);
});
