from typing import Any

from parsers.base_parser import BaseParser
from .scraper_service import ScraperService
from engines.engine_factory import create_engine


class ScraperFactory:
    @staticmethod
    def create_scraper(
        engine_type: str = "playwright",
        sport_type: str | None = None,
        timeout: int = 10,
        *,
        registry: Any = None,
    ) -> ScraperService:
        if sport_type is None:
            raise ValueError("sport_type is required")

        engine = create_engine(engine_type, timeout)
        parser = BaseParser.create(sport_type, registry=registry)

        return ScraperService(engine, parser, registry=registry)
