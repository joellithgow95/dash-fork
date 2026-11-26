"""Where a conversation came from."""

from enum import StrEnum


class Origin(StrEnum):
    """What started a conversation."""

    CHAT = "chat"
    DREAM = "dream"
    REVIEW = "review"
    ROUTINE = "routine"
    WORKFLOW = "workflow"
