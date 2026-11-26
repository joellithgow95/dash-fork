# Files in git - Design

## Today

| | Where the content is | What Postgres holds | How the UI sees it |
|---|---|---|---|
| Wiki | `/config/shared/wiki`, one shared git repo in the sandbox | `wiki_pages`, a full copy the worker rewrites after each dream and on start | Reads the copy |
| Hubs | `/config/hubs/<name>.git`, bare repos; each conversation gets a clone | Which conversation loaded which hub | Can't see them |
| Artifacts | Postgres; a workspace file is copied in when published | `artifacts` + `artifact_versions` with the full text of every version | Reads Postgres |

Three ways to store, version and show content, and two of them keep a copy that can drift. The 2026-11-24 bug was exactly that: `Wiki.pages()` read the whole wiki through one `run_command`-style call capped at 20,000 characters, and the mirror replaced 14 real pages with nothing.

## After

```
 web UI ── dash-api ──── Postgres: data ABOUT files
              │            • artifacts (id, title, conversation, hub, path)
              │            • which conversation loaded which hub
              │ HTTP, read-only, NetworkPolicy: dash-api only
              ▼
 dash-sandbox pod
   ├─ files sidecar ── reads git objects ──┐  (volume mounted read-only)
   └─ openssh (agent) ── clones, commits, publishes
                                           ▼
      /config/hubs/wiki.git   /config/hubs/artifacts.git   /config/hubs/<catalog hub>.git
```

One rule: **a file's bytes live in exactly one place, a bare git repository on the sandbox volume.** Writers work in clones and publish (the hubs model). Readers outside the sandbox go through the files service. Postgres never holds file content.

## Decisions

### 1. A read-only sidecar, not a shared mount, a mirror or Gitea

| Option | For | Against |
|---|---|---|
| **Files sidecar** (chosen) | Small HTTP surface; same pattern as Serena; works whichever node the API lands on; the API still holds no sandbox key | One more container |
| API mounts the sandbox volume read-only | No new process | The volume is `ReadWriteOnce`, so the API must be scheduled on the sandbox's node; the API gets raw filesystem access to agent-written files |
| Keep a Postgres mirror | Exists today | It drifts; it is the bug that started this |
| Gitea | Web UI, API, laptop sync and LFS for free | A whole service to run before Dash can show a wiki page; its auth and repo model become Dash's problem |

The files API is shaped so the sidecar can later be swapped for Gitea's API (tree, raw at a rev, log, diff) if Joel adopts Gitea for laptop sync. The bare repos can be pushed to Gitea without changing their layout.

The sidecar runs `dash files` from the dash image, so its code lives in this repo and is tested with it. The runtime `Dockerfile` adds `git` at build time (alongside `openssh-client`), and `dash files` passes `-c safe.directory=*` on every git call because the sidecar runs as `app` while `sshd` writes the volume as UID 1000 (`agent`).

### 2. The sidecar's threat model

The sidecar shares a pod with the agent, which has sudo in its own container. Everything the sidecar returns is treated as **written by the agent**:

