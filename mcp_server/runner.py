from __future__ import annotations

import logging
from typing import Any, Literal

from bs4 import BeautifulSoup

from league import get_league_parser
from mcp_server.browser_session import PageFetcher
from models.fetch_odds_response import FetchOddsResponse
from models.league_match import LeagueMatch
from models.odds.odds_factory import get_odds_enum
from models.odds_filter import OddsFilter
from models.odds_result import OddsResult
from modules import ModuleRegistry, ParseContext, TargetType
from parsers.base_parser import BaseParser
from stats import get_stats_parser
from utils.detect_sport import detect_sport_from_url
from utils.json_formatter import JsonFormatter
from utils.url_builder import LEAGUE_SECTIONS, FlashscoreUrlBuilder

logger = logging.getLogger(__name__)

ScrapeCommand = Literal["event", "event_with_stats", "event_info", "odds", "league"]


class AsyncScraperRunner:
    """Async execution bridge sharing one PageFetcher across MCP scrape and module tools."""

    def __init__(self, fetcher: PageFetcher, registry: ModuleRegistry) -> None:
        self.fetcher = fetcher
        self.registry = registry

    def resolve_sport(self, url: str, sport: str | None) -> str:
        return sport if sport is not None else detect_sport_from_url(url)

    async def run_module(
        self,
        *,
        url: str,
        module_id: str,
        sport: str | None = None,
        timeout: int = 15,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        resolved_sport = self.resolve_sport(url, sport)
        module = self.registry.get(resolved_sport, module_id)
        ctx_params = params or {}

        if module.target == TargetType.LEAGUE:
            sections = module.sections or LEAGUE_SECTIONS
            combined: list[Any] = []
            errors: list[str] = []
            for section in sections:
                section_url = FlashscoreUrlBuilder.build_league_url(resolved_sport, url, section)
                try:
                    html = await self.fetcher.fetch_page(
                        section_url,
                        wait_for_selector=module.wait_for_selector,
                        load_more_selector=module.load_more_selector,
                        timeout=timeout,
                    )
                except Exception as exc:
                    logger.warning("Failed to fetch league section %s: %s", section_url, exc)
                    errors.append(section_url)
                    continue
                parsed = module.parse(
                    BeautifulSoup(html, "html.parser"),
                    ParseContext(sport=resolved_sport, url=section_url, params=ctx_params),
                )
                if isinstance(parsed, list):
                    combined.extend(parsed)
                elif parsed is not None:
                    combined.append(parsed)
            if len(errors) == len(sections):
                return {"error": f"Failed to fetch league sections for {url}", "url": errors[0]}
            return JsonFormatter._convert_to_serializable(
                {"sport": resolved_sport, "module_id": module_id, "url": url, "data": combined}
            )

        if module.target == TargetType.EVENT and module.url_path:
            fetch_url = FlashscoreUrlBuilder.build_event_info_url(url, module.url_path)
        else:
            fetch_url = url

        html = await self.fetcher.fetch_page(
            fetch_url,
            wait_for_selector=module.wait_for_selector,
            load_more_selector=module.load_more_selector,
            timeout=timeout,
        )
        parsed = module.parse(
            BeautifulSoup(html, "html.parser"),
            ParseContext(sport=resolved_sport, url=fetch_url, params=ctx_params),
        )
        return JsonFormatter._convert_to_serializable(
            {"sport": resolved_sport, "module_id": module_id, "url": fetch_url, "data": parsed}
        )

    async def scrape(
        self,
        *,
        command: ScrapeCommand,
        url: str,
        sport: str | None = None,
        odds_types: list[str] | None = None,
        bookmakers: list[str] | None = None,
        timeout: int = 15,
    ) -> dict[str, Any]:
        resolved_sport = self.resolve_sport(url, sport)
        parser = BaseParser.create(resolved_sport)

        if command == "event":
            html = await self.fetcher.fetch_page(url, timeout=timeout)
            event = parser.parse_event(url, html)
            result: Any = {"event_url": url, **event} if "error" not in event else event
            return JsonFormatter._convert_to_serializable(result)

        if command == "event_with_stats":
            stats_parser = get_stats_parser(resolved_sport)
            event_html = await self.fetcher.fetch_page(url, timeout=timeout)
            event = parser.parse_event(url, event_html)
            if "error" not in event:
                stats_url = FlashscoreUrlBuilder.build_event_info_url(url, stats_parser.url_path)
                try:
                    stats_html = await self.fetcher.fetch_page(
                        stats_url, wait_for_selector=stats_parser.wait_for_selector, timeout=timeout
                    )
                except Exception as exc:
                    raise ValueError(f"No stats available for {url}") from exc
                event = {"event_url": url, **event, "stats": stats_parser.parse(stats_html)}
            return JsonFormatter._convert_to_serializable(event)

        if command == "event_info":
            page_html = await self.fetcher.fetch_page(url, timeout=timeout)
            available_types = parser.detect_available_event_info_types(page_html)
            if not available_types:
                return {"event_url": url}
            typed_urls = {
                info_type.tab_label: FlashscoreUrlBuilder.build_event_info_url(url, info_type.url_path)
                for info_type in available_types
            }
            wait_selectors = {info_type.tab_label: info_type.wait_for_selector for info_type in available_types}
            pages = await self.fetcher.fetch_pages(typed_urls, wait_selectors, timeout=timeout)
            parsed_info = {
                info_type.tab_label: parser.parse_event_info(
                    typed_urls[info_type.tab_label], pages.get(info_type.tab_label, ""), info_type.tab_label
                )
                for info_type in available_types
            }
            return JsonFormatter._convert_to_serializable({"event_url": url, **parsed_info})

        if command == "odds":
            odds_filter = OddsFilter(odds=list(odds_types or []), bookmakers=list(bookmakers or []))
            odds_urls = await self._resolve_odds_urls(parser, url, odds_filter.odds, timeout)
            pages = await self.fetcher.fetch_pages(odds_urls, timeout=timeout)
            odds_results: list[OddsResult] = []
            for odds_key, odds_url in odds_urls.items():
                html = pages.get(odds_key, "")
                if not html:
                    odds_results.append(OddsResult(url=odds_url, odd_type=odds_key, data=None, error="Empty page content"))
                    continue
                parsed_odds = parser.parse_odds(odds_url, html, odds_key, odds_filter)
                odds_results.append(
                    OddsResult(
                        url=odds_url,
                        odd_type=odds_key,
                        data=None if parsed_odds.error else parsed_odds.data,
                        error=parsed_odds.error,
                    )
                )
            return JsonFormatter._convert_to_serializable(FetchOddsResponse(event_url=url, odds=odds_results))

        if command == "league":
            league_parser = get_league_parser(resolved_sport)
            matches: dict[str, LeagueMatch] = {}
            errors: list[str] = []
            for section in LEAGUE_SECTIONS:
                section_url = FlashscoreUrlBuilder.build_league_url(resolved_sport, url, section)
                try:
                    html = await self.fetcher.fetch_page(
                        section_url,
                        wait_for_selector=league_parser.match_selector,
                        load_more_selector=league_parser.load_more_selector,
                        timeout=timeout,
                    )
                except Exception as exc:
                    logger.warning("Failed to fetch league section %s: %s", section_url, exc)
                    errors.append(section_url)
                    continue
                for match in league_parser.parse(html):
                    matches.setdefault(match.event_url, match)
            if len(errors) == len(LEAGUE_SECTIONS):
                return {"error": f"Failed to fetch league pages for {url}", "url": errors[0]}
            return JsonFormatter._convert_to_serializable({"league_url": url, "matches": list(matches.values())})

        raise ValueError(f"Unsupported scrape command: {command}")

    async def _resolve_odds_urls(
        self, parser: BaseParser, event_url: str, requested_odds: list[str], timeout: int
    ) -> dict[str, str]:
        try:
            all_odds = list(get_odds_enum(parser.sport_type))
            filtered = [o for o in all_odds if o.value in set(requested_odds)] if requested_odds else all_odds
            return {o.value: FlashscoreUrlBuilder.build_odds_url(event_url, o.value.lower()) for o in filtered}
        except ValueError:
            if requested_odds:
                return {ot: FlashscoreUrlBuilder.build_odds_url(event_url, ot) for ot in requested_odds}
            landing_url = FlashscoreUrlBuilder.build_odds_url(event_url, "")
            html = await self.fetcher.fetch_page(landing_url, timeout=timeout)
            discovered = parser.discover_odds_types(html)
            return {ot: FlashscoreUrlBuilder.build_odds_url(event_url, ot) for ot in discovered}
