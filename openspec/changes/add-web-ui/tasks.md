## 1. Serving

- [x] 1.1 Build the app in the image and serve it at every client path with `no-cache`, and answer 503 with the build command when it is missing. Verify: tests for each path and for the missing bundle.
- [x] 1.2 Remove the classic page. Verify: nothing under `static/` is read by the server except the built `app`, `loopy` and `vendor` directories.

## 2. Conversations

- [x] 2.1 Stream a reply from job events, reset it on reconnect, and keep running jobs across a reload. Verify: unit tests for building a reply from events, including a replay.
- [x] 2.2 Show approvals on a card, answer them, and follow the continuing job. Verify: in a browser against a real stack, answer an approval and watch the turn resume.
- [x] 2.3 Add the thread pane and the workspace picker. Verify: in a browser, load a hub and see the mount on the conversation.

## 3. Views

- [x] 3.1 Add Timeline, Memories, Apps, Sources and Approval rules. Verify: in a browser, search and add a memory, add and pause a source, revoke a rule.
- [x] 3.2 Make Recalled memories expandable. Verify: a unit test that the recalled texts reach the reply, and in a browser that choosing one opens Memories searched for it.

## 4. Panels

- [x] 4.1 Add the panel registry and tool strip state with open, close, toggle, hide, reorder, move and restore. Verify: unit tests for each.
- [x] 4.2 Render a drawer with a resize grip, and the thread and Memories drawers. Verify: in a browser, open both, close, resize and reload.
- [ ] 4.3 Open the Memories panel from a recalled memory on wide screens. Verify: in a browser, choose a recalled memory and see the panel searched for it.

- [ ] 4.5 Add the Wiki panel through the registry. Verify: in a browser against sample pages, open the list, a page and a link between pages; against the real API once it serves `/api/wiki`.

- [ ] 4.6 Show and change a conversation's mode in the thread header, with the plan banner. Verify: in a browser against sample data (done), and against the real backend, that the next call asks as the mode says.

## 6. Navigation

- [x] 6.1 Group the sidebar into Knowledge and Settings from a list of groups. Verify: a unit test for the groups and their order, and in a browser the rail shows them.
- [x] 6.2 Add `/memories/{id}`, `/sources/{id}` and `/rules/{id}` to the client paths. Verify: tests that each serves the index.
- [x] 6.3 Open a memory, a source and a rule in the main column from their panels. Verify: in a browser against the live API read-only, choose one of each from its panel, reload on the deep link, and see the Remove confirm state without confirming.
- [ ] 6.4 Check the delete, revoke, pause and interval changes of the detail views against a real backend. Verify: change one of each and see the panel follow.
- [ ] 6.5 Check that a section panel closes after choosing an item below 1200px. Verify: in a browser at that width.

- [x] 6.6 Mark sources whose `origin` is `config` as built in, with no controls that change them. Verify: a unit test for the helpers, and in a browser with one stored and one configured source (done against a mock). Not yet checked against the real API serving `origin`.

## 7. Routines

- [x] 7.1 Add the Automation group, the Routines panel and landing page, and `/routines`, `/routines/{id}` client paths. Verify: unit and route tests, and in a browser against a mock of `/api/routines`, the group, panel and deep links on `/routines/2` and `/routines/scrape`.
- [x] 7.2 Show a routine's detail with pause, resume, run now, edit, renew and two-step delete. Verify: in a browser against the mock, each action and the delete confirm state.
- [x] 7.3 Add the create and edit form with simple schedules and inline server errors. Verify: unit tests for cron text and building, and in a browser a 422 shown inline and a routine created.
- [x] 7.4 Show the built-ins with how they work. Verify: in a browser, both details have no controls.
- [x] 7.5 Mark routine runs in Threads and the thread header. Verify: in a browser with a `routine_id` conversation.
- [ ] 7.6 Check all of the above against the real routines backend. Verify: create, run now and see the thread; renew an agent routine.
- [ ] 7.7 Check the Routines views on a phone width. Verify: in a browser below 800px.

## 8. Threads and routines in the sidebar

- [x] 8.1 Reorder the sidebar, keep 8 own chats with All threads, and remove the Routines panel. Verify: unit tests for origin, ordering and the cap, and in a browser against a mock with origins.
- [x] 8.2 Add `/threads` with chips, search and a cap note. Verify: route test, and in a browser each chip, a search and a reload on the deep link.
- [x] 8.3 Add the Routines group with dots, next run and the plus. Verify: unit tests for status and latest run, and in a browser the rows and `/routines/2` on reload.
- [x] 8.4 Add Runs to routine and built-in details and origin markers in the thread header. Verify: in a browser, a routine, Dream and Scrape.
- [ ] 8.5 Check the waiting and running dots, and the new group, against the real backend and on a phone width. Verify: an open approval on a routine run; the rail below 800px.

## 9. Tool strip and sidebar

- [x] 9.1 Replace the tabbed dock with a 48px tool strip and one drawer at a time, with the Chat, Inbox, Threads, Timeline, Routines, Memories, Wiki, Sources, Approval rules, Apps and Workspace drawers. Verify: unit tests for strip state, and in a browser each drawer opens and closes, Allow works in Inbox, a thread opens Chat, a routine opens `/routines/2`, and the strip is 48px with the drawer closed and open.
- [x] 9.2 Reorder icons by dragging, show or hide them from the plus menu, and persist order, hidden tools, active drawer and width. Verify: in a browser drag an icon, hide and show Timeline, reload, Alt+9 and Escape.
- [x] 9.3 Make the sidebar navigate only, add All routines, and make it resizable and collapsible. Verify: unit tests for the size helpers, and in a browser Sources opens no drawer, Ctrl+B collapses, dragging the edge expands.
- [x] 9.4 Show the strip as a bottom bar with More, and a drawer as a full-screen sheet, below 800px. Verify: in a 390px iframe of the app. Not yet checked on a real phone.
- [ ] 9.5 Check Alt+Left and Alt+Right reordering by keyboard, Memories searched from a recalled memory, and the drawer grip drag, in a browser.

## 5. Phone

- [ ] 5.1 Check the layout, the keyboard and the safe areas on a phone. Verify: use it on one.
