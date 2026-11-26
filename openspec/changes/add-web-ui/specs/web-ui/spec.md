# web-ui Specification

## Purpose

Let a person see what the agent needs from them and answer it, follow and steer conversations, and manage memories, sources, connected apps and approval rules, from a phone or a desktop.

## ADDED Requirements

### Requirement: The server serves the web app at every client path

The server SHALL answer `/`, `/inbox`, `/timeline`, `/memories`, `/apps`, `/sources`, `/rules`, `/wiki`, `/wiki/{name}`, `/data`, `/live` and `/c/{conversation_id}` with the web app's index, with `cache-control: no-cache`, and serve the built files under `/static`.

#### Scenario: A deep link

- **WHEN** a browser requests `/c/<id>`
- **THEN** it receives the index, and the app opens that conversation

#### Scenario: The bundle is not built

- **WHEN** the index is missing
- **THEN** the response is 503 and says to run `npm run build` in `webui/app`

### Requirement: The Inbox lists what needs a person, grouped by conversation

The Inbox SHALL show open inbox items as cards grouped by conversation. A group holding an approval SHALL come first, then a group whose conversation is running, then the rest. The app SHALL show how many approvals are open from every view.

#### Scenario: An approval waits

- **WHEN** the agent asks to run a tool that is set to ask
- **THEN** the Inbox shows a card for it at the top, and every other view shows "1 need you"

### Requirement: An approval is answered on its card

A card SHALL offer Allow, Always allow and Deny. After the last open approval of a turn is answered, the app SHALL follow the job the server starts to continue that turn and show its reply in the thread.

#### Scenario: The last approval is answered

- **WHEN** a person taps Allow on the only open approval of a turn
- **THEN** the card is resolved and the thread streams the rest of the reply

#### Scenario: A reply fails

- **WHEN** the continuing job ends with an error
- **THEN** the thread shows the error and keeps the reply it had

### Requirement: A conversation opens as a thread that streams the reply

Opening a conversation SHALL show its messages and follow its running job. A reply SHALL appear as it streams, with reasoning and tool calls in the order they happened. When the event stream reconnects, the app SHALL rebuild the live reply from the replay instead of appending to it. Jobs still running when the page closes SHALL be followed again when it opens.

#### Scenario: The connection drops mid-reply

- **WHEN** the stream reconnects and the server replays the job's events
- **THEN** the reply shows each part once

#### Scenario: A reload during a reply

- **WHEN** a person reloads while a job runs
- **THEN** the thread follows the same job and finishes the reply

### Requirement: The right side is a tool strip with one drawer at a time

A 48px strip SHALL be pinned to the far right at every width of 800px and above, whether or not a drawer is open, with one icon per visible tool and a label on hover. Choosing an icon SHALL open that tool's drawer beside the strip, and choosing the active icon, the drawer's close button or Escape SHALL close it. Only one drawer SHALL be open. Each of the strip, sidebar, main column and drawer SHALL sit in its own grid column.

#### Scenario: Open and close

- **WHEN** a person chooses Wiki, then chooses Wiki again
- **THEN** the Wiki drawer opens beside the strip and then closes, and the strip stays 48px wide both times

#### Scenario: The drawer is closed

- **WHEN** no drawer is open
- **THEN** the strip is 48px wide at the right edge and the main column fills the rest

#### Scenario: Escape

- **WHEN** a person presses Escape with a drawer open and no menu open
- **THEN** the drawer closes

### Requirement: The strip can be reordered, edited and is remembered

A person SHALL be able to reorder icons by dragging, or with Alt+Left and Alt+Right on a focused icon, and Alt+1 to Alt+9 SHALL toggle the Nth visible tool. A plus at the bottom SHALL open a menu with a checkbox per tool to show or hide it. The order, the hidden tools, the active drawer and the drawer width SHALL be remembered across reloads, and the app SHALL work when storage is unavailable.

#### Scenario: Reorder with the keyboard

- **WHEN** a person focuses the Wiki icon and presses Alt+Up or Alt+Left
- **THEN** it moves before its neighbour and keeps focus

#### Scenario: Hide a tool

