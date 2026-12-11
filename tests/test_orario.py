from datetime import UTC, datetime

import pytest

from etl.contracts import ExtractCommand
from etl.domain.simulation import collect
from etl.orario import ora_italiana
from etl.runs.service import make_run_key


@pytest.mark.parametrize(
    ("utc", "italia"),
    [
        (datetime(2026, 12, 11, 9, 30), "2026-12-11T10:30:00+01:00"),  # inverno
        (datetime(2026, 7, 11, 9, 30), "2026-07-11T11:30:00+02:00"),  # estate
        (datetime(2026, 12, 10, 23, 30), "2026-12-11T00:30:00+01:00"),  # dopo mezzanotte
        (datetime(2027, 3, 28, 0, 59), "2027-03-28T01:59:00+01:00"),  # le 2 di notte saltano
        (datetime(2027, 3, 28, 1, 0), "2027-03-28T03:00:00+02:00"),
    ],
)
def test_italian_time(utc, italia):
    assert ora_italiana(utc.replace(tzinfo=UTC)).isoformat() == italia


def test_the_hour_that_happens_twice_gives_two_different_runs():
    # 31 ottobre 2027: in Italia le 2:30 capitano due volte
    prima = datetime(2027, 10, 31, 0, 30, tzinfo=UTC)
    seconda = datetime(2027, 10, 31, 1, 30, tzinfo=UTC)
    assert f"{ora_italiana(prima):%d/%m %H:%M}" == f"{ora_italiana(seconda):%d/%m %H:%M}"
    assert make_run_key("main", prima) != make_run_key("main", seconda)


def test_an_instant_without_timezone_is_refused():
    with pytest.raises(ValueError):
        ora_italiana(datetime(2026, 12, 11, 9, 30))


def test_an_announcement_after_midnight_belongs_to_the_italian_day():
    key = "main@2026-12-10T23:00:00+00:00"  # in Italia è mezzanotte dell'11
    cmd = ExtractCommand(job_id=key, idempotency_key=key, perimeter="p", tickers=["EGM1"])
    new = [a for a in collect(key, cmd, ["comunicati"]).announcements if a.source == "prova"]
    assert [str(a.published_at) for a in new] == ["2026-12-11"]
    assert new[0].normalized_title == "comunicato delle 00:00"
