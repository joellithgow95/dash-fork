"""Which tools the agent is offered and which need a person's approval.

`AGENT_TOOL_POLICY` is the base policy. A conversation's mode adjusts whether a call asks.
"""

import logging
import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, TypeAdapter
from pydantic_ai import RunContext, ToolDefinition
from pydantic_ai.exceptions import ApprovalRequired
from pydantic_ai.toolsets import AbstractToolset
from pydantic_ai.toolsets.abstract import ToolsetTool
from pydantic_ai.toolsets.wrapper import WrapperToolset

from dash.agent.classifier import Audit, AuditSource, Safety, ToolClassifier
from dash.agent.deps import TurnDeps
from dash.modes import Mode

log = logging.getLogger(__name__)

Verdict = Literal["never", "ask", "auto"]
NEVER: Verdict = "never"
ASK: Verdict = "ask"
AUTO: Verdict = "auto"

_RULES = TypeAdapter(dict[str, Verdict])

ADD_SOURCE = "add_source"
CHANGE_SOURCE = "change_source"
PUBLISH_HUB = "publish_hub"
RUN_COMMAND = "run_command"
SAVE_WORKFLOW = "save_workflow"
SCHEDULE_ROUTINE = "schedule_routine"
DEFAULT_RULES: dict[str, Verdict] = {
    ADD_SOURCE: ASK,
    CHANGE_SOURCE: ASK,
    PUBLISH_HUB: ASK,
    SAVE_WORKFLOW: ASK,
    SCHEDULE_ROUTINE: ASK,
}

READ_ONLY_KEY = "read_only"
READ_ONLY: dict[str, Any] = {READ_ONLY_KEY: True}
INTERNAL_KEY = "internal"
INTERNAL: dict[str, Any] = {INTERNAL_KEY: True, READ_ONLY_KEY: True}

ALWAYS_ASK_TOOLS = frozenset(
    {ADD_SOURCE, CHANGE_SOURCE, PUBLISH_HUB, SAVE_WORKFLOW, SCHEDULE_ROUTINE}
)
UNSAVEABLE_TOOLS = frozenset({SAVE_WORKFLOW, SCHEDULE_ROUTINE})
# Tools a run started by a workflow or an event is not offered: it can't write its own future work.
RUN_WITHHELD = frozenset({SAVE_WORKFLOW, SCHEDULE_ROUTINE})
DESTRUCTIVE_COMMANDS = tuple(
    re.compile(pattern)
    for pattern in (
        r"\brm\s+(-\S*\s+)*-\S*[rf]",
        r"\bgit\s+push\b",
        r"\bgit\s+reset\s+--hard\b",
        r"\bgit\s+clean\b",
        r"\bsudo\b",
        r"\b(curl|wget)\b[^|;&]*\|\s*(sudo\s+)?(ba|z)?sh\b",
        r"\bgh\s+(pr\s+merge|repo\s+delete|release\s+delete)\b",
        r"\bchmod\s+-\S*R",
        r"\bmkfs\b",
        r"\bdd\s+if=",
    )
)

ALWAYS_ASK_REASON = "A call that always needs a person in auto mode."
NO_CLASSIFIER_REASON = "No classifier is configured."


class Review(BaseModel):
    """Whether a call asks, and in auto mode why."""

    asks: bool
    audit: Audit | None = None


def always_asks(tool: str, args: dict[str, Any]) -> bool:
    """Return True if a call to the given tool with the given arguments always needs a person."""
    if tool in ALWAYS_ASK_TOOLS:
        return True
    command = str(args.get("command", ""))
    return tool == RUN_COMMAND and any(p.search(command) for p in DESTRUCTIVE_COMMANDS)


def read_only(tool: ToolDefinition) -> bool:
    """Return True if the tool's author marked it as having no side effects."""
    return bool((tool.metadata or {}).get(READ_ONLY_KEY))


def internal(tool: ToolDefinition) -> bool:
    """Return True if the tool only changes the thread's own bookkeeping and so never asks."""
    return bool((tool.metadata or {}).get(INTERNAL_KEY))


def covered(deps: TurnDeps, tool: str, args: dict[str, Any]) -> bool:
    """Return True if a saved rule lets the call run without asking."""
    return tool not in UNSAVEABLE_TOOLS and any(rule.covers(tool, args) for rule in deps.approved)


