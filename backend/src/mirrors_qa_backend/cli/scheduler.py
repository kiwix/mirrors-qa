import datetime
import random
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from types import FrameType

from sqlalchemy.orm import Session as OrmSession

from mirrors_qa_backend import logger, schemas
from mirrors_qa_backend.db import Session
from mirrors_qa_backend.db.mirrors import (
    create_or_update_mirror_status,
    get_enabled_mirrors,
)
from mirrors_qa_backend.db.tests import (
    create_test,
    expire_tests,
    get_mirrors_median_speed,
    list_tests,
)
from mirrors_qa_backend.db.worker import get_idle_workers
from mirrors_qa_backend.enums import StatusEnum
from mirrors_qa_backend.extract import get_current_mirrors
from mirrors_qa_backend.mirrors_speed import get_mirrors_speed, post_mirrors_speed
from mirrors_qa_backend.settings.scheduler import SchedulerSettings


def getnow() -> datetime.datetime:
    """Return the current naive datetime."""
    return datetime.datetime.now()


@dataclass
class TaskConfig:
    """Configuration for a background task with interval-based execution."""

    func: Callable[[OrmSession], None]
    interval: datetime.timedelta
    name: str | None = None
    enabled: bool = True
    _last_run: datetime.datetime = field(
        default_factory=lambda: datetime.datetime.fromtimestamp(0).replace(tzinfo=None)
    )

    @property
    def task_name(self) -> str:
        return self.name or getattr(self.func, "__name__", repr(self.func))

    def should_run(self, now: datetime.datetime) -> bool:
        """Check if this task is enabled and due based on its interval."""
        return self.enabled and now - self._last_run >= self.interval

    def execute(self, session: OrmSession) -> None:
        """Execute the task and update the last run timestamp."""
        self.func(session)
        self._last_run = getnow()


def sync_mirrors(session: OrmSession) -> None:
    """Fetch current mirrors from endpoint and sync their status in the DB."""
    logger.info("Updating mirrors list.")
    results = create_or_update_mirror_status(session, get_current_mirrors())
    logger.info(
        f"Updated mirrors list. Added {results.nb_mirrors_added} mirror(s), "
        f"disabled {results.nb_mirrors_disabled} mirror(s)."
    )


def schedule_tests(
    session: OrmSession,
    *,
    expire_tests_since: float = SchedulerSettings.EXPIRE_TEST_SECONDS,
    workers_since: float = SchedulerSettings.IDLE_WORKER_SECONDS,
) -> None:
    mirrors = get_enabled_mirrors(session)
    # expire tests whose results have not been reported
    expired_tests = expire_tests(
        session,
        interval=datetime.timedelta(seconds=expire_tests_since),
    )
    for expired_test in expired_tests:
        logger.info(
            f"Expired test {expired_test.id}, "
            f"country: {expired_test.country_code}, "
            f"worker: {expired_test.worker_id}"
        )

    idle_workers = get_idle_workers(
        session,
        interval=datetime.timedelta(
            seconds=workers_since,
        ),
    )
    if not idle_workers:
        logger.info("No idle workers found.")

    # Create tests for the countries the worker is responsible for..
    for idle_worker in idle_workers:
        if not idle_worker.countries:
            logger.info(f"No countries registered for idle worker {idle_worker.id}")
            continue
        # While we have expired "unreported" tests, it is possible that
        # a test for a mirror might still be PENDING as the interval
        # for expiration and that of the scheduler might overlap.
        # In such scenarios, we skip creating a test for such workers.
        pending_tests = list_tests(
            session,
            worker_id=idle_worker.id,
            statuses=[StatusEnum.PENDING],
        )

        if pending_tests.nb_tests:
            logger.info(
                "Skipping creation of new test entries for "
                f"{idle_worker.id} as {pending_tests.nb_tests} "
                f"tests are still pending."
            )
            continue

        # Create a test for each mirror from the countries the worker registered
        countries = list(idle_worker.countries)
        random.shuffle(countries)
        for country in countries:
            for mirror in mirrors:
                new_test = create_test(
                    session=session,
                    worker=idle_worker,
                    country_code=country.code,
                    mirror=mirror,
                )
                logger.info(
                    f"Created new test {new_test.id} for worker "
                    f"{idle_worker.id} in location {country.name} "
                    f"for mirror {mirror.id}"
                )


