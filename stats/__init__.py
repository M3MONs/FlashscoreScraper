from typing import Any

from bs4 import BeautifulSoup

from models.sports import Sports
from stats.base_stats_parser import BaseStatsParser
from stats.football_stats_parser import FootballStatsParser

# Sports supporting --with-stats. To add a sport: create stats/<sport>_stats_parser.py and register it here,
# or register a custom ModuleKind.STATS module via ModuleRegistry / MCP.
_STATS_PARSERS: dict[str, type[BaseStatsParser]] = {
    Sports.FOOTBALL.value: FootballStatsParser,
}


class _CustomStatsParserAdapter(BaseStatsParser):
    def __init__(self, sport_type: str, module: Any) -> None:
        self._sport_type = sport_type
        self._module = module
        self.url_path = module.url_path or "summary/stats/"
        self.wait_for_selector = module.wait_for_selector

    def parse(self, data: str, url: str = "") -> dict[str, Any]:
        from modules.base import ParseContext
        from modules.subprocess_module import SubprocessSportModule

        ctx = ParseContext(sport=self._sport_type, url=url)
        if isinstance(self._module, SubprocessSportModule):
            result = self._module.parse_html(data, ctx)
        else:
            result = self._module.parse(BeautifulSoup(data, "html.parser"), ctx)
        if not result:
            raise ValueError("No stats available")
        return result


def get_stats_parser(sport_type: str, *, registry: Any = None) -> BaseStatsParser:
    """Returns the stats parser for the given sport, raises ValueError when the sport has no stats support."""
    if sport_type in _STATS_PARSERS:
        return _STATS_PARSERS[sport_type]()

    from modules import ModuleKind, get_registry

    reg = registry if registry is not None else get_registry()
    custom = reg.get_by_kind(sport_type, ModuleKind.STATS)
    if custom is not None:
        return _CustomStatsParserAdapter(sport_type, custom)

    raise ValueError(f"Stats are not supported for sport '{sport_type}'")
