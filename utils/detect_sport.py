import re
from urllib.parse import urlparse

from models.sports import Sports

_SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,48}$")
_RESERVED_FIRST_SEGMENTS = frozenset({"match", "player", "team", "news", "favorites", "odds", "r", "x"})


def _known_sports() -> set[str]:
    known = {sport.value for sport in Sports}
    try:
        from modules import get_registry

        known.update(get_registry().list_sports())
    except Exception:
        pass
    return known


def detect_sport_from_url(url: str) -> str:
    """Detects the sport type from the given Flashscore URL.

    Checks registered sports (built-in Sports enum + custom modules) first,
    then falls back to Flashscore URL path conventions (/match/<sport>/... or /<sport>/...).
    """
    parsed = urlparse(url)
    segments = [seg.lower() for seg in parsed.path.split("/") if seg]
    known = _known_sports()

    if len(segments) >= 2 and segments[0] == "match":
        candidate = segments[1]
        if candidate in known:
            return candidate
        # Flashscore event URLs for modern sports use /match/<sport>/<home>/<away>/
        if len(segments) >= 3 and _SLUG_PATTERN.match(candidate) and not candidate.isdigit():
            return candidate

    if segments and segments[0] in known:
        return segments[0]

    lowered = url.lower()
    for sport in sorted(known):
        if sport in lowered:
            return sport

    if len(segments) >= 2 and segments[0] not in _RESERVED_FIRST_SEGMENTS and _SLUG_PATTERN.match(segments[0]):
        return segments[0]

    raise ValueError(f"Cannot detect sport type from URL: {url}")
