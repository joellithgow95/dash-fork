## Context

The server already exposes everything the app needs: conversations and messages, job events over SSE, the inbox and its rules, memories, sources, connections, the live timeline and the workspace catalog. This change is the client, so it decides how that data is shown and kept in step, not what the server does.

## Decisions

### One store, rendered by small components

State lives in one store, and each element reads it and asks it to change. The store coalesces updates to one per animation frame, so a streamed reply of many small events renders once per frame. Elements hold only what they alone need, such as an open menu.

### Job events replay from the start, so a reconnect restarts the live reply

`GET /api/jobs/{id}/events` replays every event of the job on each connection. When the stream reconnects, the app clears the reply it was building and rebuilds it from the replay, instead of appending and showing the text twice. Jobs still running are kept in local storage so a reload follows them again.

### The Inbox is a list of conversations, not of items

An approval means little without its conversation, so cards group by conversation. A group that needs a decision sorts first, then one that is running, then the rest. Answering the last open approval of a turn follows the job the server starts to continue it.

### The page is for a phone first

Below 800px the rail is a drawer and the thread is an overlay. The height follows the visual viewport so the composer stays above the keyboard, safe-area insets are respected, and inputs are 16px so the browser does not zoom.

### Left navigates, right holds tools

The left sidebar changes the main column and nothing else. The right side is a 48px strip of tools; each icon opens one drawer beside it, and only one drawer is open at a time, so the icons are the tabs and there is no tab strip. Mixing the two (a sidebar entry that also opened a panel) made it unclear which side owned the page, so choosing a Knowledge entry no longer opens its drawer; the drawer's list is reached from the strip. Drawers are registered with `registerPanel({ id, label, icon, defaultVisible, badge, pip, render })` and the layout never names one. Order, hidden tools and the active drawer are pure functions in `strip-state.ts` and are kept in local storage; ids missing from saved state are added at their default place and visibility. The thread stays addressed by `?c=`, which is present only while Chat is open, and the open conversation survives a switch to another drawer so Workspace can use it. Chat stays mounted once opened so a draft survives; other drawers mount when opened.

The strip, sidebar, main column and drawer each sit in an explicit grid column. With the drawer closed it leaves the grid, and an implicit placement would let the strip fall into the drawer's zero-width column. Between 800 and 1199px the drawer overlays the page with a scrim instead of sharing the row; below 800px the strip is a bottom bar of the first 5 tools plus More, and a drawer is a full-screen sheet.

### The Workspace picker moved from the thread header to its own drawer

It needs room for hubs, repositories and a note, and it opened as an expander that pushed the conversation down. As a drawer it sits beside the conversation, and it says so when there is no thread or no catalog.

### The sidebar can be resized and collapsed

Width (200 to 420px) and collapsed state are pure helpers in `rail-size.ts` and are remembered. Collapsed it is 52px of icons grouped by dividers so the main column and a drawer can both be wide. Below 800px the sidebar is a drawer and the stored collapsed state is ignored.

### The sidebar is data, and lists open items in the center

The rail builds its groups from `NAV_GROUPS`, an array of `{ title, entries }`; an entry is `{ icon, label, view }`. Whether an entry has a right-hand panel is not repeated there: `SECTION_PANELS` in `panels.ts` maps a view to its panel id, so a later "Routines" entry in a new group is one array element, and a page-only entry (Apps) and a panel-backed one share the shape. The groups are Knowledge (Sources, Memories, Wiki) and Settings (Apps, Approval rules); Inbox, Timeline and Threads are unchanged.

The Wiki's master-detail pattern is generalised per section: the drawer is the list, choosing an item opens it in the center at `/<section>/<id>` and marks it in the drawer, and below 1200px the drawer closes. Item routing is one `itemId` in the store, read from the path and pushed to history like the wiki page was. The items come from the list endpoints (`/api/memories`, `/api/sources`, `/api/inbox/rules`), held in shared collections in the store so a change in a detail view shows in the panel; no single-item endpoints are added.

Decisions per section:

- **Memories: panel and center.** A memory can be long and its metadata (source, date, search distance) does not fit a list row. The center shows it whole with Search related and Delete. Distance exists only for search results, so it shows when the memory was reached through a search.
- **Sources: panel and center.** Each source has state to read (kind, schedule, last check) and four actions (pause, change interval, remove with the two-step confirm). Changing the interval is new and needs room. The list row stays a target plus one line.
- **Approval rules: panel and center.** A command can be many lines; the list shows one clamped line and the center shows it in full with when it was allowed and Revoke.
- **Apps: full page, no panel.** It is a handful of connections and the connect flow, with nothing to pick from a list and nothing a row cannot say. A panel would only duplicate the page.

The landing page of each panel-backed section (`/memories`, `/sources`, `/rules`, `/wiki`) is the existing full view, so adding, searching and bulk review still work and deep links still resolve; its rows open the item. A rail entry for such a section goes to the landing page and opens no drawer. Below 1200px a drawer covers the page, so it closes when an item is chosen. Delete, remove and revoke from a detail view return to the landing page.

### Routines are a new group with a drawer, a form and read-only built-ins

Routines are a sidebar group between Threads and Knowledge, one row per routine then the built-ins, and the center shows the item at `/routines/{id}`; `/routines/new` is the create form and editing swaps the detail for the same form. The list is one endpoint returning routines and built-ins together, so the store holds them beside the collections rather than in one. Schedule wording and cron building are a pure module (`schedule.ts`) so they are unit tested; unusual expressions show raw. A one-time run is sent as a local time with the routine's zone, which the server reads in that zone, and an edit sends the schedule only when it changed so the next run is not moved. Built-ins are explained rather than hidden, because they show how dash works inside: a CronJob enqueues, the worker acts. Their detail names the chart value that sets them and has no controls.

### Routines appear in both the sidebar and a drawer

The sidebar group is navigation to the pages, ending with All routines. The Routines drawer lists the same rows (dot, next run, built-ins) beside whatever page is open, so a person can pick a routine while reading a thread. It adds no endpoint.

### Threads: own chats in the sidebar, everything on an index

Routine runs, dreams and reviews outnumber chats and buried them, so the sidebar keeps the 8 latest chats and `/threads` holds the rest with filters by `origin`. The list is capped by the server, so filtering and search are client-side and the page says when it is capped. Origin, filtering and run status are pure modules (`origins.ts`, `runs.ts`) with unit tests. A routine's latest run is its newest conversation, so a run older than the cap reads as idle.

### Runs live on the detail page, not nested in the sidebar

Nesting runs under each routine would grow the rail by every run and bury the other groups. The detail page has room for title, age and status, and a run opens in the Chat drawer beside the routine it belongs to.

### The classic page is replaced, not kept behind a setting

Two pages would double what every later change has to touch. A missing bundle gets a 503 that says how to build it, which only happens when running from a checkout.

### The app sits at the top of the stack

The Inbox is the approvals view and needs `/api/inbox`, and the thread's picker needs `/api/workspace`. A bottom layer would have nothing to show, so this change builds on the layers that add them.
