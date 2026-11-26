import pytest

from dash.queue import (
    ARTIFACT_WRITE,
    CHAT,
    DREAM,
    RESUME,
    REVIEW,
    ROUTINE,
    UPDATE,
    WORKFLOW,
    Job,
)
from dash.router import Action, RoutedBy, route


@pytest.mark.parametrize(
    ("kind", "action"),
    [
        (ARTIFACT_WRITE, Action.ARTIFACT_WRITE),
        (CHAT, Action.CHAT),
        (DREAM, Action.DREAM),
        (RESUME, Action.RESUME),
        (REVIEW, Action.REVIEW),
        (ROUTINE, Action.ROUTINE),
        (WORKFLOW, Action.WORKFLOW),
    ],
)
def test_a_job_kind_with_one_action_is_routed_by_rule(kind: str, action: Action) -> None:
    decision = route(Job("1-0", "j1", "c1", kind=kind), None)

    assert (decision.action, decision.routed_by, decision.confidence) == (
        action,
        RoutedBy.RULES,
        None,
    )


def test_a_source_route_does_not_change_other_kinds() -> None:
    decision = route(Job("1-0", "j1", "c1", kind=REVIEW), Action.IGNORE)

    assert decision.action == Action.REVIEW


def test_source_route_decides_an_update() -> None:
    decision = route(Job("1-0", "j1", kind=UPDATE, data={"source": "web:x"}), Action.FLAG)

    assert (decision.action, decision.routed_by) == (Action.FLAG, RoutedBy.RULES)


def test_update_without_a_rule_falls_back_to_remember() -> None:
    decision = route(Job("1-0", "j1", kind=UPDATE, data={"source": "web:x"}), None)

    assert (decision.action, decision.routed_by) == (Action.REMEMBER, RoutedBy.FALLBACK)


def test_an_unknown_kind_falls_back_to_chat() -> None:
    decision = route(Job("1-0", "j1", kind="mystery"), None)

    assert (decision.action, decision.routed_by) == (Action.CHAT, RoutedBy.FALLBACK)
