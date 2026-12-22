import datetime
from typing import Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session as OrmSession

from mirrors_qa_backend import schemas
from mirrors_qa_backend.cli import scheduler
from mirrors_qa_backend.cli.scheduler import (
    TaskConfig,
    run_due_tasks,
    schedule_tests,
    update_mirrors_speed,
)
from mirrors_qa_backend.db.mirrors import create_or_update_mirror_status
from mirrors_qa_backend.db.models import Mirror, Test, Worker
from mirrors_qa_backend.db.tests import list_tests
from mirrors_qa_backend.enums import StatusEnum


def test_schedule_tests_skips_disabled_mirrors(
    dbsession: OrmSession,
    worker: Worker,
    db_mirror: Mirror,
):
    worker.last_seen_on = datetime.datetime.fromtimestamp(0)
    disabled_mirror = Mirror(
        id="dumps.wikimedia.org",
        base_url="https://dumps.wikimedia.org/kiwix",
        enabled=False,
        asn=None,
        score=None,
        latitude=None,
        longitude=None,
        country_only=None,
        region_only=None,
        as_only=None,
        other_countries=None,
    )
    dbsession.add_all([worker, disabled_mirror])
    dbsession.flush()

    schedule_tests(dbsession, expire_tests_since=3600, workers_since=60)

    result = list_tests(dbsession, worker_id=worker.id)
    assert result.nb_tests == len(worker.countries)
    assert {test.mirror_url for test in result.tests} == {db_mirror.base_url}


def test_schedule_tests_skips_mirror_disabled_on_update(
    dbsession: OrmSession,
    worker: Worker,
    schema_mirror: schemas.Mirror,
):
    worker.last_seen_on = datetime.datetime.fromtimestamp(0)
    dbsession.add(worker)
    dbsession.flush()

    schema_mirror.enabled = False
    create_or_update_mirror_status(dbsession, [schema_mirror])

    schedule_tests(dbsession, expire_tests_since=3600, workers_since=60)

    result = list_tests(dbsession, worker_id=worker.id)
    assert result.nb_tests == 0


def test_task_config_lifecycle(dbsession: OrmSession):
    calls: list[OrmSession] = []

    def sample_task(session: OrmSession) -> None:
        calls.append(session)

    task = TaskConfig(func=sample_task, interval=datetime.timedelta(minutes=10))
    assert task.task_name == "sample_task"

    named_task = TaskConfig(
        func=sample_task,
        interval=datetime.timedelta(minutes=10),
        name="custom_name",
        enabled=False,
    )
    assert named_task.task_name == "custom_name"
    assert named_task.should_run(datetime.datetime.now()) is False

    now = datetime.datetime.now()
    assert task.should_run(now) is True
    task.execute(dbsession)
    assert calls == [dbsession]
    assert task.should_run(datetime.datetime.now()) is False
    later = datetime.datetime.now() + datetime.timedelta(minutes=11)
    assert task.should_run(later) is True


def test_run_due_tasks_isolates_errors(monkeypatch: pytest.MonkeyPatch):
    executed: list[str] = []

    class DummySessionCtx:
        def __enter__(self) -> Any:
            return object()

        def __exit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(scheduler.Session, "begin", lambda: DummySessionCtx())

    def failing_task(_: OrmSession) -> None:
        executed.append("failing")
        raise RuntimeError("fail")

    def succeeding_task(_: OrmSession) -> None:
        executed.append("succeeding")

    tasks = [
        TaskConfig(func=failing_task, interval=datetime.timedelta(minutes=5)),
        TaskConfig(func=succeeding_task, interval=datetime.timedelta(minutes=5)),
    ]

    run_due_tasks(tasks, now=datetime.datetime.now())
    assert executed == ["failing", "succeeding"]