- **WHEN** a person clears Sources in the plus menu
- **THEN** its icon leaves the strip and Alt+N counts only the icons that remain

#### Scenario: Reload

- **WHEN** a person reloads with Timeline shown and the Wiki drawer open
- **THEN** the same order, hidden tools and open drawer return

#### Scenario: A tool added later

- **WHEN** saved state predates a new tool
- **THEN** the tool appears at its default place, hidden if it is hidden by default

### Requirement: The drawers are the tools

The tools SHALL be Chat, Inbox, Threads, Timeline, Routines, Memories, Wiki, Sources, Approval rules, Apps and Workspace, each registered through the panel registry. Timeline and Apps SHALL be hidden by default. The Inbox icon SHALL show the count of open approvals, and the Chat icon SHALL show a pulsing pip while the open thread runs and an amber one while it waits on a person.

#### Scenario: Approve from the Inbox drawer

- **WHEN** a person chooses Allow on an approval in the Inbox drawer
- **THEN** the approval is answered and leaves the list, and a message opens its thread when chosen

#### Scenario: Choose a thread

- **WHEN** a person chooses a thread in the Threads drawer
- **THEN** the Chat drawer opens on it

#### Scenario: Choose a routine

- **WHEN** a person chooses a routine in the Routines drawer
- **THEN** the main column shows `/routines/{id}`

#### Scenario: Workspace with no thread

- **WHEN** the Workspace drawer opens with no thread open, or the server has no hubs or repositories
- **THEN** it says so instead of showing a picker

### Requirement: A thread is the Chat drawer

Opening a conversation SHALL open the Chat drawer on it, and `/c/<id>` and `?c=<id>` SHALL still do so. The URL SHALL carry `?c=` only while the Chat drawer is open. Deleting a thread SHALL be in a menu in the thread header and SHALL need a second tap. Switching to another drawer SHALL keep the conversation and the draft.

#### Scenario: Delete

- **WHEN** a person opens the header menu and taps Delete thread once
- **THEN** it asks "Tap again to delete" and the thread is not deleted until a second tap

#### Scenario: Deep link

- **WHEN** a person opens `/?c=<id>`
- **THEN** the Chat drawer is open on that thread

#### Scenario: Keep the draft

- **WHEN** a person types in Chat, opens Inbox, and returns to Chat
- **THEN** the draft is still there

### Requirement: Memories can open beside a conversation

Memories SHALL be a drawer with the same list and search as the Memories view. Choosing a recalled memory in a thread SHALL open the Memories drawer searched for it.

#### Scenario: From a recalled memory

- **WHEN** a person chooses a recalled memory
- **THEN** the Memories drawer opens searched for that text

### Requirement: A thread shows and changes its mode

A thread's header SHALL show the conversation's mode and let a person choose another, each with a one-line description, through `PUT /api/conversations/{id}/mode`. Skipping approvals SHALL be marked as dangerous and SHALL NOT be offered when `/api/config` says `allow_skip` is false. In plan mode the thread SHALL show a banner with Approve plan, which calls `POST /api/conversations/{id}/plan/approve`.

#### Scenario: Choose a mode

- **WHEN** a person opens the mode menu and chooses Manual
- **THEN** the header shows Manual, and the next turn asks about every tool call

#### Scenario: Approve a plan

- **WHEN** a person in plan mode taps Approve plan
- **THEN** the banner goes away and the header shows Fast forward

### Requirement: A thread can stop a reply and choose what the conversation loads

A running reply SHALL have a Stop control that asks the server to stop the job. When the server has a workspace catalog, the Workspace drawer SHALL list its hubs and repositories for the open thread and let a person load each read-only or writable, or unload it. With an empty catalog the drawer SHALL say so.

#### Scenario: Load a hub

- **WHEN** a person loads a hub writable in a thread
- **THEN** the conversation's workspace is replaced with that selection, and a failure is shown in the picker, not as a chat error

### Requirement: Recalled memories can be expanded

A reply that recalled memories SHALL show how many, and expanding it SHALL list each recalled memory. Choosing one SHALL open Memories searched for it, as a panel on wide screens and as the Memories view on narrow ones.

#### Scenario: Expanding

