from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from coach.mastery import Check, ReviewPolicy, calculate

START = datetime(2026, 1, 5, 9, tzinfo=UTC)
POLICY = ReviewPolicy()


def check(identifier, days=0, *, level=3, **fields):
    at = START + timedelta(days=days)
    defaults = dict(
        id=identifier, session=identifier, scenario=identifier, submitted=at, issued=at,
        session_started=at, exposed=None, mode="learning", review_kind=None, review_source=None,
        target=5, level=level, outcome="demonstrated", independent=True, fresh=True,
        quoted=True, transfer=level >= 4, edge_case=level == 5, teach_back=level == 5,
    )
    return Check(**(defaults | fields))


def recall(identifier, days, source, **fields):
    return check(identifier, days, review_kind="spaced", review_source=source, **fields)


def test_diagnostic_and_assisted_work_only_set_provisional():
    diagnostic = check("diagnostic", mode="diagnostic")
    assisted = check("hinted", level=5, independent=False)
    progress = calculate([diagnostic, assisted], POLICY)
    assert progress.level is None
    assert progress.provisional == 3
    assert progress.due == START + timedelta(days=1)


@pytest.mark.parametrize("change", [
    {"session": "first"},
    {"scenario": "first"},
    {"fresh": False},
    {"independent": False},
    {"exposed": START + timedelta(days=1, seconds=1)},
    {"issued": START + timedelta(days=2, seconds=-1)},
    {"review_source": "stale"},
    {"quoted": False},
])
def test_two_checks_must_include_a_distinct_eligible_recall(change):
    first = check("first")
    delayed = recall("delayed", 2, "first")
    assert calculate([first], POLICY).level is None
    assert calculate([first, delayed], POLICY).level == 3
    invalid = calculate([first, replace(delayed, **change)], POLICY)
    assert invalid.level is None
    assert not invalid.decisions["delayed"]["delayed"]


def test_recall_hour_boundary_is_inclusive_at_question_issue():
    first = check("first")
    delayed = recall("delayed", 1, "first")
    policy = replace(POLICY, independent_days=1)
    assert calculate([first, delayed], policy).level == 3
    one_second_early = replace(delayed, issued=delayed.issued - timedelta(seconds=1))
    assert calculate([first, one_second_early], policy).level is None


def test_transfer_and_level_five_observations_are_required():
    first = check("first", level=5)
    delayed = recall("delayed", 3, "first", level=5)
    assert calculate([first, delayed], POLICY).level == 5
    missing_teach_back = [replace(first, teach_back=False), replace(delayed, teach_back=False)]
    assert calculate(missing_teach_back, POLICY).level == 4
    missing_edge = [replace(first, edge_case=False), replace(delayed, edge_case=False)]
    assert calculate(missing_edge, POLICY).level == 4
    assert calculate([first, replace(delayed, transfer=False)], POLICY).level == 3


def test_ambiguous_review_preserves_state_and_confirmed_failure_demotes():
    first = check("first")
    delayed = recall("delayed", 2, "first")
    ambiguous = recall("ambiguous", 4, "delayed", outcome="clarify", level=0)
    before = calculate([first, delayed, ambiguous], POLICY)
    assert (before.level, before.review_source) == (3, "delayed")
    failed = recall("failed", 4, "delayed", outcome="practice", level=0, misconception="Constraint overlooked")
    after = calculate([first, delayed, ambiguous, failed], POLICY)
    assert (after.level, after.review_kind, after.due) == (2, "practice", failed.submitted)
    assert after.misconception == "Constraint overlooked"
    new_first = check("practice", 5)
    new_recall = recall("new-recall", 7, "practice")
    assert calculate([first, delayed, failed, new_first], POLICY).level == 2
    assert calculate([first, delayed, failed, new_first, new_recall], POLICY).level == 3


def test_repeated_success_extends_review_intervals():
    first = check("first")
    delayed = recall("delayed", 2, "first")
    repeat = recall("repeat", 4, "delayed")
    assert calculate([first, delayed, repeat], POLICY).due == START + timedelta(days=11)
    second = recall("second", 11, "repeat")
    assert calculate([first, delayed, repeat, second], POLICY).due == START + timedelta(days=25)


def test_demotion_floors_at_zero():
    first = check("first", level=1)
    delayed = recall("delayed", 2, "first", level=1)
    failed = recall("failed", 4, "delayed", level=0, outcome="practice")
    practice = check("practice", 5, level=1)
    failed_again = recall("again", 7, "practice", level=0, outcome="practice")
    progress = calculate([first, delayed, failed, practice, failed_again], POLICY)
    assert progress.decisions["failed"]["before"] == 1
    assert progress.decisions["failed"]["after"] == 0
    assert progress.decisions["again"]["spaced"]
    assert progress.level == 0
