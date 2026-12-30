import argparse
import logging

from models.odds_filter import OddsFilter
from modules import get_registry
from scraper.scraper_factory import ScraperFactory
from utils.detect_sport import detect_sport_from_url
from utils.json_formatter import JsonFormatter


def scrape_cmd(event_url: str, sport: str | None, engine: str, timeout: int, fetch_func, *, registry=None) -> None:
    """Common function for scraping commands with error handling"""
    if sport is None:
        try:
            sport = detect_sport_from_url(event_url, registry=registry)
        except ValueError as e:
            print(JsonFormatter.to_json({"error": str(e), "url": event_url}))
            return

    with ScraperFactory.create_scraper(engine_type=engine, sport_type=sport, timeout=timeout, registry=registry) as scraper:
        scraper.event_url = event_url
        data = fetch_func(scraper)
        print(JsonFormatter.to_json(data))


def scrape_odds_cmd(event_url: str, sport: str | None = None, engine: str = "curl", timeout: int = 10, odds_filter: OddsFilter | None = None) -> None:
    """CLI interface for scraping odds"""
    scrape_cmd(event_url, sport, engine, timeout, lambda scraper: scraper.fetch_and_parse_odds(odds_filter=odds_filter))


def scrape_event_cmd(event_url: str, sport: str | None = None, engine: str = "curl", timeout: int = 10, with_stats: bool = False) -> None:
    """CLI interface for scraping event information"""
    fetch_func = (lambda scraper: scraper.fetch_and_parse_event_with_stats()) if with_stats else (lambda scraper: scraper.fetch_and_parse_event())
    try:
        scrape_cmd(event_url, sport, engine, timeout, fetch_func)
    except ValueError as e:
        print(JsonFormatter.to_json({"error": str(e), "url": event_url}))


def scrape_event_info_cmd(event_url: str, sport: str | None = None, engine: str = "curl", timeout: int = 10) -> None:
    """CLI interface for scraping context information"""
    scrape_cmd(event_url, sport, engine, timeout, lambda scraper: scraper.fetch_and_parse_event_info())


def scrape_league_cmd(league_url: str, sport: str | None = None, engine: str = "curl", timeout: int = 10) -> None:
    """CLI interface for scraping finished and upcoming matches of a league"""
    try:
        scrape_cmd(league_url, sport, engine, timeout, lambda scraper: scraper.fetch_and_parse_league(league_url))
    except ValueError as e:
        print(JsonFormatter.to_json({"error": str(e), "url": league_url}))


def list_modules_cmd(sport: str | None = None, modules_dir: str | None = None) -> None:
    """CLI interface for listing registered sport modules."""
    registry = get_registry(modules_dir)
    print(
        JsonFormatter.to_json(
            {
                "sports": registry.list_sports(),
                "modules": [meta.to_dict() for meta in registry.list_modules(sport=sport)],
            }
        )
    )


def run_module_cmd(
    url: str,
    module_id: str,
    sport: str | None = None,
    engine: str = "playwright",
    timeout: int = 10,
    modules_dir: str | None = None,
) -> None:
    """CLI interface for running any built-in or custom sport module."""
    registry = get_registry(modules_dir)
    try:
        scrape_cmd(
            url,
            sport,
            engine,
            timeout,
            lambda scraper: scraper.fetch_and_parse_module(module_id, url, registry=registry),
            registry=registry,
        )
    except (KeyError, ValueError, RuntimeError) as e:
        print(JsonFormatter.to_json({"error": str(e), "url": url, "module_id": module_id}))


def run_mcp_cmd(
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 8000,
    modules_dir: str | None = None,
) -> None:
    """CLI interface for starting the FlashscoreScraper MCP server."""
    from mcp_server.server import run_server

    run_server(transport=transport, host=host, port=port, modules_dir=modules_dir)


def add_common_arguments(parser: argparse.ArgumentParser) -> None:
    """Add common arguments to a subparser"""
    parser.add_argument("url", help="URL Flashscore")
    parser.add_argument("--sport", default=None, help="Sport type (football, tennis). If not provided, detected from URL")
    parser.add_argument("--engine", default="playwright", help="Engine type (default: playwright)")
    parser.add_argument("--timeout", type=int, default=10, help="Timeout in seconds")


def main() -> None:
    parser = argparse.ArgumentParser(description="Flashscore Scraper")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    odds_parser = subparsers.add_parser("odds", help="Scrap odds")
    odds_parser.add_argument(
        "--odds",
        nargs="*",
        default=[],
        help="Specific odds types to scrape (e.g. '1x2-odds', 'over-under'). If not provided, all available odds types will be scraped",
    )
    odds_parser.add_argument(
        "--bookmakers", nargs="*", default=[], help="Bookmaker IDs to include (e.g. '2 16 17'). If not provided, all bookmakers are included"
    )
    add_common_arguments(odds_parser)

    event_parser = subparsers.add_parser("event", help="Scrap event information")
    event_parser.add_argument("--with-stats", action="store_true", help="Include match statistics in the 'stats' field (supported sports only)")
    add_common_arguments(event_parser)

    event_info_parser = subparsers.add_parser("event-info", help="Scrap context information")
    add_common_arguments(event_info_parser)

    league_parser = subparsers.add_parser("league", help="List finished and upcoming matches of a league")
    add_common_arguments(league_parser)

    module_parser = subparsers.add_parser("module", help="List or run registered sport modules")
    module_sub = module_parser.add_subparsers(dest="module_command", help="Module actions")

    module_list = module_sub.add_parser("list", help="List available sports and modules")
    module_list.add_argument("--sport", default=None, help="Filter by sport slug")
    module_list.add_argument("--modules-dir", default=None, help="Custom modules directory")

    module_run = module_sub.add_parser("run", help="Run a built-in or custom sport module")
    module_run.add_argument("module_id", help="Module identifier to execute")
    add_common_arguments(module_run)
    module_run.add_argument("--modules-dir", default=None, help="Custom modules directory")

    mcp_parser = subparsers.add_parser("mcp", help="Run the FlashscoreScraper MCP server")
    mcp_parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    mcp_parser.add_argument("--host", default="127.0.0.1", help="Bind host for streamable-http transport")
    mcp_parser.add_argument("--port", type=int, default=8000, help="Bind port for streamable-http transport")
    mcp_parser.add_argument("--modules-dir", default=None, help="Custom modules directory")

    args = parser.parse_args()

    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(level=log_level, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", handlers=[logging.StreamHandler()])

    if args.command == "module":
        if args.module_command == "list":
            list_modules_cmd(args.sport, args.modules_dir)
        elif args.module_command == "run":
            run_module_cmd(args.url, args.module_id, args.sport, args.engine, args.timeout, args.modules_dir)
        else:
            module_parser.print_help()
        return

    command_dispatch = {
        "odds": lambda: scrape_odds_cmd(args.url, args.sport, args.engine, args.timeout, OddsFilter(odds=args.odds, bookmakers=args.bookmakers)),
        "event": lambda: scrape_event_cmd(args.url, args.sport, args.engine, args.timeout, args.with_stats),
        "event-info": lambda: scrape_event_info_cmd(args.url, args.sport, args.engine, args.timeout),
        "league": lambda: scrape_league_cmd(args.url, args.sport, args.engine, args.timeout),
        "mcp": lambda: run_mcp_cmd(args.transport, args.host, args.port, args.modules_dir),
    }

    if args.command in command_dispatch:
        command_dispatch[args.command]()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
