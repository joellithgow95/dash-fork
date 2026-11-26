import { build } from "esbuild";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";

rmSync("dist", { recursive: true, force: true });
mkdirSync("dist", { recursive: true });

await build({
  entryPoints: ["src/main.ts"],
  bundle: true,
  format: "esm",
  target: "es2022",
  minify: true,
  sourcemap: true,
  outdir: "dist",
  splitting: true,
  chunkNames: "chunks/[name]-[hash]",
  tsconfig: "tsconfig.json",
  external: ["https://*"],
  legalComments: "none",
});

const hash = createHash("sha256").update(readFileSync("dist/main.js")).digest("hex").slice(0, 10);
const index = readFileSync("index.html", "utf8").replace(
  "/static/app/main.js",
  `/static/app/main.js?v=${hash}`,
);
writeFileSync("dist/index.html", index);
