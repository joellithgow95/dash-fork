import type { ArtifactKind } from "./types.ts";

export const ARTIFACT_KINDS: ArtifactKind[] = [
  "markdown",
  "html",
  "svg",
  "code",
  "csv",
  "json",
  "image",
  "pdf",
  "file",
];

export const KIND_LABELS: Record<ArtifactKind, string> = {
  code: "Code",
  csv: "CSV",
  file: "File",
  html: "HTML",
  image: "Image",
  json: "JSON",
  markdown: "Markdown",
  pdf: "PDF",
  svg: "SVG",
};

const EXTENSIONS: Record<ArtifactKind, string> = {
  code: "txt",
  csv: "csv",
  file: "bin",
  html: "html",
  image: "png",
  json: "json",
  markdown: "md",
  pdf: "pdf",
  svg: "svg",
};

const BINARY_KINDS = new Set<ArtifactKind>(["image", "pdf", "file"]);

export function isBinaryKind(kind: ArtifactKind): boolean {
  return BINARY_KINDS.has(kind);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const LANGUAGE_EXTENSIONS: Record<string, string> = {
  bash: "sh",
  css: "css",
  go: "go",
  html: "html",
  javascript: "js",
  js: "js",
  json: "json",
  py: "py",
  python: "py",
  rs: "rs",
  rust: "rs",
  sh: "sh",
  shell: "sh",
  sql: "sql",
  ts: "ts",
  typescript: "ts",
  yaml: "yaml",
  yml: "yml",
};

export function downloadFilename(
  id: string,
  version: number,
  kind: ArtifactKind,
  language?: string | null,
): string {
  const stem = id.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-|-$/g, "") || "artifact";
  const ext =
    kind === "code" && language
      ? (LANGUAGE_EXTENSIONS[language.trim().toLowerCase()] ?? "txt")
      : EXTENSIONS[kind];
  return `${stem}-v${version}.${ext}`;
}

export interface DiffLine {
  newLine: number | null;
  oldLine: number | null;
  text: string;
  type: "add" | "del" | "same";
}

const MAX_LCS_CELLS = 400_000;

export function lineDiff(before: string, after: string): DiffLine[] {
  const a = before ? before.split("\n") : [];
  const b = after ? after.split("\n") : [];
  if (a.length * b.length > MAX_LCS_CELLS) {
    return [
      ...a.map((text, index) => ({ newLine: null, oldLine: index + 1, text, type: "del" as const })),
      ...b.map((text, index) => ({ newLine: index + 1, oldLine: null, text, type: "add" as const })),
    ];
  }
  const rows = a.length + 1;
  const cols = b.length + 1;
  const dp = new Int32Array(rows * cols);
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      dp[i * cols + j] =
        a[i] === b[j]
          ? dp[(i + 1) * cols + (j + 1)]! + 1
          : Math.max(dp[(i + 1) * cols + j]!, dp[i * cols + (j + 1)]!);
    }
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      out.push({ newLine: j + 1, oldLine: i + 1, text: a[i]!, type: "same" });
      i += 1;
      j += 1;
    } else if (dp[(i + 1) * cols + j]! >= dp[i * cols + (j + 1)]!) {
      out.push({ newLine: null, oldLine: i + 1, text: a[i]!, type: "del" });
      i += 1;
    } else {
      out.push({ newLine: j + 1, oldLine: null, text: b[j]!, type: "add" });
      j += 1;
    }
  }
  while (i < a.length) {
    out.push({ newLine: null, oldLine: i + 1, text: a[i]!, type: "del" });
    i += 1;
  }
  while (j < b.length) {
    out.push({ newLine: j + 1, oldLine: null, text: b[j]!, type: "add" });
    j += 1;
  }
  return out;
}

export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i]!;
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') {
        cell += '"';
        i += 1;
      } else if (ch === '"') {
        quoted = false;
      } else {
        cell += ch;
      }
      continue;
    }
    if (ch === '"') {
      quoted = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i += 1;
      row.push(cell);
      if (row.some((value) => value.length > 0)) rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  row.push(cell);
  if (row.some((value) => value.length > 0)) rows.push(row);
  return rows;
}

export function formatJson(text: string): { error: string | null; formatted: string } {
  try {
    return { error: null, formatted: JSON.stringify(JSON.parse(text), null, 2) };
  } catch (error) {
    return { error: error instanceof Error ? error.message : "Invalid JSON", formatted: text };
  }
}

export function artifactContextPrefix(id: string, title: string, version: number): string {
  return `[Regarding artifact "${title}" (id: ${id}, v${version})]`;
}
