from __future__ import annotations

import asyncio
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
from modules import ModuleKind, ModuleRegistry, ParseContext, SubprocessSportModule, TargetType
from parsers.base_odds_parser import OddsFetchTarget, resolve_odds_targets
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
        return sport if sport is not None else detect_sport_from_url(url, registry=self.registry)

    @staticmethod
    async def _run_module_parse(module: Any, html: str, context: ParseContext) -> Any:
        if isinstance(module, SubprocessSportModule):
            return await asyncio.to_thread(module.parse_html, html, context)
        return await asyncio.to_thread(module.parse, BeautifulSoup(html, "html.parser"), context)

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
                parsed = await self._run_module_parse(
                    module,
                    html,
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
        parsed = await self._run_module_parse(
            module,
            html,
            ParseContext(sport=resolved_sport, url=fetch_url, params=ctx_params),
        )
        return JsonFormatter._convert_to_serializable(
            {"sport": resolved_sport, "module_id": module_id, "url": fetch_url, "data": parsed}
        )

    async def _fetch_event_page(self, parser: BaseParser, url: str, timeout: int) -> tuple[str, str]:
        fetch_url = url
        wait_sel: str | None = None
        load_more_sel: str | None = None
        if type(parser) is BaseParser:
            custom_event = self.registry.get_by_kind(parser.sport_type, ModuleKind.EVENT)
            if custom_event is not None:
                if custom_event.url_path:
                    fetch_url = FlashscoreUrlBuilder.build_event_info_url(url, custom_event.url_path)
                wait_sel = custom_event.wait_for_selector
                load_more_sel = custom_event.load_more_selector
        html = await self.fetcher.fetch_page(
            fetch_url,
            wait_for_selector=wait_sel,
            load_more_selector=load_more_sel,
            timeout=timeout,
        )
        return fetch_url, html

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
        parser = BaseParser.create(resolved_sport, registry=self.registry)

        if command == "event":
            fetch_url, html = await self._fetch_event_page(parser, url, timeout)
            event = await asyncio.to_thread(parser.parse_event, fetch_url, html)
            result: Any = {"event_url": url, **event} if "error" not in event else event
            return JsonFormatter._convert_to_serializable(result)

        if command == "event_with_stats":
            stats_parser = get_stats_parser(resolved_sport, registry=self.registry)
            fetch_url, event_html = await self._fetch_event_page(parser, url, timeout)
            event = await asyncio.to_thread(parser.parse_event, fetch_url, event_html)
            if "error" not in event:
                stats_url = FlashscoreUrlBuilder.build_event_info_url(url, stats_parser.url_path)
                try:
                    stats_html = await self.fetcher.fetch_page(
                        stats_url, wait_for_selector=stats_parser.wait_for_selector, timeout=timeout
                    )
                except Exception as exc:
                    raise ValueError(f"No stats available for {url}") from exc
                stats_data = await asyncio.to_thread(stats_parser.parse, stats_html, stats_url)
                event = {"event_url": url, **event, "stats": stats_data}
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
            parsed_info: dict[str, Any] = {}
            for info_type in available_types:
                label = info_type.tab_label
                parsed_info[label] = await asyncio.to_thread(
                    parser.parse_event_info, typed_urls[label], pages.get(label, ""), label
                )
            return JsonFormatter._convert_to_serializable({"event_url": url, **parsed_info})

        if command == "odds":
            odds_filter = OddsFilter(odds=list(odds_types or []), bookmakers=list(bookmakers or []))
            odds_targets = await self._resolve_odds_targets(parser, url, odds_filter.odds, timeout)
            odds_urls = {key: target.url for key, target in odds_targets.items()}
            wait_selectors = {key: target.wait_for_selector for key, target in odds_targets.items()}
            pages = await self.fetcher.fetch_pages(odds_urls, wait_selectors, timeout=timeout)
            odds_results: list[OddsResult] = []
            for odds_key, target in odds_targets.items():
                html = pages.get(odds_key, "")
                if not html:
                    odds_results.append(OddsResult(url=target.url, odd_type=odds_key, data=None, error="Empty page content"))
                    continue
                parsed_odds = await asyncio.to_thread(parser.parse_odds, target.url, html, odds_key, odds_filter)
                odds_results.append(
                    OddsResult(
                        url=target.url,
                        odd_type=odds_key,
                        data=None if parsed_odds.error else parsed_odds.data,
                        error=parsed_odds.error,
                    )
                )
            return JsonFormatter._convert_to_serializable(FetchOddsResponse(event_url=url, odds=odds_results))

        if command == "league":
            league_parser = get_league_parser(resolved_sport, registry=self.registry)
            sections = getattr(league_parser, "sections", LEAGUE_SECTIONS) or LEAGUE_SECTIONS
            matches: dict[str, LeagueMatch] = {}
            errors: list[str] = []
            for section in sections:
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
                parsed_matches = await asyncio.to_thread(league_parser.parse, html, section_url)
                for match in parsed_matches:
                    matches.setdefault(match.event_url, match)
            if len(errors) == len(sections):
                return {"error": f"Failed to fetch league pages for {url}", "url": errors[0]}
            return JsonFormatter._convert_to_serializable({"league_url": url, "matches": list(matches.values())})

        raise ValueError(f"Unsupported scrape command: {command}")

    async def _resolve_odds_targets(
        self, parser: BaseParser, event_url: str, requested_odds: list[str], timeout: int
    ) -> dict[str, OddsFetchTarget]:
        discovered: list[str] | None = None
        if not requested_odds:
            try:
                get_odds_enum(parser.sport_type)
            except ValueError:
                landing_url = FlashscoreUrlBuilder.build_odds_url(event_url, "")
                html = await self.fetcher.fetch_page(landing_url, timeout=timeout)
                discovered = parser.discover_odds_types(html)
        return resolve_odds_targets(
            parser.sport_type,
            event_url,
            requested_odds,
            registry=self.registry,
            discovered_types=discovered,
        )

    async def _resolve_odds_urls(
        self, parser: BaseParser, event_url: str, requested_odds: list[str], timeout: int
    ) -> dict[str, str]:
        targets = await self._resolve_odds_targets(parser, event_url, requested_odds, timeout)
        return {key: target.url for key, target in targets.items()}