- **WHEN** a person expands "Recalled 2 memories"
- **THEN** both are listed

#### Scenario: Choosing one

- **WHEN** a person chooses a recalled memory on a wide screen
- **THEN** the Memories panel opens beside the thread, searched for that text

### Requirement: The wiki can be browsed in a drawer

The Wiki drawer SHALL list the pages from `GET /api/wiki` with their title and last update. Choosing one SHALL open it in the main column at `/wiki/{name}`, rendered as markdown from `GET /api/wiki/{name}`, and the drawer SHALL mark it as the open page. A link to another page (`name.md`) SHALL open that page the same way.

#### Scenario: Open a page

- **WHEN** a person chooses a page in the Wiki drawer
- **THEN** the main column shows its rendered text at `/wiki/{name}`, and below 1200px the drawer closes

#### Scenario: No pages yet

- **WHEN** the wiki is off or has not been mirrored
- **THEN** the drawer says the wiki fills in after the next dream

### Requirement: The sidebar navigates the main column only

The sidebar SHALL show, top to bottom, Inbox and Timeline; Threads; Routines; a Knowledge group (Sources, Memories, Wiki); and a Settings group (Apps, Approval rules). Choosing an entry SHALL change the main column and SHALL NOT open, close or toggle a drawer. The Routines group SHALL end with All routines, which opens `/routines`.

#### Scenario: Open a section

- **WHEN** a person chooses Sources with no drawer open
- **THEN** the main column shows the Sources page and no drawer opens

#### Scenario: All routines

- **WHEN** a person chooses All routines
- **THEN** the main column shows `/routines`

### Requirement: The sidebar can be resized and collapsed

On screens 800px and wider the sidebar's right edge SHALL be draggable between 200px and 420px, reset to 256px by a double click, and remembered. A button in its header and Ctrl or Cmd+B SHALL collapse it to a 52px strip of icons grouped by dividers with a label on hover, a dot on Inbox while approvals are open, theme choices A, L and D, and only the All threads icon for threads. Dragging the collapsed edge past 120px or the button SHALL expand it.

#### Scenario: Collapse

- **WHEN** a person presses Ctrl+B
- **THEN** the sidebar is 52px wide and the main column grows

#### Scenario: Drag open

- **WHEN** a person drags the collapsed edge to 300px
- **THEN** the sidebar expands to 300px and remembers it

### Requirement: A memory opens in the main column from its drawer

The Memories drawer SHALL list memories with a search box. Choosing one SHALL open it at `/memories/{id}` with its full text, source, date, search distance when known, Search related and Delete, and the drawer SHALL mark it as open. `/memories` SHALL remain the full Memories view.

#### Scenario: Choose a memory

- **WHEN** a person chooses a memory in the drawer
- **THEN** the main column shows it at `/memories/{id}`, and below 1200px the drawer closes

#### Scenario: Delete

- **WHEN** a person deletes the open memory
- **THEN** it is removed and the main column returns to `/memories`

### Requirement: A source opens in the main column from its drawer

The Sources drawer SHALL list sources. Choosing one SHALL open it at `/sources/{id}` with its address, kind, status, schedule and last check, a control to change the interval, Pause or Resume, and Remove after a second confirming tap. `/sources` SHALL remain the full Sources view.

#### Scenario: Change the interval

- **WHEN** a person picks another interval on the open source
- **THEN** the source is updated with that interval and the panel shows it

#### Scenario: Remove from the detail

- **WHEN** a person taps Remove once on the open source
- **THEN** the button asks "Remove?" and nothing is deleted until a second tap

### Requirement: Sources set in config are shown as built in

A source whose `origin` is `config` SHALL be marked "Built in · set in config" in the Sources view, the Sources panel and the source detail, and SHALL have no Pause, Resume, interval or Remove. The detail SHALL say that the operator set it in the chart and where to change it. A source with no `origin`, from an older server, SHALL be treated as stored.

#### Scenario: A built-in source

- **WHEN** a person opens a source whose `origin` is `config`
- **THEN** the detail shows the badge and a sentence about the chart values, and no control that changes it

#### Scenario: An older server