- **The volume is mounted read-only** in the sidecar container (a real mount option, not advisory permissions). The agent can't change what the sidecar runs.
- **It reads git objects, not the working tree**: `git cat-file`, `ls-tree`, `log` and `diff` against the bare repos. No checked-out file is opened, so a symlink can't point outside a repo. Symlink entries in a tree are listed as symlinks and never followed.
- **Repo, revision and path are validated** before any git call: the repo must be a known hub name, the revision must be `main`, `main~N` or a 7–40 char lowercase hex commit id, and the path is relative with no `..`, no leading `/` and no NUL. Every git invocation separates paths with `--` so a path starting with `-` can never be parsed as a flag.
- **Sizes are capped**: a raw read stops at `FILES_MAX_BYTES`, a tree listing at 5,000 entries, and a log at 500 commits (using `git rev-list --count` to anchor version numbers when history exceeds 500 commits).
- **The API sets the content type from the path's extension, using an allowlist.** HTML and SVG on `/raw` always carry `Content-Disposition: attachment` so opening a `/raw` URL can never execute scripts on Dash's origin; previews go through `/preview`. Any non-allowlisted extension is served as `application/octet-stream` with `Content-Disposition: attachment`. Every `/raw` response carries `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, and `Content-Security-Policy: default-src 'none'; frame-ancestors 'self'` (which still permits `<img>` and inline PDF viewing).
- **Batched metadata reads:** `GET /api/wiki` needs `{name, title, updated_at, chars}` for every page. `dash files` serves this in two git calls (`git cat-file --batch` for blobs + one `git log --name-only` walk for latest timestamps) instead of spawning git subprocesses per page.
- **Reachability**: the sandbox NetworkPolicy admits the sidecar's port only from `dash-api`. As with Serena, the chart creates the sidecar only when `networkPolicies.enabled` is set, because the endpoint has no auth of its own. Compose has no network policies, so local dev relies on the compose network being private. `values-local.yaml` keeps `networkPolicies.enabled` on so local Rancher Desktop QA exercises the sidecar.
- **History stays append-only.** The built-in bare repos set `receive.denyNonFastForwards` and `receive.denyDeletes`, so artifact version numbers stay stable. Like the read-only clones, this stops accidents, not a determined agent with sudo.
- **If the agent kills or impersonates the sidecar** (it can't kill another container's processes, but it could bind the port if the sidecar is down), the worst case is agent-written content reaching the API. That is already the assumption above, so previews stay isolated (decision 6).

The wiki spec said "The API SHALL read only Postgres and SHALL NOT hold the sandbox key". The second half still holds: the API gets an HTTP URL, not SSH.

### 3. The wiki is a hub, and writers publish

The wiki moves from `/config/shared/wiki` to the bare repo `/config/hubs/wiki.git`.

- **Chat** gets it read-only at `wiki/`, as today. Because read-only mounts are `chmod -R a-w` and parallel tool calls can run concurrently inside one turn, chat never mutates a frozen clone in place with `git reset`. Instead, before a command runs, the setup checks `wiki.git`'s `HEAD` SHA against the current symlink target; when `HEAD` has advanced, it builds a new frozen copy into `.wiki.<sha>` and atomically flips the symlink (`ln -sfn`, matching `_place`). `read_wiki` and `search_wiki` read that clone instead of `/config/shared/wiki`.
- **The last-dream time moves only when the publish succeeds**, not just the commit. Otherwise a conflicting publish would lose those conversations for good, because the clone is deleted with the conversation.
- **A writer** (the dream today; any workflow once `wiki-workflows` lands) gets a writable clone at `wiki/`. At the end of its run, the system commits with the run's summary and publishes: fetch, rebase, push, up to three tries, exactly as `publish_hub` does. Unpublished changes in a clone are lost when the conversation is deleted (`stack/sandbox-cleanup`), so the run publishes before it finishes.
- **A conflict** aborts the rebase, leaves the hub unchanged and puts the conflicting pages in the run's inbox note. The next run sees the hub as it is and redoes the work.
- **Lint runs on publish**, against the clone's tree after the rebase and before the push. Problems don't block the push (today's dream doesn't block either). They go in the inbox note.
- **Undo** a run is `git revert` of its commits, published the same way. This replaces the lock and shared-directory model in `backlog/wiki-workflows`: concurrent writers each rebase, and a real conflict is reported rather than prevented.

### 4. An artifact is one file in the `artifacts` hub

- **Layout:** `artifacts.git` holds `<id>/<file name>`, for example `q4-plan/plan.md` or `toolhead/render.png`. One file per artifact in v1. The folder leaves room for an artifact's own assets later. When creating an artifact inline without a workspace `path`, `<file name>` is derived from the title slug plus the extension for `kind`/`language` (falling back to `artifact.<ext>`).
- **Postgres:** `artifacts` keeps metadata only — `id`, `title`, `kind`, `language`, `current_version`, `conversation_id`, timestamps, `hub` (always `artifacts` in v1) and `path` — never file bytes. Keeping `kind`, `language`, and `current_version` on the row (updated on write) lets `GET /api/artifacts` list and filter in one SQL query without N+1 `git log` calls.
- **Versions are the commits that touch the path,** numbered from 1 oldest. History is append-only, because nothing in Dash rewrites a hub's `main`, so the numbers are stable. Each commit's message is the version's summary, with trailers `Dash-Conversation:` and `Dash-Message:` replacing the `message_id` column. If an update or rollback writes bytes identical to `HEAD`, it is a no-op returning the current version rather than failing `git commit`.
- **Write ordering:** on create, commit and push to `artifacts.git` first, then insert the Postgres row (an unreferenced commit in git is harmless, whereas a dangling DB row 404s). On delete, delete the Postgres row first, then commit the file's removal in `artifacts.git`.
- **Creating from a workspace path** runs inside the sandbox: copy the file into a clone of `artifacts`, commit and publish. The bytes never pass through the worker or a tool argument, so binary files work and the 20,000-character cap doesn't apply.
- **Inline `content` and `edits`** still work for text. This needs a new write path, because `Sandbox.run` sets stdin to `/dev/null` and `run_command` output is capped. `Sandbox.write_file` sends the bytes over the ssh connection's stdin to a small script that writes them into the clone, the counterpart of `read_file`. `edits` are applied by the worker to the current version (read from the files service) and written back the same way. The replay of old versions (decision 7) uses the same path.
- **API writes go through the worker.** `POST /api/artifacts`, new versions, rollback and delete are synchronous today, and the API holds no SSH key. Each one queues an `artifact_write` job on the existing Redis queue and waits up to 30 seconds for its result, returning 504 on timeout (intentional simplicity over adding another Redis stream; on a 1-worker cluster a UI write behind a long turn can time out and still complete once picked up). The worker does the sandbox write and emits the `artifact` event. The sidecar stays read-only; giving it write access would undo decision 2.
- **No-sandbox behavior:** when `SANDBOX_HOST` is unset, `artifact_tools` are withheld (same as `wiki_tools` and `hub_tools`), and `/api/artifacts` answers 503 when `FILES_URL` is unset.
- **Rollback** commits the old version's bytes as a new commit. It is still append-only.
- **Writing artifacts still needs no approval.** It only commits to Dash's own `artifacts` hub, which is the same reasoning as today's `READ_ONLY` metadata.

The row naming a `hub` means a later change can pin a file in any hub (a wiki page or a plan in a project hub) as an artifact without copying it.

### 5. Binary files: a cap now, object storage later

Git handles small binaries well and large ones badly. Status 2026-11-12 ruled out GitHub LFS and pointed large media at Cloudflare R2.

- v1: any file up to `FILES_MAX_BYTES` (default 10 MB) goes in git. A larger one is refused with a message saying so.
- Later: files over the cap go to R2 with the artifact row holding the object key. This is out of scope here, and the API shape (`raw`, `preview`) doesn't change when it lands.

### 6. Previews keep today's isolation (hardened for direct tabs)

The artifacts preview rules move to the files API and apply to any HTML or SVG file in any hub: strict CSP including `sandbox allow-scripts allow-forms allow-downloads;` (so even clicking "Open tab" to visit `/preview` as a top-level document gets an opaque `null` origin), `nosniff`, `no-referrer`, `SAMEORIGIN`, `no-store`, and an `<iframe sandbox="allow-scripts allow-forms allow-downloads">` without `allow-same-origin`. Non-HTML/SVG files answer 415 on `/preview` (replacing the escaped `<pre>` HTML fallback). SVG can run scripts, so it keeps the iframe. Images render as `<img>` from the raw URL. PDFs render in the browser's viewer from the raw URL with `Content-Type: application/pdf` and `Content-Security-Policy: default-src 'none'; frame-ancestors 'self'`. Markdown, code, CSV and JSON render natively, as today.

### 7. Seeding (clean-slate `v2/*` stack)

In the consolidated `v2/*` stack, Postgres starts cleanly without `wiki_pages` or `artifact_versions`:

1. **Migration `0010_artifacts`** creates the metadata-only `artifacts` table with non-null `hub` and `path` columns directly.
2. **On start, the worker** creates the built-in hubs if they are missing (idempotently, safe when multiple workers boot together):
   - **wiki:** if `/config/shared/wiki` exists, `wiki.git` is made as a bare clone of it (no seed commit) and the old directory is renamed `wiki.moved`. Otherwise `wiki.git` is seeded with `WIKI.md` and `_index.md` only.
   - **artifacts:** seeded with an `AGENTS.md`.

Postgres never holds file content or mirror rows.

## Spec mechanics

`wiki`, `workspace-hubs` and `artifacts` exist only in unarchived changes (`add-memory-wiki`, `add-session-hubs`, `add-artifacts`), not in `openspec/specs`. The deltas here are written against those changes' requirements and apply once they are archived. No stack change has done this before. The draft was not run through `openspec validate`, because the CLI isn't installed and CI doesn't run it.

## Open questions

- **One Knowledge browser or three views?** The API makes a single file browser over every hub easy. The draft keeps the Wiki and Artifacts views and adds hub browsing under Knowledge (`files`), then merges them later if it feels right.
- **Hub write access from the UI.** Out of scope, but editing a wiki page in the browser would be a commit by "Joel", published through the same path.
- **Does the dream keep its own job until `wiki-workflows` lands?** The draft assumes yes, only switching it to a clone and publish.
