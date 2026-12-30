from typing import Any

from models.fetch_odds_response import FetchOddsResponse
from models.odds_filter import OddsFilter
from scraper.scraper_factory import ScraperFactory
from utils.detect_sport import detect_sport_from_url


def _resolve_sport(event_url: str, sport: str | None, *, registry: Any = None) -> str:
    if sport is not None:
        return sport
    return detect_sport_from_url(event_url, registry=registry)


def scrape_odds(
    event_url: str,
    sport: str | None = None,
    engine: str = "playwright",
    timeout: int = 10,
    odds_filter: OddsFilter | None = None,
) -> FetchOddsResponse:
    sport = _resolve_sport(event_url, sport)
    with ScraperFactory.create_scraper(engine_type=engine, sport_type=sport, timeout=timeout) as scraper:
        scraper.event_url = event_url
        return scraper.fetch_and_parse_odds(odds_filter=odds_filter)


def scrape_event(
    event_url: str,
    sport: str | None = None,
    engine: str = "playwright",
    timeout: int = 10,
    with_stats: bool = False,
) -> dict[str, Any]:
    sport = _resolve_sport(event_url, sport)
    with ScraperFactory.create_scraper(engine_type=engine, sport_type=sport, timeout=timeout) as scraper:
        scraper.event_url = event_url
        if with_stats:
            return scraper.fetch_and_parse_event_with_stats()
        return scraper.fetch_and_parse_event()


def scrape_event_info(
    event_url: str,
    sport: str | None = None,
    engine: str = "playwright",
    timeout: int = 10,
) -> dict[str, Any]:
    sport = _resolve_sport(event_url, sport)
    with ScraperFactory.create_scraper(engine_type=engine, sport_type=sport, timeout=timeout) as scraper:
        scraper.event_url = event_url
        return scraper.fetch_and_parse_event_info()


def scrape_league(
    league_url: str,
    sport: str | None = None,
    engine: str = "playwright",
    timeout: int = 10,
) -> dict[str, Any]:
    sport = _resolve_sport(league_url, sport)
    with ScraperFactory.create_scraper(engine_type=engine, sport_type=sport, timeout=timeout) as scraper:
        return scraper.fetch_and_parse_league(league_url)


def scrape_module(
    url: str,
    module_id: str,
    sport: str | None = None,
    engine: str = "playwright",
    timeout: int = 10,
    params: dict[str, Any] | None = None,
    modules_dir: str | None = None,
) -> dict[str, Any]:
    from modules import get_registry

    registry = get_registry(modules_dir)
    resolved_sport = _resolve_sport(url, sport, registry=registry)
    with ScraperFactory.create_scraper(
        engine_type=engine, sport_type=resolved_sport, timeout=timeout, registry=registry
    ) as scraper:
        return scraper.fetch_and_parse_module(module_id=module_id, url=url, params=params, registry=registry)


def list_modules(sport: str | None = None, modules_dir: str | None = None) -> list[dict[str, Any]]:
    from modules import get_registry

    registry = get_registry(modules_dir)
    return [meta.to_dict() for meta in registry.list_modules(sport=sport)]