@dataclass
class Gate(WrapperToolset[TurnDeps]):
    """A toolset whose calls wait for approval when the policy and the turn's mode say so."""

    policy: "ToolPolicy"
    classifier: ToolClassifier | None = None

    async def call_tool(
        self,
        name: str,
        tool_args: dict[str, Any],
        ctx: RunContext[TurnDeps],
        tool: ToolsetTool[TurnDeps],
    ) -> Any:
        """Raise ApprovalRequired for a call that needs a person, and otherwise run it."""
        if not ctx.tool_call_approved:
            review = await self.policy.review(ctx.deps, tool.tool_def, tool_args, self.classifier)
            if review.asks:
                raise ApprovalRequired(
                    metadata=review.audit.model_dump(mode="json") if review.audit else None
                )
        return await super().call_tool(name, tool_args, ctx, tool)


class ToolPolicy(BaseModel):
    """A verdict per tool name. `<server>_*` covers every tool of that MCP server."""

    rules: dict[str, Verdict] = {}

    @classmethod
    def parse(cls, text: str) -> "ToolPolicy":
        """Return the policy written as the given JSON object over the default rules."""
        written = _RULES.validate_json(text) if text.strip() else {}
        return cls(rules={**DEFAULT_RULES, **written})

    def verdict(self, tool: str) -> Verdict:
        """Return the verdict for the given tool name."""
        if tool in self.rules:
            return self.rules[tool]
        servers = [key for key in self.rules if key.endswith("_*") and tool.startswith(key[:-1])]
        return self.rules[max(servers, key=len)] if servers else AUTO

    def offered(
        self, toolset: AbstractToolset[TurnDeps], classifier: ToolClassifier | None = None
    ) -> AbstractToolset[TurnDeps]:
        """Return the given toolset without `never` tools, and with calls waiting for approval.

        A `never` tool is hidden in every mode, and in plan mode so is any tool not marked
        read-only. Which calls wait depends on the mode of the turn.
        """

        def shown(ctx: RunContext[TurnDeps], tool: ToolDefinition) -> bool:
            if ctx.deps.tools is not None and tool.name not in ctx.deps.tools:
                return False
            if tool.name in ctx.deps.withheld:
                return False
            if ctx.deps.mode == Mode.PLAN and not read_only(tool):
                return False
            return self.verdict(tool.name) != NEVER

        return Gate(toolset.filtered(shown), policy=self, classifier=classifier)

    async def review(
        self,
        deps: TurnDeps,
        tool: ToolDefinition,
        args: dict[str, Any],
        classifier: ToolClassifier | None,
    ) -> Review:
        """Return whether a call to the given tool waits for a person under the turn's mode."""
        if internal(tool):
            return Review(asks=False)
        if deps.mode == Mode.MANUAL:
            return Review(asks=True)
        if deps.mode == Mode.DANGEROUSLY_SKIP:
            return Review(asks=False)
        if deps.mode == Mode.AUTO:
            return await self.review_auto(deps, tool, args, classifier)
        return Review(asks=self.verdict(tool.name) == ASK and not covered(deps, tool.name, args))

    async def review_auto(
        self,
        deps: TurnDeps,
        tool: ToolDefinition,
        args: dict[str, Any],
        classifier: ToolClassifier | None,
    ) -> Review:
        """Return the review of a call in auto mode: the fixed list, then rules, then a classifier.

        The classifier failing, timing out or being absent makes the call ask.
        """
        if always_asks(tool.name, args):
            return Review(
                asks=True, audit=Audit(reason=ALWAYS_ASK_REASON, source=AuditSource.ALWAYS_ASK)
            )
        if read_only(tool) or covered(deps, tool.name, args):
            return Review(asks=False)
        if classifier is None:
            return Review(
                asks=True,
                audit=Audit(reason=NO_CLASSIFIER_REASON, source=AuditSource.FAIL_CLOSED),
            )
        try:
            verdict = await classifier.classify(tool.name, args)
        except Exception as ex:
            log.warning("classifier failed on %s, asking", tool.name, exc_info=True)
            reason = f"The classifier failed: {type(ex).__name__}."
            return Review(asks=True, audit=Audit(reason=reason, source=AuditSource.FAIL_CLOSED))
        log.info("classifier on %s: %s (%s)", tool.name, verdict.safety, verdict.reason)
        return Review(
            asks=verdict.safety != Safety.SAFE,
            audit=Audit(
                reason=verdict.reason, safety=verdict.safety, source=AuditSource.CLASSIFIER
            ),
        )
