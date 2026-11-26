import assert from "node:assert/strict";
import { test } from "node:test";

import {
  artifactContextPrefix,
  downloadFilename,
  formatBytes,
  formatJson,
  isBinaryKind,
  lineDiff,
  parseCsv,
} from "./artifacts.ts";

test("downloadFilename uses kind and language extensions", () => {
  assert.equal(downloadFilename("plan-a1b2", 2, "markdown"), "plan-a1b2-v2.md");
  assert.equal(downloadFilename("script-1", 1, "code", "Python"), "script-1-v1.py");
  assert.equal(downloadFilename("chart-9", 3, "svg"), "chart-9-v3.svg");
  assert.equal(downloadFilename("report-1", 1, "pdf"), "report-1-v1.pdf");
});

test("isBinaryKind and formatBytes handle binary artifact kinds and sizes", () => {
  assert.equal(isBinaryKind("image"), true);
  assert.equal(isBinaryKind("pdf"), true);
  assert.equal(isBinaryKind("file"), true);
  assert.equal(isBinaryKind("markdown"), false);
  assert.equal(isBinaryKind("svg"), false);
  assert.equal(formatBytes(512), "512 B");
  assert.equal(formatBytes(2048), "2.0 KB");
  assert.equal(formatBytes(2 * 1024 * 1024), "2.0 MB");
});

test("lineDiff identifies unchanged, removed and added lines", () => {
  const diff = lineDiff("a\nb\nc", "a\nx\nc\nd");
  assert.deepEqual(
    diff.map((line) => [line.type, line.text, line.oldLine, line.newLine]),
    [
      ["same", "a", 1, 1],
      ["del", "b", 2, null],
      ["add", "x", null, 2],
      ["same", "c", 3, 3],
      ["add", "d", null, 4],
    ],
  );
});

test("parseCsv handles quoted commas and escaped quotes", () => {
  const rows = parseCsv('name,note\n"Ada, L.","says ""hi"""\nBob,ok\n');
  assert.deepEqual(rows, [
    ["name", "note"],
    ["Ada, L.", 'says "hi"'],
    ["Bob", "ok"],
  ]);
});

test("formatJson pretty-prints valid JSON and reports errors on invalid JSON", () => {
  assert.equal(formatJson('{"a":1}').formatted, '{\n  "a": 1\n}');
  assert.equal(formatJson('{"a":1}').error, null);
  assert.notEqual(formatJson("{bad").error, null);
});

test("artifactContextPrefix includes title, id and version", () => {
  assert.equal(
    artifactContextPrefix("plan-1234", "Rollout Plan", 3),
    '[Regarding artifact "Rollout Plan" (id: plan-1234, v3)]',
  );
});