- **WHEN** the sources carry no `origin`
- **THEN** every source shows its Pause and Remove controls as before

### Requirement: An approval rule opens in the main column from its drawer

The Approval rules drawer SHALL list rules with a one-line summary. Choosing one SHALL open it at `/rules/{id}` with the tool, the whole command, when it was allowed and Revoke. `/rules` SHALL remain the full view.

#### Scenario: A long command

- **WHEN** a person chooses a rule whose command spans lines
- **THEN** the main column shows the whole command and the panel shows its first line clamped

#### Scenario: A rule that is gone

- **WHEN** a person opens `/rules/{id}` for a rule that was revoked
- **THEN** the page says there is no such rule

### Requirement: Messages and prompts are shown as Markdown

The app SHALL render the text of an inbox message and of a routine run's prompt as Markdown, with headings, emphasis, lists and links, and SHALL show a message's preview in the list as plain words without Markdown syntax. A person's own chat message SHALL keep its line breaks and not be formatted.

#### Scenario: A message the agent left

- **WHEN** an inbox message body has `##` headings and `**bold**` titles
- **THEN** the expanded card shows headings and bold text, and the collapsed card's preview shows the words only

#### Scenario: A routine's prompt

- **WHEN** a person opens a routine run
- **THEN** its first message is shown in its own block with the prompt's formatting and links

### Requirement: The Timeline lists every job

The Timeline SHALL list jobs newest first, grouped by day, with what started each and how it ended.

#### Scenario: A scraped update

- **WHEN** a source finds a new item
- **THEN** the Timeline shows an update entry for it under today

### Requirement: Memories can be searched, added and deleted

The Memories view SHALL list memories, search them by meaning, add one by hand and delete one.

#### Scenario: Add by hand

- **WHEN** a person adds "I prefer tea"
- **THEN** it appears in the list with the source `manual`

### Requirement: Sources can be added, paused and removed

The Sources view SHALL list sources with their schedule and last check, add one from a URL, pause or resume it, and remove it after a second confirming tap. It SHALL pick the kind from the URL: Atom for a path ending in `.atom`, Hacker News and Bushwick Daily by host, otherwise a page.

#### Scenario: A feed

- **WHEN** a person adds `https://github.com/whatever/dash/commits/main.atom`
- **THEN** the source is created with kind `atom`

#### Scenario: Remove

- **WHEN** a person taps Remove once
- **THEN** the button asks "Remove?" and nothing is deleted until a second tap

### Requirement: Approval rules can be seen and revoked

The Approval rules view SHALL list each tool a person chose to always allow, when it was allowed, and what it lets the tool do without asking, including the exact command of a rule that holds one. A person SHALL be able to revoke a rule.

#### Scenario: A broad rule

- **WHEN** `run_command` is always allowed
- **THEN** the view says it runs any shell command without asking, and Revoke removes the rule

### Requirement: Routines can be listed, created, changed and run

The Routines landing page SHALL list a person's and the agent's routines with a plain-English schedule and an enabled, paused or expired chip, and show each at `/routines/{id}` with its full prompt, raw schedule and zone, mode, message setting, next and last run, owner and expiry. A person SHALL be able to pause, resume, run now, edit and delete it after a second confirming tap, and renew an expiring one.

#### Scenario: Pause and run

- **WHEN** a person pauses a routine and then taps Run now
- **THEN** the chip reads Paused and the page says the run started, and the new thread shows in Threads on the next refresh

#### Scenario: Renew

- **WHEN** an agent-owned routine expires in 3 days
- **THEN** the detail shows its expiry with a Renew button

#### Scenario: A refused request

- **WHEN** the server answers 422 to a create or an edit
- **THEN** its message shows inline above the buttons and the form keeps what was typed

### Requirement: A routine form offers simple schedules

The form SHALL take a name, prompt, schedule, timezone, mode and an "also message me every reply" setting. The schedule SHALL be a choice of every day at a time, every N minutes or hours, weekly on chosen days, once at a date and time, or an advanced cron expression. The timezone SHALL default to the browser's. The mode SHALL offer manual, fast forward and auto only.

#### Scenario: Weekly

