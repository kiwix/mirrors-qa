import pydantic
import requests

from mirrors_qa_backend import schemas
from mirrors_qa_backend.exceptions import MirrorsRequestError
from mirrors_qa_backend.settings import Settings


def get_mirrors_speed(
    url: str,
    *,
    timeout: float = Settings.REQUESTS_TIMEOUT_SECONDS,
) -> list[schemas.MirrorSpeed]:
    """Fetch current mirror speeds from the mirrors-speed endpoint."""
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise MirrorsRequestError(
            "network error while fetching mirror speeds from url"
        ) from exc

    adapter = pydantic.TypeAdapter(list[schemas.MirrorSpeed])
    return adapter.validate_python(resp.json())


def post_mirrors_speed(
    url: str,
    token: str,
    speeds: list[schemas.MirrorSpeed],
    *,
    timeout: float = Settings.REQUESTS_TIMEOUT_SECONDS,
) -> None:
    """Submit updated mirror speeds to the mirrors-speed endpoint."""
    if not token:
        raise ValueError("MIRRORS_SPEED_TOKEN must be set to post mirror speeds")

    payload = [mirror_speed.model_dump() for mirror_speed in speeds]
    try:
        resp = requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise MirrorsRequestError(
            "network error while posting mirror speeds to url"
        ) from exc
