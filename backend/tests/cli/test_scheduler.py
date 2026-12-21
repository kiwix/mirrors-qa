import datetime

from sqlalchemy.orm import Session as OrmSession

from mirrors_qa_backend import schemas
from mirrors_qa_backend.cli.scheduler import schedule_tests
from mirrors_qa_backend.db.mirrors import create_or_update_mirror_status
from mirrors_qa_backend.db.models import Mirror, Worker
from mirrors_qa_backend.db.tests import list_tests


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