- **WHEN** a person picks Monday and Friday at 08:30
- **THEN** the routine is sent with cron `30 8 * * 1,5`

#### Scenario: Editing without retiming

- **WHEN** a person edits only the name
- **THEN** the schedule is not sent, so the next run does not move

### Requirement: Built-in routines are shown and explained, read-only

The Routines landing page and the sidebar SHALL list the built-in `scrape` and `dream` jobs, marked built in, each at `/routines/{id}`. Its detail SHALL carry a Built in badge, how it works, its schedule in plain English and raw cron, last and next run, a notice that the chart sets it, and a link to Sources or the Wiki. It SHALL have no edit, pause, run or delete control.

#### Scenario: Scrape

- **WHEN** a person opens `/routines/scrape`
- **THEN** the page explains the `dash scrape` CronJob, says last run is the last time a check found something new, and offers Open Sources

### Requirement: Routine runs are marked

A thread header SHALL show a small marker for a conversation whose origin is routine, dream or review, and none for a chat. The Threads index SHALL show the origin on each row.

#### Scenario: A run

- **WHEN** a routine run appears in Threads
- **THEN** its header says Routine, and a dream or review says Dream or Review

### Requirement: The sidebar lists only a person's own chats

The Threads group SHALL list the 8 most recent conversations whose origin is chat, or absent on an older server, then an All threads link to `/threads`. Conversations made by routines, dreams and reviews SHALL NOT appear in it.

#### Scenario: Machine-made threads

- **WHEN** the latest conversations are a dream, a routine run and 10 chats
- **THEN** the group shows 8 chats and All threads, and neither the dream nor the run

### Requirement: Threads has a searchable index

`/threads` SHALL list every loaded conversation newest first with its title, an origin marker, its age and Running or Waiting on you. Chips SHALL filter by All, Chats, Routine runs, Dreams and Reviews, and a box SHALL filter titles. Choosing a row SHALL open the thread in the Chat drawer. When the list is at the server cap, the page SHALL say how many are shown.

#### Scenario: Filter and search

- **WHEN** a person chooses Dreams, then types a word
- **THEN** only dream conversations whose title has the word show

#### Scenario: Capped list

- **WHEN** the server returns 50 conversations
- **THEN** the page says it shows the 50 most recent and older ones are not loaded

### Requirement: The sidebar lists each routine with its state

The Routines group SHALL show a row per routine, then the built-in Scrape and Dream marked built in. Each row SHALL carry a dot for its latest run (running, waiting on you when that thread has an open approval, else idle) and its next run when known. A plus in the group header SHALL open the new routine form, and a row SHALL open `/routines/{id}`. The Routines drawer SHALL list the same rows and open the same pages.

#### Scenario: Waiting

- **WHEN** a routine's latest run has an open approval in the inbox
- **THEN** its row shows the waiting dot

### Requirement: A routine shows its runs

A routine's detail SHALL have a Runs section listing the conversations whose `routine_id` is its id, newest first, each opening as a thread. Dream SHALL list conversations whose origin is dream. Scrape SHALL say it makes no conversations and link to the Timeline.

#### Scenario: No runs

- **WHEN** a routine has no conversations
- **THEN** Runs says "No runs yet"

### Requirement: The app works on a phone

Below 800px wide the sidebar SHALL be a slide-in drawer without resize or collapse. The strip SHALL become a bottom bar with the first 5 visible tools and a More button, which opens a sheet with the rest and the show or hide choices. An open drawer SHALL be a full-screen sheet above the bar with a close button.

#### Scenario: More

- **WHEN** a person with 9 visible tools taps More
- **THEN** a sheet lists the other 4 and the show or hide choices

#### Scenario: A drawer on a phone

- **WHEN** a person taps Inbox
- **THEN** Inbox fills the screen above the bar and its close button returns to the page

### Requirement: The app fits a phone screen and remembers its theme

The app SHALL fit the area above the keyboard, respect safe-area insets, and use 16px text in inputs. A person SHALL be able to choose a light, dark or automatic theme, and it SHALL be remembered.

#### Scenario: The keyboard opens

- **WHEN** a person taps the composer on a phone
- **THEN** the composer stays visible above the keyboard

