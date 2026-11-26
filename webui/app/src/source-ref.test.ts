import assert from "node:assert/strict";
import { test } from "node:test";

import { isBuiltIn, sourceRef } from "./source-ref.ts";
import type { DataSource } from "./types.ts";

const STORED: DataSource = {
  checked_at: null,
  enabled: true,
  every_minutes: 60,
  id: 7,
  kind: "web",
  target: "https://s/",
};
const FEED = "https://github.com/whatever/dash/releases.atom";
const CONFIG: DataSource = {
  ...STORED,
  every_minutes: null,
  id: null,
  key: `config:atom:${FEED}`,
  kind: "atom",
  origin: "config",
  target: FEED,
};

test("only a source from config is built in, and an older server's source is not", () => {
  assert.equal(isBuiltIn(CONFIG), true);
  assert.equal(isBuiltIn({ ...STORED, origin: "stored" }), false);
  assert.equal(isBuiltIn(STORED), false);
});

test("a stored source is named by its id and a configured one by a url-safe ref", () => {
  const ref = sourceRef(CONFIG);

  assert.equal(sourceRef(STORED), "7");
  assert.match(ref, /^config-[A-Za-z0-9_-]+$/);
  assert.notEqual(ref, sourceRef({ ...CONFIG, key: "config:atom:https://other/" }));
  assert.equal(encodeURIComponent(ref), ref);
});
