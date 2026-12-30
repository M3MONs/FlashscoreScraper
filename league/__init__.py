from typing import Any

from bs4 import BeautifulSoup

from league.base_league_parser import BaseLeagueParser
from league.football_league_parser import FootballLeagueParser
from models.league_match import LeagueMatch
from models.sports import Sports
from utils.url_builder import LEAGUE_SECTIONS

# Sports supporting `league`. To add a sport: create league/<sport>_league_parser.py and register it here,
# or register a custom ModuleKind.LEAGUE module via ModuleRegistry / MCP.
_LEAGUE_PARSERS: dict[str, type[BaseLeagueParser]] = {
    Sports.FOOTBALL.value: FootballLeagueParser,
}


class _CustomLeagueParserAdapter(BaseLeagueParser):
    def __init__(self, sport_type: str, module: Any) -> None:
        self._sport_type = sport_type
        self._module = module
        self.match_selector = module.wait_for_selector or "div.event__match"
        self.load_more_selector = module.load_more_selector
        self.sections = tuple(module.sections) if module.sections else LEAGUE_SECTIONS

    def parse(self, data: str, url: str = "") -> list[LeagueMatch]:
        from modules.base import ParseContext
        from modules.subprocess_module import SubprocessSportModule

        ctx = ParseContext(sport=self._sport_type, url=url)
        if isinstance(self._module, SubprocessSportModule):
            raw = self._module.parse_html(data, ctx)
        else:
            raw = self._module.parse(BeautifulSoup(data, "html.parser"), ctx)
        if not raw:
            return []
        matches: list[LeagueMatch] = []
        for item in raw:
            if isinstance(item, LeagueMatch):
                matches.append(item)
            elif isinstance(item, dict):
                matches.append(
                    LeagueMatch(
                        event_url=str(item["event_url"]),
                        status=str(item.get("status", "finished")),
                        round=item.get("round"),
                        date=str(item.get("date", "")),
                        home=str(item.get("home", "")),
                        away=str(item.get("away", "")),
                        score_home=item.get("score_home"),
                        score_away=item.get("score_away"),
                    )
                )
        return matches


def get_league_parser(sport_type: str, *, registry: Any = None) -> BaseLeagueParser:
    """Returns the league parser for the given sport, raises ValueError when the sport has no league support."""
    if sport_type in _LEAGUE_PARSERS:
        return _LEAGUE_PARSERS[sport_type]()

    from modules import ModuleKind, get_registry

    reg = registry if registry is not None else get_registry()
    custom = reg.get_by_kind(sport_type, ModuleKind.LEAGUE)
    if custom is not None:
        return _CustomLeagueParserAdapter(sport_type, custom)

    raise ValueError(f"League scraping is not supported for sport '{sport_type}'")
