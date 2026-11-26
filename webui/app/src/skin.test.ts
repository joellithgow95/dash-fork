import assert from "node:assert/strict";
import { test } from "node:test";

import { DEFAULT_SKIN, eyeColor, restoreSkin } from "./skin.ts";

test("a saved skin is restored only when its colour is known", () => {
  assert.deepEqual(restoreSkin({ color: "#3a77ff" }), { color: "#3a77ff" });
  assert.deepEqual(restoreSkin({ color: "red" }), DEFAULT_SKIN);
  assert.deepEqual(restoreSkin(null), DEFAULT_SKIN);
});

test("a skin saved with a Dash colour per character keeps Dash's colour", () => {
  assert.deepEqual(restoreSkin({ character: "dots", dashColor: "#3a77ff", dotsColor: "#57d2a4" }), { color: "#3a77ff" });
});

test("a skin saved with one colour and Dash shown keeps that colour", () => {
  assert.deepEqual(restoreSkin({ character: "dash", color: "#57d2a4" }), { color: "#57d2a4" });
});

test("a skin saved before characters existed keeps its colour", () => {
  assert.deepEqual(restoreSkin({ color: "#57d2a4", pattern: "spots" }), { color: "#57d2a4" });
});

test("a colour saved while Dots was shown is Dots' colour, not Dash's", () => {
  assert.deepEqual(restoreSkin({ character: "dots", color: "#57d2a4" }), DEFAULT_SKIN);
});

test("a retired character falls back to Dash and keeps its colour", () => {
  assert.deepEqual(restoreSkin({ character: "leap", color: "#57d2a4" }), { color: "#57d2a4" });
});

test("dark clay gets light eyes", () => {
  assert.equal(eyeColor("#2a2a2e"), "#f4f1ea");
  assert.equal(eyeColor("#ff7a3c"), "#15110f");
});
