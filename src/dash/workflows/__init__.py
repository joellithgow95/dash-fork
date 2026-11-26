"""Workflows say what a run does, and triggers say what starts one.

`models` checks what clients send and shapes what they get back, `db` stores workflows and their
triggers, and `api` serves them. `run` turns a workflow into the first message and hints of a run.
A routine is a schedule trigger and its workflow: see `dash.routines`.
"""

from enum import StrEnum

MAX_DETAIL_CHARS = 4000
MAX_INSTRUCTION_CHARS = 8000
MAX_NAME_CHARS = 120
MAX_STEPS = 20
MAX_STEP_TITLE_CHARS = 200

# A script step's file: plain names that don't start with a dot, ending in a runnable suffix.
SCRIPT_PATH = r"^[A-Za-z0-9_][A-Za-z0-9._-]*(/[A-Za-z0-9_][A-Za-z0-9._-]*)*\.(py|sh)$"
COMMIT = r"^[0-9a-f]{7,40}$"
# How a script step's file is run, by its suffix.
SCRIPT_RUNNERS = {".py": "python3", ".sh": "sh"}
# How much of a script's output a thread keeps.
SCRIPT_OUTPUT_CHARS = 4000

PR_REVIEW = "pr-review"
REVIEW_NAME = "Review pull requests"
REVIEW_INSTRUCTIONS = (
    "A GitHub webhook event arrived. Review the pull request it describes.\n\n"
    "Fetch the diff with `gh pr diff <number> --repo <repo>` and read any files you need.\n"
    "Reply with the review itself, in markdown. dash posts your reply to the PR as a comment.\n"
    "Report bugs, not style. For each finding, name the class of bug so the author fixes every "
    "instance."
)

RUN_HINT = (
    "This is an unattended run of a workflow, and nobody is watching it. If something is worth the "
    "person's attention, call leave_message with a short title and the details. Otherwise finish "
    "quietly: your reply is saved with the conversation but is not sent to the person. You "
    "cannot create routines or workflows from here."
)
STEPS_HINT = (
    "This run has fixed steps, listed as the fixed tasks of the thread. dash gives you one step "
    "per turn and marks it done when the turn ends, so work only on the step you are given. You "
    "may add tasks of your own inside a step."
)


class Owner(StrEnum):
    """Who made a workflow or a trigger."""

    AGENT = "agent"
    USER = "user"


class StepKind(StrEnum):
    """What a workflow step is: a model turn, or a script from a hub."""

    AGENT = "agent"
    SCRIPT = "script"


class TriggerKind(StrEnum):
    """What starts a workflow."""

    GITHUB = "github"
    SCHEDULE = "schedule"