def _add_mirror_with_speed(
    dbsession: OrmSession,
    *,
    worker: Worker,
    mirror_id: str,
    speed_bps: float | None,
) -> Mirror:
    mirror = Mirror(
        id=mirror_id,
        base_url=f"https://{mirror_id}/kiwix/",
        enabled=True,
    )
    dbsession.add(mirror)
    dbsession.flush()

    if speed_bps is not None:
        test = Test(
            status=StatusEnum.SUCCEEDED,
            country_code="fr",
            speed=speed_bps,
            started_on=datetime.datetime.now(),
        )
        test.worker = worker
        test.mirror = mirror
        dbsession.add(test)
        dbsession.flush()
    return mirror


def test_update_mirrors_speed_filters_and_posts_updates(
    dbsession: OrmSession,
    worker: Worker,
    monkeypatch: pytest.MonkeyPatch,
):
    _add_mirror_with_speed(
        dbsession, worker=worker, mirror_id="eligible-ok.org", speed_bps=12_345_600.0
    )
    _add_mirror_with_speed(
        dbsession, worker=worker, mirror_id="manual-low.org", speed_bps=20_000_000.0
    )
    _add_mirror_with_speed(
        dbsession,
        worker=worker,
        mirror_id="manual-boundary.org",
        speed_bps=20_000_000.0,
    )
    _add_mirror_with_speed(
        dbsession, worker=worker, mirror_id="dropped-slow.org", speed_bps=800_000.0
    )
    _add_mirror_with_speed(
        dbsession, worker=worker, mirror_id="no-tests.org", speed_bps=None
    )

    remote_speeds = [
        schemas.MirrorSpeed(ident="eligible-ok.org", speed=5000),
        schemas.MirrorSpeed(ident="manual-low.org", speed=100),
        schemas.MirrorSpeed(ident="manual-boundary.org", speed=1000),
        schemas.MirrorSpeed(ident="dropped-slow.org", speed=6000),
        schemas.MirrorSpeed(ident="no-tests.org", speed=7000),
    ]

    mock_get = MagicMock(return_value=remote_speeds)
    mock_post = MagicMock()

    monkeypatch.setattr(scheduler, "get_mirrors_speed", mock_get)
    monkeypatch.setattr(scheduler, "post_mirrors_speed", mock_post)

    url = "https://example.org/well-known/mirrors-speed"
    update_mirrors_speed(
        dbsession,
        url=url,
        token="secret-token",
        lookback=datetime.timedelta(days=7),
        min_threshold=1000,
    )

    mock_get.assert_called_once_with(url)
    mock_post.assert_called_once_with(
        url,
        "secret-token",
        [schemas.MirrorSpeed(ident="eligible-ok.org", speed=12346)],
    )


def test_update_mirrors_speed_skips_post_when_no_qualifying_updates(
    dbsession: OrmSession,
    worker: Worker,
    monkeypatch: pytest.MonkeyPatch,
):
    _add_mirror_with_speed(
        dbsession, worker=worker, mirror_id="too-slow.org", speed_bps=500_000.0
    )

    mock_get = MagicMock(
        return_value=[schemas.MirrorSpeed(ident="too-slow.org", speed=5000)]
    )
    mock_post = MagicMock()

    monkeypatch.setattr(scheduler, "get_mirrors_speed", mock_get)
    monkeypatch.setattr(scheduler, "post_mirrors_speed", mock_post)

    url = "https://example.org/well-known/mirrors-speed"
    update_mirrors_speed(
        dbsession,
        url=url,
        token="secret-token",
        lookback=datetime.timedelta(days=7),
        min_threshold=1000,
    )
    mock_get.assert_called_once_with(url)
    mock_post.assert_not_called()


def test_update_mirrors_speed_skips_without_token(
    dbsession: OrmSession,
    monkeypatch: pytest.MonkeyPatch,
):
    mock_get = MagicMock()
    mock_post = MagicMock()

    monkeypatch.setattr(scheduler, "get_mirrors_speed", mock_get)
    monkeypatch.setattr(scheduler, "post_mirrors_speed", mock_post)

    update_mirrors_speed(
        dbsession,
        url="https://example.org/well-known/mirrors-speed",
        token="",
    )
    mock_get.assert_not_called()
    mock_post.assert_not_called()
