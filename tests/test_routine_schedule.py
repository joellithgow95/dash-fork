from datetime import UTC, datetime, timedelta

import pytest

from dash.routines.schedule import (
    ScheduleError,
    as_utc,
    first_run,
    following_run,
    next_cron_run,
    parse_zone,
    shortest_gap,
)

NEW_YORK = parse_zone("America/New_York")


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def test_a_weekday_morning_is_read_in_the_zone() -> None:
    friday_9am = utc(2026, 11, 6, 14)

    assert next_cron_run("0 8 * * 1-5", NEW_YORK, friday_9am) == utc(2026, 11, 9, 13)


def test_a_daily_time_keeps_its_local_hour_across_the_spring_change() -> None:
    before = next_cron_run("0 8 * * *", NEW_YORK, utc(2026, 3, 7, 14))
    after = next_cron_run("0 8 * * *", NEW_YORK, utc(2026, 3, 8, 14))

    assert (before, after) == (utc(2026, 3, 8, 12), utc(2026, 3, 9, 12))


def test_a_time_that_does_not_exist_fires_once_at_the_shifted_time() -> None:
    skipped = next_cron_run("30 2 * * *", NEW_YORK, utc(2026, 3, 7, 12))
    next_day = next_cron_run("30 2 * * *", NEW_YORK, skipped)

    assert (skipped, next_day) == (utc(2026, 3, 8, 7, 30), utc(2026, 3, 9, 6, 30))


def test_a_daily_time_in_the_hour_that_repeats_fires_once() -> None:
    first = next_cron_run("30 1 * * *", NEW_YORK, utc(2026, 11, 1, 4))
    next_day = next_cron_run("30 1 * * *", NEW_YORK, first)

    assert first == utc(2026, 11, 1, 5, 30)
    assert next_day == utc(2026, 11, 2, 6, 30)


def test_the_gap_between_hourly_runs_is_an_hour_of_real_time_across_the_change() -> None:
    assert shortest_gap("0 * * * *", NEW_YORK, utc(2026, 10, 31)) == timedelta(hours=1)


@pytest.mark.parametrize(
    ("expression", "minutes"),
    [("*/5 * * * *", 5), ("0,5 9 * * *", 5), ("*/15 * * * *", 15), ("0 9 * * *", 24 * 60)],
)
def test_the_floor_looks_at_the_closest_pair_of_runs(expression: str, minutes: int) -> None:
    assert shortest_gap(expression, parse_zone("UTC"), utc(2026, 1, 1)) == timedelta(
        minutes=minutes
    )


@pytest.mark.parametrize(
    "expression", ["* * * * * *", "@daily", "0 8 * *", "61 * * * *", "0 0 31 2 *", ""]
)
def test_a_cron_expression_must_have_five_fields_and_match_a_date(expression: str) -> None:
    with pytest.raises(ScheduleError):
        next_cron_run(expression, parse_zone("UTC"), utc(2026, 1, 1))


@pytest.mark.parametrize("name", ["Mars/Base", "", "../etc/passwd", "America"])
def test_a_zone_must_be_an_iana_name(name: str) -> None:
    with pytest.raises(ScheduleError):
        parse_zone(name)


def test_a_time_with_no_zone_is_read_in_the_routines_zone() -> None:
    naive = datetime(2026, 7, 1, 9)  # noqa: DTZ001 - the point is a time with no zone

    assert as_utc(naive, NEW_YORK) == utc(2026, 7, 1, 13)
    assert as_utc(utc(2026, 7, 1, 9), NEW_YORK) == utc(2026, 7, 1, 9)


def test_a_new_one_time_schedule_first_fires_at_its_time_and_a_cron_at_its_next_match() -> None:
    now = utc(2026, 1, 1)

    assert first_run(None, utc(2026, 2, 1), NEW_YORK, now) == utc(2026, 2, 1)
    assert first_run("0 12 * * *", None, parse_zone("UTC"), now) == utc(2026, 1, 1, 12)


def test_after_a_fire_a_cron_goes_on_and_a_one_time_schedule_ends() -> None:
    now = utc(2026, 1, 1, 12, 5)

    assert following_run("0 * * * *", parse_zone("UTC"), now) == utc(2026, 1, 1, 13)
    assert following_run(None, parse_zone("UTC"), now) is None
