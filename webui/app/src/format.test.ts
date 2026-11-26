import assert from "node:assert/strict";
import { test } from "node:test";

import { age, dayLabel, minutes, plainPreview, until } from "./format.ts";

const NOW = new Date(2026, 10, 8, 12, 0, 0);

test("age picks the largest whole unit", () => {
  const ago = (ms: number) => new Date(NOW.getTime() - ms).toISOString();

  assert.equal(age(ago(20_000), NOW.getTime()), "now");
  assert.equal(age(ago(4 * 60_000), NOW.getTime()), "4m");
  assert.equal(age(ago(3 * 3_600_000), NOW.getTime()), "3h");
  assert.equal(age(ago(2 * 86_400_000), NOW.getTime()), "2d");
  assert.equal(age(null), "");
});

test("day labels say today and yesterday, then the date", () => {
  assert.equal(dayLabel(new Date(2026, 10, 8, 1).toISOString(), NOW), "Today");
  assert.equal(dayLabel(new Date(2026, 10, 7, 23).toISOString(), NOW), "Yesterday");
  assert.match(dayLabel(new Date(2026, 10, 1, 9).toISOString(), NOW), /Nov/);
  assert.equal(dayLabel(null, NOW), "Earlier");
});

test("minutes reads as days, hours or minutes", () => {
  assert.equal(minutes(10080), "7 d");
  assert.equal(minutes(360), "6 h");
  assert.equal(minutes(15), "15 min");
});

test("until counts forward in the largest whole unit", () => {
  const ahead = (ms: number) => new Date(NOW.getTime() + ms).toISOString();

  assert.equal(until(ahead(20_000), NOW.getTime()), "soon");
  assert.equal(until(ahead(25 * 60_000), NOW.getTime()), "in 25m");
  assert.equal(until(ahead(3 * 3_600_000), NOW.getTime()), "in 3h");
  assert.equal(until(ahead(2 * 86_400_000), NOW.getTime()), "in 2d");
  assert.equal(until(null), "");
});

test("a preview drops Markdown syntax and keeps the words", () => {
  const text = "## Top AI News\n\n**Goldman Sachs** pulls [Claude Code](https://x.y)\n- one\n- `two`";
  assert.equal(plainPreview(text), "Top AI News Goldman Sachs pulls Claude Code one two");
});

test("a preview is cut with an ellipsis", () => {
  assert.equal(plainPreview("a".repeat(30), 10), `${"a".repeat(9)}…`);
});

test("a preview skips code blocks", () => {
  assert.equal(plainPreview("before\n```\nrm -rf /\n```\nafter"), "before after");
});
