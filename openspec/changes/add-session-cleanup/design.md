## Context

[#61](https://github.com/whatever/dash/pull/61) gives each conversation `/config/workspace/sessions/<conversation id>` in the sandbox, and the hubs change adds clones of hubs and mirrors. Deleting a conversation never touches them. Only the worker holds the ssh key, so the worker does the cleanup, from the sweep it already runs every minute.

## Decisions

### The database is the source of truth

The worker lists directories, asks the store which ids are conversations (one `id IN (...)` query), and deletes the rest. There is no tombstone table and no hook in `delete_conversation`, so a deletion made by any path, or while the worker was down, is caught the next hour.

### What lives where

`_place` builds each mount in a hidden sibling of its target, `<session>/<parent>/.<name>.$$`, and then makes `<name>` a relative link to it. So for git, hub and read-only shared mounts, the link and the real directory are both inside the session directory. Only two things point out of it:

- A read-write `shared` mount is a link to `/config/shared/<source>`.
- Objects: `git clone --local` hard-links object files from the mirror or hub (`/config/mirrors`, `/config/hubs`) into the clone. The clone's files and the hub's are the same inodes.

Everything else outside the session directory (the hubs, mirrors and shared directories themselves, and `.<name>.$$` builds that belong to another session) is never named by the script.

### How deletion stays inside

1. Only directories are made writable, with `find <dir> -type d -exec chmod u+w {} +`. Removing a file needs write on its parent, not on itself, so files stay as they are. This matters because `chmod -R` on a hard-linked object would change the hub's copy too.
2. `find` does not follow links, so a link to `/config/shared/...` is neither entered nor changed.
3. `rm -rf` removes a link and not its target.
4. The session path is built from a `uuid.UUID`, quoted, and skipped if it is itself a link.

Hidden `.name.$$` builds inside the session directory are removed with it, including ones a killed command left half-built.

### Not deleting too soon

A directory is only listed and only deleted if `find -maxdepth 0 -mmin +1440` matches it, checked again at deletion. A conversation deleted a moment ago, or a directory made for a conversation that is not yet committed, is therefore kept. The directory's own modification time is used: it moves when entries are added to the top level (mounts, `mkdir`), not when files deeper in it change, which is fine because a live conversation is kept by the database check and not by age.

Names that are not a canonical lowercase UUID (`wiki`, `cleanup`) and names starting with `.` are never listed. The listing shell uses a `*` glob, which does not match hidden names.

### Bounds

Each run deletes at most 20 directories, after the database check, so a backlog of young or live directories does not starve the old ones. A run is at most once an hour, tracked on the worker with the time the sweep was given; the time is set before the work, so a failing sandbox is retried the next hour and not every minute. The step runs only on a worker that has a sandbox. If the store wrongly reported no conversations, the cap and the 24-hour rule limit the damage to 20 old directories an hour.

### The command runs in a throwaway session

The sandbox runner always sets up a session before a command, as the wiki does with its `wiki` session. The cleanup uses the session name `cleanup`, which is not a UUID and so is never a candidate itself.
