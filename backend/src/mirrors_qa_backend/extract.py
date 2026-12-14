from typing import Any

import requests

from mirrors_qa_backend import schemas
from mirrors_qa_backend.exceptions import MirrorsRequestError
from mirrors_qa_backend.settings import Settings


def get_current_mirrors() -> list[schemas.Mirror]:
    """
    Current mirrors from the mirrors url.

    Raises:
        pydantic.ValidationError: parser unable to extract the mirrors from the page.
        MirrorsRequestError: a network error occured while fetching mirrors
    """

    try:
        resp = requests.get(
            Settings.MIRRORS_URL, timeout=Settings.REQUESTS_TIMEOUT_SECONDS
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise MirrorsRequestError(
            "network error while fetching mirrors from url"
        ) from exc

    data: dict[str, Any] = resp.json()

    mirrors: list[schemas.Mirror] = []

    for mirror in data.get("mirrors", []):
        if mirror["identifier"] in Settings.MIRRORS_EXCLUSION_LIST:
            continue
        mirrors.append(schemas.Mirror.model_validate(mirror))
    return mirrors
