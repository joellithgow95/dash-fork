# Implementation Tasks

Clean-slate Option B layout for the consolidated `v2/*` stack (`v2/files`, stacked on `v2/agent-controls`, ahead of `v2/workflows`). No `wiki_pages` or `artifact_versions` tables are created.

## 1. Files service, API and built-in hubs

- [ ] `Dockerfile`: install `git` in the runtime image alongside `openssh-client`
- [ ] `dash files`: a read-only HTTP service over `/config/hubs/*.git` (tree, raw, log, diff, batched page summaries) using git objects only with `-c safe.directory=*` and `--` path separators; repo, path and hex-SHA revision checks; size and count caps; `git rev-list --count` version anchoring
- [ ] `dash-api` router `/api/files`, with `FILES_URL` and `FILES_MAX_BYTES`, content-type allowlist, `attachment` forcing for HTML/SVG and unknown types on `/raw`, `default-src 'none'; frame-ancestors 'self'` + `nosniff` + `no-store` on `/raw`, and `sandbox` CSP directive on `/preview`
- [ ] Chart: the `files` container in the sandbox pod (dash image, volume read-only, non-root), its port in the NetworkPolicy from `dash-api` only, created only with `networkPolicies.enabled` (enabled in `values-local.yaml` too); compose service
- [ ] Built-in `wiki` and `artifacts` hubs created by the worker at start (`wiki` cloned from `/config/shared/wiki` when present, with no seed commit); `receive.denyNonFastForwards` and `receive.denyDeletes` set; reserved names refused in the catalog and by `mount_hub`
- [ ] Tests: traversal, leading-`-` path, symlink entries, unknown hub and revision, a file over the cap, `/raw` attachment + CSP headers on HTML/SVG, `/preview` `sandbox` CSP header, built-in hubs created once

**Spec:** `specs/files`, `specs/workspace-hubs`

---

## 2. Wiki on the `wiki` hub

- [ ] Chat mounts the `wiki` hub read-only at `wiki/`, atomically symlink-swapped when `wiki.git`'s `HEAD` advances; `read_wiki` and `search_wiki` read the clone, not `/config/shared/wiki`
- [ ] The dream gets a writable clone and publishes at the end (rebase, three tries, conflicts reported); the last-dream time moves only on a successful publish
- [ ] Lint runs on the clone after the rebase and before the push
- [ ] `/api/wiki` and `/api/wiki/{name}` read through the files service (no `wiki_pages` table or mirror)
- [ ] Tests: a wiki over 20,000 characters lints clean; a conflicting publish; the move keeps history

**Spec:** `specs/wiki`

---

## 3. Artifacts in the `artifacts` hub

- [ ] Migration `0010_artifacts`: metadata-only `artifacts` table with non-null `hub`, `path`, `kind`, `language`, `current_version`
- [ ] `Sandbox.write_file`: bytes over ssh stdin into a clone, the counterpart of `read_file`
- [ ] `artifact_write` worker job; API write endpoints queue it and wait up to 30 s (504 on timeout)
- [ ] Artifact tools: withhold when `SANDBOX_HOST` is unset; create and update from a workspace path by copying in the sandbox; inline content (deriving `<file name>`) and `edits` through a clone; push before DB insert on create, delete DB row before git removal on delete; no-op on identical bytes; rollback as a new commit; the cap
- [ ] Artifacts API: keep `kind`, `language`, `current_version` on Postgres rows for fast list/filter; versions from the hub's log; raw and preview (415 for non-HTML/SVG) via the files API; 503 when `FILES_URL` is unset; delete commits the removal
- [ ] Kind derived from the file name, adding `image`, `pdf` and `file`
- [ ] Inbox `leave_message` accepts optional `artifact_id`
- [ ] Tests: binary publish, oversized publish, inline & patch updates, no-op commit, rollback, delete keeping history, inbox links

**Spec:** `specs/artifacts`, `specs/agent-tools`

---

## 4. UI views (in `v2/ui`)

- [ ] Lit viewer: Markdown, HTML/SVG (hardened sandboxed iframe), code, CSV, JSON, image (`<img>`), PDF (inline viewer), download for other files, plus hub file browsing (`/files`)