def update_mirrors_speed(
    session: OrmSession,
    *,
    url: str = SchedulerSettings.MIRRORS_SPEED_URL,
    token: str = SchedulerSettings.MIRRORS_SPEED_TOKEN,
    lookback: datetime.timedelta = SchedulerSettings.MIRRORS_SPEED_LOOKBACK_DURATION,
    min_threshold: int = SchedulerSettings.MIRRORS_SPEED_MIN_THRESHOLD,
) -> None:
    """Compute median mirror speeds and submit updates to mirrors-speed endpoint.

    Only mirrors whose previous speed on the endpoint is strictly greater than
    min_threshold are eligible.
    """
    if not token:
        logger.warning("Skipping mirror speed update: MIRRORS_SPEED_TOKEN is not set.")
        return

    remote_speeds = get_mirrors_speed(url)
    eligible_mirrors: dict[str, int] = {}
    for mirror_speed in remote_speeds:
        if mirror_speed.speed <= min_threshold:
            logger.debug(
                f"Skipping mirror {mirror_speed.ident}: previous speed "
                f"{mirror_speed.speed} is <= {min_threshold} (manually handled)."
            )
            continue
        eligible_mirrors[mirror_speed.ident] = mirror_speed.speed

    if not eligible_mirrors:
        logger.info(
            "No mirrors eligible for speed update "
            f"(none with previous speed > {min_threshold})."
        )
        return

    since = getnow() - lookback
    median_speeds_bps = get_mirrors_median_speed(
        session,
        since=since,
        mirror_ids=list(eligible_mirrors.keys()),
    )

    updates: list[schemas.MirrorSpeed] = []
    for ident, previous_speed in eligible_mirrors.items():
        median_bps = median_speeds_bps.get(ident)
        if median_bps is None:
            logger.info(
                f"Skipping mirror {ident}: no qualifying succeeded tests "
                f"since {since.isoformat()}."
            )
            continue

        computed_speed = round(median_bps / 1000)
        if computed_speed <= min_threshold:
            logger.warning(
                f"Skipping mirror {ident}: computed speed {computed_speed} "
                f"is <= threshold {min_threshold} (previous: {previous_speed})."
            )
            continue

        logger.info(
            f"Queueing speed update for mirror {ident}: "
            f"{previous_speed} -> {computed_speed}"
        )
        updates.append(schemas.MirrorSpeed(ident=ident, speed=computed_speed))

    if not updates:
        logger.info("No mirror speed updates to submit.")
        return

    post_mirrors_speed(url, token, updates)
    logger.info(f"Submitted speed updates for {len(updates)} mirror(s).")


def build_tasks(
    *,
    create_tests_sleep_seconds: float = SchedulerSettings.CREATE_TESTS_SLEEP_SECONDS,
    expire_tests_since: float = SchedulerSettings.EXPIRE_TEST_SECONDS,
    workers_since: float = SchedulerSettings.IDLE_WORKER_SECONDS,
) -> list[TaskConfig]:
    """Build the ordered list of periodic scheduler tasks."""
    return [
        TaskConfig(
            func=sync_mirrors,
            interval=SchedulerSettings.MIRRORS_UPDATE_INTERVAL,
            enabled=SchedulerSettings.MIRRORS_UPDATE_ENABLED,
        ),
        TaskConfig(
            func=partial(
                schedule_tests,
                expire_tests_since=expire_tests_since,
                workers_since=workers_since,
            ),
            interval=datetime.timedelta(seconds=create_tests_sleep_seconds),
            name="schedule_tests",
            enabled=SchedulerSettings.SCHEDULE_TESTS_ENABLED,
        ),
        TaskConfig(
            func=update_mirrors_speed,
            interval=SchedulerSettings.MIRRORS_SPEED_UPDATE_INTERVAL,
            enabled=SchedulerSettings.MIRRORS_SPEED_UPDATE_ENABLED,
        ),
    ]


def run_due_tasks(
    tasks: list[TaskConfig],
    *,
    now: datetime.datetime | None = None,
) -> None:
    """Execute all enabled tasks whose interval has elapsed."""
    current_time = now if now is not None else getnow()
    for task in tasks:
        if not task.should_run(current_time):
            continue
        logger.info(f"Running scheduled task: {task.task_name}")
        try:
            with Session.begin() as session:
                task.execute(session)
        except Exception as exc:
            logger.error(f"Error executing task {task.task_name}: {exc!s}")


def main(
    create_tests_sleep_seconds: float = SchedulerSettings.CREATE_TESTS_SLEEP_SECONDS,
    expire_tests_since: float = SchedulerSettings.EXPIRE_TEST_SECONDS,
    workers_since: float = SchedulerSettings.IDLE_WORKER_SECONDS,
    tick_seconds: float = SchedulerSettings.TICK_SECONDS,
):
    should_stop = False

    def handle_shutdown(signum: int, _frame: FrameType | None) -> None:
        nonlocal should_stop
        logger.info(f"Received signal {signum}, shutting down scheduler.")
        should_stop = True

    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)
    signal.signal(signal.SIGQUIT, handle_shutdown)

    tasks = build_tasks(
        create_tests_sleep_seconds=create_tests_sleep_seconds,
        expire_tests_since=expire_tests_since,
        workers_since=workers_since,
    )
    while not should_stop:
        run_due_tasks(tasks)
        logger.debug(f"Sleeping for {tick_seconds} seconds.")
        for _ in range(int(tick_seconds)):
            if should_stop:
                break
            time.sleep(1)
