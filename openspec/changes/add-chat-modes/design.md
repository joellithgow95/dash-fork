## Context

Approvals today are decided per tool, globally: a policy marks a tool `never`, `ask` or `auto`, and a saved rule lets an `ask` tool run unasked. That suits one person running one kind of chat. It does not let two chats differ, and it has no middle ground between asking about everything and about nothing.

## Goals / Non-Goals

**Goals**
- Let one conversation ask more or less than another.
- Keep today's behaviour as the default.
- Keep `never` meaning never.

**Non-Goals**
- Per-user or per-organisation modes. A conversation is the unit here.
- Choosing the classifier model or its prompt. `auto` states the contract, not the implementation.
- Replacing the deployment policy. It stays the base that modes adjust.

## Decisions

**A mode adjusts the base policy; it does not replace it.** `never` tools are hidden in every mode, so an operator can still remove a tool for good. A mode only changes whether an `ask` or `auto` tool asks.
- Alternative: modes replace the policy entirely. That makes `dangerously_skip` able to expose tools an operator hid.

**The default is `fast_forward`.** It matches how chat works now, so existing conversations do not change behaviour.

**`auto` fails closed.** If the classifier errors, times out or is unsure, the call asks. A deterministic list of calls that always ask runs before the classifier and cannot be overridden by it.

**`plan` is a state, not a tool.** Until a plan is approved, tools with side effects are withheld from the model. Read-only tools stay available so it can investigate.
- Alternative: expose a `plan` tool the model calls. Products differ here, some appending plan instructions to the prompt and some using a tool, and the choice should follow research.

**A mode change applies from the next turn.** A turn already running, and approvals already open, are not changed. This avoids a turn that started under one mode finishing under another.

## Risks / Trade-offs

- **`dangerously_skip` is a footgun.** It needs to be explicit per conversation and visibly marked in the UI. An operator setting to disable it is worth considering.
- **`auto` is only as good as its classifier.** A wrong "safe" verdict runs a call nobody saw. Recording the verdict on the approval item lets a person audit it.
- **A broad allow rule turns `fast_forward` into `dangerously_skip` for that tool.** A rule on `run_command` approves every shell command. Conditions on rules may be needed.

## More Decisions

**The mode is a property of the conversation.** It is a `mode` column on `conversations`, defaulting to `fast_forward`, and the five values are one `Mode` enum.
- Alternative: a user default with a per-conversation override. There is one user today, and an override can be added later without changing the column.

**An open approval stays open when the mode changes.** The worker reads the mode once when a turn starts. A turn that resumes after an answer is a new turn, and the call a person approved runs without asking again.

**`manual` asks for every call, with no exceptions.** It covers tools the policy marks `auto` and tools with a saved rule. Simple and strict beats a list of calls assumed harmless.

**`dangerously_skip` can be disabled by an operator.** `AGENT_ALLOW_SKIP` defaults to `on`. When it is `off` the API refuses to set the mode with a 422, and a conversation already in the mode runs as `fast_forward`.

**Read-only is a tool-author flag.** A tool marked with the `read_only` metadata has no side effects. A tool without the flag, including every MCP tool, counts as having side effects, so a missing flag withholds a tool in `plan` and never exposes one.
- Alternative: the policy lists read-only tools. It would drift from the tools it describes.

**`auto` runs in this order.** A call on the always-ask list asks and nothing overrides it. A read-only tool, or a call a saved rule covers, runs. Any other call goes to the classifier, and the call asks unless the verdict is `safe`. With no classifier configured, the call asks.
- The always-ask list is a module constant: `add_source`, `change_source`, `publish_hub`, and a `run_command` that matches a destructive pattern such as `rm -rf`, `git push`, `sudo` or `curl ... | sh`. It is not configurable.
- The classifier is a `ToolClassifier` protocol. The shipped one asks the extraction model (`EXTRACT_MODEL`) at temperature 0 for a structured verdict, and gives up after `AGENT_AUTO_TIMEOUT_SECONDS`.
- When `auto` asks, the approval item's `data.audit` holds the reason, the verdict if there was one, and what decided: `always_ask`, `classifier` or `fail_closed`. A call the classifier let run leaves no item, so its verdict is only logged.

**Approving a plan switches the conversation to `fast_forward`.** `POST /api/conversations/{id}/plan/approve` does it, and answers 409 when the conversation is not in `plan`. In `plan` the model is told to propose a plan and ask for approval, and the person approves from the client.
- Alternative: a `plan` tool the model calls. A person's approval does not need the model to cooperate.

**A dream is not subject to a conversation mode.** It runs as `fast_forward` whatever its conversation says, so its fixed allow rules keep working.
