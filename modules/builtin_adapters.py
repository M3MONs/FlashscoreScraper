"""Adapters exposing existing built-in parsers through the unified BaseSportModule contract."""

from typing import Any

from bs4 import BeautifulSoup

from modules.base import BaseSportModule, ModuleKind, ModuleMeta, ParseContext, TargetType
from utils.url_builder import LEAGUE_SECTIONS


def build_builtin_modules() -> dict[tuple[str, str], tuple[ModuleMeta, type[BaseSportModule]]]:
    import parsers  # noqa: F401 - triggers built-in parser auto-discovery
    from league.football_league_parser import FootballLeagueParser
    from models.event_info.football_event_info import FootballEventInfo
    from models.odds_filter import OddsFilter
    from parsers.base_odds_parser import BaseOddsParser
    from parsers.football.football_event_info_parser import FootballEventInfoParser
    from parsers.football.football_event_parser import FootballEventParser
    from stats.football_stats_parser import FootballStatsParser

    class _FootballEventModule(BaseSportModule):
        sport = "football"
        module_id = "event"
        kind = ModuleKind.EVENT
        target = TargetType.EVENT
        description = "Built-in football match summary parser (date, participants, score, status, league)."

        def parse(self, soup: BeautifulSoup, context: ParseContext) -> Any:
            data = FootballEventParser.parse_event(soup)
            return data.__dict__ if data else {}

    class _FootballStatsModule(BaseSportModule):
        sport = "football"
        module_id = "stats"
        kind = ModuleKind.STATS
        target = TargetType.EVENT
        url_path = FootballStatsParser.url_path
        wait_for_selector = FootballStatsParser.wait_for_selector
        description = "Built-in football match statistics parser grouped by section."

        def parse(self, soup: BeautifulSoup, context: ParseContext) -> Any:
            return FootballStatsParser().parse(str(soup))

    class _FootballLeagueModule(BaseSportModule):
        sport = "football"
        module_id = "league"
        kind = ModuleKind.LEAGUE
        target = TargetType.LEAGUE
        wait_for_selector = FootballLeagueParser.match_selector
        load_more_selector = FootballLeagueParser.load_more_selector
        sections = LEAGUE_SECTIONS
        description = "Built-in football league results and fixtures parser."

        def parse(self, soup: BeautifulSoup, context: ParseContext) -> Any:
            return FootballLeagueParser().parse(str(soup))

    def _make_event_info_module(sport_name: str, info_type: FootballEventInfo) -> type[BaseSportModule]:
        class _EventInfoModule(BaseSportModule):
            sport = sport_name
            module_id = info_type.tab_label
            kind = ModuleKind.EVENT_INFO
            target = TargetType.EVENT
            url_path = info_type.url_path
            wait_for_selector = info_type.wait_for_selector
            description = f"Built-in {sport_name} event-info parser for '{info_type.tab_label}'."

            def parse(self, soup: BeautifulSoup, context: ParseContext) -> Any:
                result = FootballEventInfoParser.parse_event_info(soup, info_type.tab_label)
                return result.__dict__ if result else {}

        _EventInfoModule.__name__ = f"Builtin_{sport_name}_{info_type.tab_label}_Module"
        return _EventInfoModule

    def _make_odds_module(sport_name: str, odds_key: str) -> type[BaseSportModule]:
        class _OddsModule(BaseSportModule):
            sport = sport_name
            module_id = odds_key
            kind = ModuleKind.ODDS
            target = TargetType.EVENT
            url_path = f"odds/{odds_key}/"
            wait_for_selector = ".ui-table__row"
            description = f"Built-in {sport_name} odds parser for '{odds_key}'."

            def parse(self, soup: BeautifulSoup, context: ParseContext) -> Any:
                bookmakers = context.params.get("bookmakers") or []
                odds_filter = OddsFilter(odds=[odds_key], bookmakers=list(bookmakers))
                parser = BaseOddsParser.create(sport_name, odds_key)
                return parser.parse(context.url, str(soup), odds_filter)

        _OddsModule.__name__ = f"Builtin_{sport_name}_odds_{odds_key}_Module"
        return _OddsModule

    entries: dict[tuple[str, str], tuple[ModuleMeta, type[BaseSportModule]]] = {}

    static_classes: list[type[BaseSportModule]] = [
        _FootballEventModule,
        _FootballStatsModule,
        _FootballLeagueModule,
        *(_make_event_info_module("football", info_type) for info_type in FootballEventInfo),
    ]

    for cls in static_classes:
        meta = cls.build_meta(source="builtin")
        entries[(meta.sport, meta.module_id)] = (meta, cls)

    for sport_name, odds_map in BaseOddsParser._registry.items():
        if not sport_name:
            continue
        for odds_key in odds_map:
            if not odds_key:
                continue
            cls = _make_odds_module(sport_name, odds_key)
            meta = cls.build_meta(source="builtin")
            entries[(meta.sport, meta.module_id)] = (meta, cls)

    return entries
