from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from weclapp_client._converters import (
    date_to_ms,
    datetime_to_ms,
    end_date_to_ms,
    is_end_of_day,
    is_start_of_day,
    ms_to_date,
    ms_to_datetime,
    ms_to_end_date,
)

ONE_DAY_MS = 86_400_000
ONE_HOUR_MS = 3_600_000
BIRTH_DATE_MS = 482_112_000_000  # 1985-04-12T00:00:00Z


def test_epoch() -> None:
    assert ms_to_datetime(0) == datetime(1970, 1, 1, tzinfo=UTC)
    assert datetime_to_ms(datetime(1970, 1, 1, tzinfo=UTC)) == 0


def test_datetime_round_trip_keeps_milliseconds() -> None:
    value = datetime(2026, 9, 30, 10, 15, 30, 123000, tzinfo=UTC)
    assert ms_to_datetime(datetime_to_ms(value)) == value


def test_datetime_in_other_timezone() -> None:
    berlin_summer = timezone(timedelta(hours=2))
    assert datetime_to_ms(datetime(1970, 1, 1, 2, tzinfo=berlin_summer)) == 0


def test_naive_datetimes_are_rejected() -> None:
    with pytest.raises(ValueError, match="naive"):
        datetime_to_ms(datetime(2026, 1, 1))


def test_date_is_written_as_midnight_german_time() -> None:
    assert date_to_ms(date(1970, 1, 2)) == ONE_DAY_MS - ONE_HOUR_MS  # standard time
    assert date_to_ms(date(1985, 4, 12)) == BIRTH_DATE_MS - 2 * ONE_HOUR_MS  # summer time


@pytest.mark.parametrize("value", [date(1950, 1, 1), date(2020, 4, 1), date(2026, 11, 1)])
def test_written_dates_are_the_start_of_the_day_for_weclapp(value: date) -> None:
    assert is_start_of_day(date_to_ms(value))


def test_midnight_utc_is_not_the_start_of_the_day_for_weclapp() -> None:
    assert not is_start_of_day(BIRTH_DATE_MS)
    assert not is_start_of_day(ONE_DAY_MS)


@pytest.mark.parametrize("value", [date(1969, 12, 31), date(1950, 1, 1), date(1900, 3, 1)])
def test_dates_before_1970_use_negative_timestamps(value: date) -> None:
    milliseconds = date_to_ms(value)
    assert milliseconds < 0
    assert ms_to_date(milliseconds) == value


def test_leap_day_round_trip() -> None:
    assert ms_to_date(date_to_ms(date(2024, 2, 29))) == date(2024, 2, 29)


@pytest.mark.parametrize(
    ("milliseconds", "description"),
    [
        (BIRTH_DATE_MS, "midnight UTC"),
        (BIRTH_DATE_MS - 2 * 3_600_000, "midnight Europe/Berlin, summer time"),
        (BIRTH_DATE_MS - 1 * 3_600_000, "midnight Europe/Berlin, standard time"),
        (BIRTH_DATE_MS + 5 * 3_600_000, "midnight America/New_York"),
        (BIRTH_DATE_MS + 11 * 3_600_000, "late in the day"),
    ],
)
def test_reading_a_date_rounds_to_the_nearest_midnight(milliseconds: int, description: str) -> None:
    assert ms_to_date(milliseconds) == date(1985, 4, 12), description


END_OF_JUNE_30_2020_MS = 1_593_554_399_999  # 2020-06-30T23:59:59.999 German summer time, i.e. 21:59:59.999 UTC


def test_end_date_is_written_as_the_end_of_the_day_german_time() -> None:
    assert end_date_to_ms(date(1970, 1, 1)) == ONE_DAY_MS - ONE_HOUR_MS - 1  # standard time
    assert end_date_to_ms(date(2020, 6, 30)) == END_OF_JUNE_30_2020_MS  # summer time


@pytest.mark.parametrize(
    "value",
    # around the switches to and from summer time, when a day has 23 or 25 hours
    [date(1950, 1, 1), date(2020, 6, 30), date(2026, 3, 28), date(2026, 3, 29), date(2026, 10, 24), date(2026, 10, 25)],
)
def test_written_end_dates_are_the_end_of_the_day_for_weclapp(value: date) -> None:
    assert is_end_of_day(end_date_to_ms(value))
    assert ms_to_end_date(end_date_to_ms(value)) == value


def test_midnight_is_not_the_end_of_the_day_for_weclapp() -> None:
    assert not is_end_of_day(date_to_ms(date(2020, 7, 1)))
    assert not is_end_of_day(END_OF_JUNE_30_2020_MS + 2 * ONE_HOUR_MS)  # end of the day UTC


@pytest.mark.parametrize(
    ("milliseconds", "description"),
    [
        (END_OF_JUNE_30_2020_MS, "end of the day Europe/Berlin, summer time"),
        (END_OF_JUNE_30_2020_MS + 2 * ONE_HOUR_MS, "end of the day UTC"),
    ],
)
def test_reading_an_end_date_keeps_its_day(milliseconds: int, description: str) -> None:
    # the nearest midnight is the next day, so an end date isn't read like other dates
    assert ms_to_end_date(milliseconds) == date(2020, 6, 30), description
