import datetime
import uuid
from ipaddress import IPv4Address

import pytest
from faker import Faker
from sqlalchemy.orm import Session as OrmSession

from mirrors_qa_backend.db import models
from mirrors_qa_backend.db.exceptions import RecordDoesNotExistError
from mirrors_qa_backend.db.tests import (
    create_test,
    expire_tests,
    filter_test,
    get_mirrors_median_speed,
    get_test,
    list_tests,
    update_test,
)
from mirrors_qa_backend.enums import StatusEnum


def test_test_does_not_exist(dbsession: OrmSession):
    test_id = uuid.uuid4()
    with pytest.raises(RecordDoesNotExistError):
        get_test(dbsession, test_id)


def test_create_test(
    dbsession: OrmSession, db_mirror: models.Mirror, worker: models.Worker
):
    test_location = "ng"
    test = create_test(
        dbsession,
        worker=worker,
        country_code=test_location,
        mirror=db_mirror,
    )
    assert test.worker_id == worker.id
    assert test.status == StatusEnum.PENDING
    assert test.mirror_url == db_mirror.base_url
    assert test.country_code == test_location


@pytest.mark.num_tests(1)
def test_get_test(dbsession: OrmSession, tests: list[models.Test]):
    test = tests[0]
    result = get_test(dbsession, test.id)
    assert result.id == test.id


@pytest.mark.num_tests(1, status=StatusEnum.PENDING, country_code="us")
@pytest.mark.parametrize(
    ["worker_id", "country_code", "statuses", "expected"],
    [
        (None, None, None, True),
        ("worker_id", None, None, False),
        (None, "country", [StatusEnum.PENDING], False),
        (None, None, list(StatusEnum), True),
        ("worker_id", "country", [StatusEnum.PENDING], False),
    ],
)
def test_basic_filter(
    *,
    tests: list[models.Test],
    worker_id: str | None,
    country_code: str | None,
    statuses: list[StatusEnum] | None,
    expected: bool,
):
    test = tests[0]
    assert (
        filter_test(
            test, worker_id=worker_id, country_code=country_code, statuses=statuses
        )
        == expected
    )


@pytest.mark.num_tests
@pytest.mark.parametrize(
    ["worker_id", "country_code", "statuses"],
    [
        (None, None, None),
        (None, "ng", None),
        (None, "ng", [StatusEnum.PENDING]),
        (None, None, [StatusEnum.PENDING, StatusEnum.MISSED]),
    ],
)
def test_list_tests(
    dbsession: OrmSession,
    tests: list[models.Test],
    worker_id: str | None,
    country_code: str | None,
    statuses: list[StatusEnum] | None,
):
    filtered_tests = [
        test
        for test in tests
        if filter_test(
            test, worker_id=worker_id, country_code=country_code, statuses=statuses
        )
    ]
    result = list_tests(
        dbsession, worker_id=worker_id, country_code=country_code, statuses=statuses
    )
    assert len(filtered_tests) == result.nb_tests


@pytest.mark.num_tests(1)
def test_update_test(dbsession: OrmSession, tests: list[models.Test], data_gen: Faker):
    test_id = tests[0].id
    download_size = 1_000_000
    duration = 1_000
    latency = 100
    speed = download_size / duration
    update_values = {
        "status": data_gen.test_status(),
        "download_size": download_size,
        "duration": duration,
        "speed": speed,
        "ip_address": IPv4Address(data_gen.ipv4()),
        "started_on": data_gen.date_time(datetime.UTC),
        "latency": latency,
    }
    updated_test = update_test(dbsession, test_id, **update_values)  # type: ignore
    for key, value in update_values.items():
        if hasattr(updated_test, key):
            assert getattr(updated_test, key) == value


@pytest.mark.num_tests(10, status=StatusEnum.PENDING)
@pytest.mark.parametrize(
    ["interval", "expected_status"],
    [
        (datetime.timedelta(seconds=0), StatusEnum.MISSED),
        (datetime.timedelta(days=7), StatusEnum.PENDING),
    ],
)
def test_expire_tests(
    dbsession: OrmSession,
    tests: list[models.Test],
    interval: datetime.timedelta,
    expected_status: StatusEnum,
):
    for test in tests:
        assert test.status == StatusEnum.PENDING

    expire_tests(dbsession, interval)
    for test in tests:
        assert test.status == expected_status


