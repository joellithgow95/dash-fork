import assert from "node:assert/strict";
import { test } from "node:test";

import { NAV_GROUPS } from "./nav.ts";
import { sectionPanel } from "./panels.ts";

test("the sidebar groups Knowledge and Settings in order", () => {
  assert.deepEqual(
    NAV_GROUPS.map((group) => [group.title, group.entries.map((entry) => entry.label)]),
    [
      ["Knowledge", ["Sources", "Memories", "Wiki", "Artifacts", "Files"]],
      ["Settings", ["Apps", "Approval rules"]],
    ],
  );
});

test("every view appears once in the sidebar", () => {
  const views = NAV_GROUPS.flatMap((group) => group.entries.map((entry) => entry.view));
  assert.equal(new Set(views).size, views.length);
});

test("sections with a list panel are known and full pages are not", () => {
  assert.equal(sectionPanel("sources"), "sources");
  assert.equal(sectionPanel("rules"), "rules");
  assert.equal(sectionPanel("memories"), "memories");
  assert.equal(sectionPanel("workflows"), undefined);
  assert.equal(sectionPanel("threads"), undefined);
  assert.equal(sectionPanel("wiki"), "wiki");
  assert.equal(sectionPanel("artifacts"), "artifacts");
  assert.equal(sectionPanel("files"), undefined);
  assert.equal(sectionPanel("apps"), undefined);
});
