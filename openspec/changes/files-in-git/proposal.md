## Why

Dash keeps content in two homes. The wiki lives as markdown in git in the sandbox, and the worker copies it into a `wiki_pages` table so the API can show it. Artifacts are created as files in a conversation's sandbox workspace and copied into `artifact_versions` rows. Hubs are git repositories in the sandbox that the UI can't see at all.

Each copy can drift from the files. On 2026-11-24 a wiki read cut off at 20,000 characters, and the mirror silently dropped 14 pages the git repository still held. Artifacts also accept only six text kinds, so an image, a PDF or any other file Dash makes can't be viewed. And the three features answer the same questions three ways: where content lives, how it is versioned, who may write it, and how a person sees it.

This change gives them one answer: **content is files in git repositories on the sandbox volume, and Postgres holds only data about those files.** The wiki becomes a hub, artifacts become files in a built-in `artifacts` hub, and one read-only files service lets the API and web UI browse, preview and diff any of them. This follows on from `add-session-hubs`, which left "moving the memory wiki onto a hub" out of scope.

## What Changes

- **A files service.** A read-only sidecar in the sandbox pod serves file trees, file contents at any commit, history and diffs, read from the bare repositories (git objects, never checked-out files). It mounts the volume read-only, and only `dash-api` can reach it. `dash-api` exposes it as `/api/files/{repo}/…` with size caps, content types taken from an allowlist by extension, attachment forcing for HTML/SVG on `/raw`, and isolated previews.
- **Two built-in hubs, `wiki` and `artifacts`,** created on first use like any hub and always present, whatever the catalog holds. Every hub the catalog names can be browsed through the files API.
- **The wiki is the `wiki` hub.** Chat still sees it read-only at `wiki/`. A writer (today the dream, later any workflow) works in its own clone and publishes by rebase, so the hub model replaces the shared directory. The format lint runs on publish. No `wiki_pages` Postgres mirror is created. `GET /api/wiki` and `GET /api/wiki/{name}` read through the files service.
- **Artifacts are files in the `artifacts` hub.** An artifact is one file at `<id>/<file name>`. Its row in Postgres keeps metadata only — id, title, kind, language, current version, conversation, hub and path — never file bytes. Versions are the commits that touch that path. Creating from a workspace path copies the file inside the sandbox, so binary files work and nothing passes through the worker. Text can still be passed inline or patched with `edits`. Rollback still appends a version. No `artifact_versions` table is created.
- **Any file type up to a cap.** Files in git are limited to `FILES_MAX_BYTES` (default 10 MB). The viewer previews markdown, HTML, SVG, code, CSV, JSON, images and PDF. Anything else is offered as a download. Larger media is out of scope (see design).

## Capabilities

### New Capabilities

- `files`: the files service, the files API, repository listing, size caps, content types and preview isolation.

### Modified Capabilities

- `wiki`: storage moves to the `wiki` hub, the mirror is removed, the API reads through `files`, and lint runs on publish.
- `workspace-hubs`: the built-in `wiki` and `artifacts` hubs.
- `artifacts`: storage and versions move to git; the API and previews read through `files`.
- `agent-tools`: publishing a workspace file copies it into the `artifacts` hub, whatever its type, up to the cap.

## Impact

- **Code:** `git` in the runtime `Dockerfile`, a `dash files` sidecar command, the files API router, the wiki and artifacts stores, the sandbox setup script (built-in hubs), the artifact tools, the Lit Wiki and Artifacts views, and tests. One clean migration (`0010_artifacts` in the consolidated `v2/*` stack) creates the metadata-only `artifacts` table with `hub` and `path`; `wiki_pages` and `artifact_versions` are never created.
- **Chart and compose:** a `files` sidecar in the sandbox pod (the dash image, volume mounted read-only), its port in the sandbox NetworkPolicy, and `FILES_URL` for `dash-api`. The sidecar is created only with `networkPolicies.enabled`, as Serena is. That setting is on by default, on Joel's cluster, and enabled in `values-local.yaml`. With it off (or without a sandbox), the wiki and artifacts APIs answer 503 and artifact tools are withheld: there is no fallback.
- **Operators:** `FILES_URL`, `FILES_MAX_BYTES`. On Joel's cluster, `jlithgow-ops` values gain the sidecar, and the hub's `migration/build_staging.py` commits wiki pages to the `wiki` hub, not `/config/shared/wiki`.
- **Other drafts:** `backlog/wiki-workflows` takes this change's wiki model. A run that writes the wiki gets a clone and publishes, so its lock goes, and its seeded workflow needs a later migration number than 0019.
- **Out of scope:** files larger than the cap and object storage (R2), a Gitea server and laptop sync, editing files in the UI, pinning a file from another hub as an artifact, and per-file permissions.
