import re
from typing import Any
from urllib.parse import urlparse

from models.sports import Sports

_INFERRED_SPORT_PATTERN = re.compile(r"\A[a-z][a-z0-9-]{0,30}\Z")
_RESERVED_FIRST_SEGMENTS = frozenset({"match", "player", "team", "news", "favorites", "odds", "r", "x"})
_MATCH_SUBROUTES = frozenset(
    {"summary", "odds", "h2h", "standings", "draw", "lineups", "news", "commentary", "stats", "point-by-point"}
)


def _is_flashscore_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    labels = hostname.lower().split(".")
    return "flashscore" in labels


def _known_sports(registry: Any = None) -> set[str]:
    known = {sport.value for sport in Sports}
    try:
        if registry is None:
            from modules import get_registry

            registry = get_registry()
        known.update(registry.list_sports())
    except Exception:
        pass
    return known


def detect_sport_from_url(url: str, *, registry: Any = None) -> str:
    """Detects the sport type from a Flashscore URL.

    Checks registered sports (built-in Sports enum + custom modules) by exact path segment first,
    then falls back to Flashscore path conventions (/match/<sport>/<home>/<away>/ or /<sport>/...).
    """
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"} or not _is_flashscore_host(parsed.hostname):
        raise ValueError(f"Cannot detect sport type from URL: {url}")

    raw_segments = [seg for seg in parsed.path.split("/") if seg]
    segments = [seg.lower() for seg in raw_segments]
    if not segments:
        raise ValueError(f"Cannot detect sport type from URL: {url}")

    known = _known_sports(registry)

    if len(segments) >= 2 and segments[0] == "match":
        candidate = segments[1]
        if candidate in known:
            return candidate
        # Modern Flashscore event URLs use /match/<sport>/<home-slug>/<away-slug>/
        if (
            len(segments) >= 4
            and segments[2] not in _MATCH_SUBROUTES
            and raw_segments[1] == candidate
            and _INFERRED_SPORT_PATTERN.match(candidate)
            and not candidate.isdigit()
        ):
            return candidate
        raise ValueError(f"Cannot detect sport type from URL: {url}")

    if segments[0] in known:
        return segments[0]

    if (
        len(segments) >= 2
        and segments[0] not in _RESERVED_FIRST_SEGMENTS
        and raw_segments[0] == segments[0]
        and _INFERRED_SPORT_PATTERN.match(segments[0])
    ):
        return segments[0]

    raise ValueError(f"Cannot detect sport type from URL: {url}")
