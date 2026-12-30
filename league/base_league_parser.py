from abc import ABC, abstractmethod

from models.league_match import LeagueMatch
from utils.url_builder import LEAGUE_SECTIONS


class BaseLeagueParser(ABC):
    """Base class for sport-specific league results/fixtures page parsers."""

    match_selector: str
    load_more_selector: str | None = None
    sections: tuple[str, ...] = LEAGUE_SECTIONS

    @abstractmethod
    def parse(self, data: str, url: str = "") -> list[LeagueMatch]:
        """Parses a league results or fixtures page into matches."""
