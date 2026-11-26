import assert from "node:assert/strict";
import { test } from "node:test";

import { DEFAULT_MODE, modeChoices, modeInfo, selectable } from "./modes.ts";

test("skipping approvals is offered only when the operator allows it", () => {
  assert.equal(selectable(true).some((info) => info.mode === "dangerously_skip"), true);
  assert.equal(selectable(false).some((info) => info.mode === "dangerously_skip"), false);
});

test("an unknown or missing mode reads as the default", () => {
  assert.equal(modeInfo(undefined).mode, DEFAULT_MODE);
});

test("only skipping approvals is marked dangerous", () => {
  assert.deepEqual(
    selectable(true).filter((info) => info.danger).map((info) => info.mode),
    ["dangerously_skip"],
  );
});

test("the composer's mode choices carry each mode's hint and danger flag", () => {
  const choices = modeChoices(true);

  assert.equal(choices.length, selectable(true).length);
  assert.equal(choices.find((choice) => choice.id === "dangerously_skip")?.danger, true);
  assert.equal(modeChoices(false).some((choice) => choice.id === "dangerously_skip"), false);
});
