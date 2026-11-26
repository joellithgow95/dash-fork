import assert from "node:assert/strict";
import { test } from "node:test";

import { activeModel, choosable, DEFAULT_MODEL, modelChoices, modelLabel } from "./models.ts";

const OPTIONS = [
  { id: DEFAULT_MODEL, label: "Default" },
  { id: "mac", label: "MacBook 27B" },
];

test("a conversation with no model is on the default", () => {
  assert.equal(activeModel(OPTIONS, null), DEFAULT_MODEL);
  assert.equal(activeModel(OPTIONS, undefined), DEFAULT_MODEL);
});

test("a model that left the config reads as the default, as the worker runs it", () => {
  assert.equal(activeModel(OPTIONS, "gone"), DEFAULT_MODEL);
  assert.equal(modelLabel(OPTIONS, "gone"), "Default");
});

test("a chosen model shows its label", () => {
  assert.equal(modelLabel(OPTIONS, "mac"), "MacBook 27B");
});

test("the picker shows only when there is something besides the default", () => {
  assert.equal(choosable([]), false);
  assert.equal(choosable([OPTIONS[0]!]), false);
  assert.equal(choosable(OPTIONS), true);
});

test("the composer offers models only when there is a choice to make", () => {
  assert.deepEqual(modelChoices([OPTIONS[0]!]), []);
  assert.deepEqual(modelChoices(OPTIONS).map((choice) => choice.id), [DEFAULT_MODEL, "mac"]);
});
