import datetime
from typing import Any

from humanfriendly import parse_timespan

from mirrors_qa_backend.settings import Settings, getenv


def _parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


class SchedulerSettings(Settings):
    """Scheduler settings"""

    # number of seconds the scheduler sleeps between ticks checking due tasks
    TICK_SECONDS: float = parse_timespan(
        getenv("SCHEDULER_TICK_DURATION", default="1m")
    )
    # number of seconds the scheduler sleeps before attempting to create tests
    CREATE_TESTS_SLEEP_SECONDS: float = parse_timespan(
        getenv("CREATE_TESTS_SLEEP_DURATION", default="3h")
    )
    # number of seconds into the past to determine if a worker is idle
    IDLE_WORKER_SECONDS: float = parse_timespan(
        getenv("IDLE_WORKER_DURATION", default="1h")
    )
    # number of seconds to wait before expiring a test whose data never arrived
    EXPIRE_TEST_SECONDS: float = parse_timespan(
        getenv("EXPIRE_TEST_DURATION", default="1d")
    )
    # interval for refreshing the list of mirrors from MIRRORS_LIST_URL
    MIRRORS_UPDATE_INTERVAL: datetime.timedelta = datetime.timedelta(
        seconds=parse_timespan(getenv("MIRRORS_UPDATE_INTERVAL", default="3h"))
    )
    MIRRORS_UPDATE_ENABLED: bool = _parse_bool(
        getenv("MIRRORS_UPDATE_ENABLED", default=True)
    )
    SCHEDULE_TESTS_ENABLED: bool = _parse_bool(
        getenv("SCHEDULE_TESTS_ENABLED", default=True)
    )
    # endpoint for fetching and posting mirror speed values
    MIRRORS_SPEED_URL: str = getenv(
        "MIRRORS_SPEED_URL",
        default="https://lb.download.kiwix.org/well-known/mirrors-speed",
    )
    # bearer token for authenticating POST requests to MIRRORS_SPEED_URL
    MIRRORS_SPEED_TOKEN: str = getenv("MIRRORS_SPEED_TOKEN", default="")
    # interval for updating mirror speed values on MIRRORS_SPEED_URL
    MIRRORS_SPEED_UPDATE_INTERVAL: datetime.timedelta = datetime.timedelta(
        seconds=parse_timespan(getenv("MIRRORS_SPEED_UPDATE_INTERVAL", default="1d"))
    )
    # enable/disable periodic speed updates (defaults to enabled when token is set)
    MIRRORS_SPEED_UPDATE_ENABLED: bool = _parse_bool(
        getenv(
            "MIRRORS_SPEED_UPDATE_ENABLED",
            default=bool(MIRRORS_SPEED_TOKEN),
        )
    )
    # lookback window of SUCCEEDED tests used to compute mirror median speed
    MIRRORS_SPEED_LOOKBACK_DURATION: datetime.timedelta = datetime.timedelta(
        seconds=parse_timespan(getenv("MIRRORS_SPEED_LOOKBACK_DURATION", default="7d"))
    )
    # mirrors with previous or computed speed <= this threshold are not updated
    MIRRORS_SPEED_MIN_THRESHOLD: int = int(
        getenv("MIRRORS_SPEED_MIN_THRESHOLD", default=1000)
    )
