"""Read what the image CDN currently serves at a hosted URL."""

import requests

from publish.models import PublishError

TIMEOUT = 30


def fetch_hosted(url: str, session=None) -> bytes | None:
    """Return the bytes served at ``url``, or ``None`` when nothing is there.

    The CDN is S3-backed, which answers 403 rather than 404 for a missing key,
    so both count as "not there". Any other non-200 is an error.
    """
    session = session or requests
    try:
        resp = session.get(url, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise PublishError(f"Could not fetch {url}: {e}") from e
    if resp.status_code in (403, 404):
        return None
    if resp.status_code != 200:
        raise PublishError(f"{url} returned {resp.status_code}")
    return resp.content