def _add_completed_test(
    dbsession: OrmSession,
    *,
    worker: models.Worker,
    mirror: models.Mirror,
    country_code: str,
    speed: float | None,
    started_on: datetime.datetime | None,
    status: StatusEnum = StatusEnum.SUCCEEDED,
) -> models.Test:
    test = models.Test(
        status=status,
        country_code=country_code,
        speed=speed,
        started_on=started_on,
    )
    test.worker = worker
    test.mirror = mirror
    dbsession.add(test)
    dbsession.flush()
    return test


def test_get_mirrors_median_speed_basic(
    dbsession: OrmSession,
    worker: models.Worker,
    db_mirror: models.Mirror,
):
    now = datetime.datetime.now()
    disabled_mirror = models.Mirror(
        id="disabled.example.org",
        base_url="https://disabled.example.org/kiwix/",
        enabled=False,
    )
    dbsession.add(disabled_mirror)
    dbsession.flush()

    # Qualifying tests for db_mirror -> median of [1000, 3000, 10000] = 3000
    for speed in (1_000_000.0, 3_000_000.0, 10_000_000.0):
        _add_completed_test(
            dbsession,
            worker=worker,
            mirror=db_mirror,
            country_code="fr",
            speed=speed,
            started_on=now - datetime.timedelta(hours=1),
        )

    # Non-qualifying tests: old, failed, missing speed, disabled mirror
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=db_mirror,
        country_code="fr",
        speed=99_000_000.0,
        started_on=now - datetime.timedelta(days=10),
    )
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=db_mirror,
        country_code="fr",
        speed=99_000_000.0,
        started_on=now - datetime.timedelta(hours=1),
        status=StatusEnum.ERRORED,
    )
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=disabled_mirror,
        country_code="fr",
        speed=50_000_000.0,
        started_on=now - datetime.timedelta(hours=1),
    )

    since = now - datetime.timedelta(days=7)
    result = get_mirrors_median_speed(dbsession, since=since)
    assert result == {db_mirror.id: 3_000_000.0}


def test_get_mirrors_median_speed_mb_constraints(
    dbsession: OrmSession,
    worker: models.Worker,
    asia_region: models.Region,
    africa_region: models.Region,
):
    now = datetime.datetime.now()
    since = now - datetime.timedelta(days=7)

    # Use regions/countries that do not collide with worker fixture's fr/ca
    as_country = asia_region.countries[0]  # jp
    af_country = africa_region.countries[0]  # ng
    kr_country = models.Country(code="kr", name="South Korea")
    kr_country.region = asia_region
    dbsession.add(kr_country)

    country_only_mirror = models.Mirror(
        id="country-only.example.org",
        base_url="https://country-only.example.org/kiwix/",
        enabled=True,
        country_only=True,
    )
    country_only_mirror.country = as_country

    region_only_mirror = models.Mirror(
        id="region-only.example.org",
        base_url="https://region-only.example.org/kiwix/",
        enabled=True,
        region_only=True,
    )
    region_only_mirror.region = asia_region

    other_countries_mirror = models.Mirror(
        id="other-countries.example.org",
        base_url="https://other-countries.example.org/kiwix/",
        enabled=True,
        other_countries=["jp", "kr"],
    )

    dbsession.add_all([country_only_mirror, region_only_mirror, other_countries_mirror])
    dbsession.flush()

    # country_only_mirror: only jp (2_000_000) qualifies; kr (99_000_000) excluded
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=country_only_mirror,
        country_code=as_country.code,
        speed=2_000_000.0,
        started_on=now,
    )
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=country_only_mirror,
        country_code=kr_country.code,
        speed=99_000_000.0,
        started_on=now,
    )

    # region_only_mirror: jp (4_000_000) & kr (6_000_000) qualify -> median 5_000_000;
    # ng (99_000_000) in Africa excluded
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=region_only_mirror,
        country_code=as_country.code,
        speed=4_000_000.0,
        started_on=now,
    )
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=region_only_mirror,
        country_code=kr_country.code,
        speed=6_000_000.0,
        started_on=now,
    )
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=region_only_mirror,
        country_code=af_country.code,
        speed=99_000_000.0,
        started_on=now,
    )

    # other_countries_mirror: kr (8_000_000) qualifies; ng (99_000_000) excluded
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=other_countries_mirror,
        country_code=kr_country.code,
        speed=8_000_000.0,
        started_on=now,
    )
    _add_completed_test(
        dbsession,
        worker=worker,
        mirror=other_countries_mirror,
        country_code=af_country.code,
        speed=99_000_000.0,
        started_on=now,
    )

    result = get_mirrors_median_speed(dbsession, since=since)
    assert result == {
        country_only_mirror.id: 2_000_000.0,
        region_only_mirror.id: 5_000_000.0,
        other_countries_mirror.id: 8_000_000.0,
    }
