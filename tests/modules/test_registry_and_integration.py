from pathlib import Path

import pytest

from engines.base_engine import BaseEngine
from league import get_league_parser
from modules import ModuleKind, ModuleRegistry, ModuleStore, get_registry, reset_registry
from parsers.base_odds_parser import BaseOddsParser
from parsers.base_parser import BaseParser
from scraper.scraper_service import ScraperService
from stats import get_stats_parser
from utils.detect_sport import detect_sport_from_url

TENNIS_STATS_CODE = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext, TargetType


class TennisStatsModule(BaseSportModule):
    sport = "tennis"
    module_id = "stats"
    kind = ModuleKind.STATS
    target = TargetType.EVENT
    url_path = "summary/stats/0/"
    wait_for_selector = "div.statRow"
    description = "Tennis match statistics"

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> dict:
        rows = []
        for row in soup.select("div.statRow"):
            rows.append({
                "category": row.select_one(".cat").get_text(strip=True),
                "home": row.select_one(".home").get_text(strip=True),
                "away": row.select_one(".away").get_text(strip=True),
            })
        return {"Service": rows} if rows else {}
"""

TENNIS_LEAGUE_CODE = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext, TargetType


class TennisLeagueModule(BaseSportModule):
    sport = "tennis"
    module_id = "league"
    kind = ModuleKind.LEAGUE
    target = TargetType.LEAGUE
    wait_for_selector = "div.tennisMatch"
    description = "Tennis tournament matches"

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> list[dict]:
        matches = []
        for row in soup.select("div.tennisMatch"):
            matches.append({
                "event_url": row["data-url"],
                "status": row["data-status"],
                "round": "Final",
                "date": "10.07. 15:00",
                "home": row.select_one(".p1").get_text(strip=True),
                "away": row.select_one(".p2").get_text(strip=True),
                "score_home": 3,
                "score_away": 1,
            })
        return matches
"""

TENNIS_CUSTOM_CODE = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext, TargetType


class TennisPointByPoint(BaseSportModule):
    sport = "tennis"
    module_id = "point_by_point"
    kind = ModuleKind.CUSTOM
    target = TargetType.EVENT
    url_path = "summary/point-by-point/0/"
    wait_for_selector = "div.pbp"
    description = "Point by point history"

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> dict:
        return {"points": [el.get_text(strip=True) for el in soup.select("div.pbp")]}
"""

TENNIS_ODDS_CODE = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext, TargetType


class TennisHomeAwayOdds(BaseSportModule):
    sport = "tennis"
    module_id = "home-away"
    kind = ModuleKind.ODDS
    target = TargetType.EVENT
    url_path = "odds/home-away/"
    description = "Tennis home-away odds"

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> list[dict]:
        rows = []
        for row in soup.select("div.oddsRow"):
            rows.append({
                "bookmaker_id": row["data-bk"],
                "bookmaker_name": row["data-name"],
                "bookmaker_link": None,
                "odds_values": [
                    {"value": "1", "type": "1", "odds": row.select_one(".o1").get_text(strip=True)},
                    {"value": "2", "type": "2", "odds": row.select_one(".o2").get_text(strip=True)},
                ],
            })
        return rows
"""


class FakeEngine(BaseEngine):
    def __init__(self, pages: dict[str, str]) -> None:
        super().__init__()
        self.pages = pages

    def _get_page(self, url: str, wait_for_selector: str | None = None, load_more_selector: str | None = None) -> str:
        if url not in self.pages:
            raise TimeoutError(f"Page not found: {url}")
        return self.pages[url]

    def _get_pages(self, urls: dict[str, str], wait_for_selectors: dict[str, str | None] | None = None) -> dict[str, str]:
        return {k: self._get_page(u) for k, u in urls.items()}

    def _close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def isolated_registry(tmp_path: Path):
    reset_registry()
    reg = get_registry(tmp_path / "sport_modules")
    yield reg
    reset_registry()


class TestModuleRegistry:
    def test_builtin_football_modules_registered(self, isolated_registry: ModuleRegistry) -> None:
        football_mods = {m.module_id for m in isolated_registry.list_modules(sport="football")}
        assert {"event", "stats", "league", "standings", "draw", "1x2-odds", "over-under"}.issubset(football_mods)

    def test_builtin_modules_cannot_be_overwritten_or_deleted(self, isolated_registry: ModuleRegistry) -> None:
        with pytest.raises(ValueError, match="Cannot overwrite built-in"):
            isolated_registry.save_custom(
                sport="football",
                module_id="stats",
                kind=ModuleKind.STATS,
                code=TENNIS_STATS_CODE.replace("tennis", "football"),
                description="Attempt overwrite",
                overwrite=True,
            )
        with pytest.raises(ValueError, match="Cannot delete built-in"):
            isolated_registry.delete_custom("football", "stats")

    def test_save_update_delete_lifecycle_and_fixture(self, isolated_registry: ModuleRegistry) -> None:
        html = '<div class="pbp">15-0</div><div class="pbp">30-0</div>'
        meta, validation = isolated_registry.save_custom(
            sport="tennis",
            module_id="point_by_point",
            kind=ModuleKind.CUSTOM,
            code=TENNIS_CUSTOM_CODE,
            description="Initial version",
            html=html,
            sample_url="https://www.flashscore.com/match/tennis/a/b/",
        )
        assert validation.ok is True
        assert meta.version == 1
        assert "tennis" in isolated_registry.list_sports()
        assert isolated_registry.store.read_fixture("tennis", "point_by_point") == html

        with pytest.raises(FileExistsError):
            isolated_registry.save_custom(
                sport="tennis",
                module_id="point_by_point",
                kind=ModuleKind.CUSTOM,
                code=TENNIS_CUSTOM_CODE,
                description="Duplicate without overwrite",
            )

        meta_v2, validation_v2 = isolated_registry.save_custom(
            sport="tennis",
            module_id="point_by_point",
            kind=ModuleKind.CUSTOM,
            code=TENNIS_CUSTOM_CODE,
            description="Updated version",
            overwrite=True,
        )
        assert validation_v2.ok is True
        assert meta_v2.version == 2

        isolated_registry.delete_custom("tennis", "point_by_point")
        with pytest.raises(KeyError):
            isolated_registry.get("tennis", "point_by_point")

    def test_broken_module_on_disk_is_quarantined_without_crashing(self, tmp_path: Path) -> None:
        mod_dir = tmp_path / "quarantine" / "hockey" / "broken_mod"
        mod_dir.mkdir(parents=True)
        (mod_dir / "module.py").write_text("import os\nclass Broken: pass\n", encoding="utf-8")

        reg = ModuleRegistry(store=ModuleStore(tmp_path / "quarantine"))
        meta = reg.get_meta("hockey", "broken_mod")
        assert meta.status == "error"
        assert meta.error and "Disallowed import" in meta.error
        with pytest.raises(RuntimeError, match="quarantined"):
            reg.get("hockey", "broken_mod")


class TestScraperAndRegistryIntegration:
    def test_detect_sport_from_url_supports_new_sports(self, isolated_registry: ModuleRegistry) -> None:
        assert detect_sport_from_url("https://www.flashscore.com/match/tennis/alcaraz/sinner/?mid=123") == "tennis"
        assert detect_sport_from_url("https://www.flashscore.com/basketball/usa/nba/") == "basketball"

    def test_custom_stats_league_odds_and_custom_modules_integrate_with_scraper(
        self, isolated_registry: ModuleRegistry
    ) -> None:
        stats_html = '<div class="statRow"><span class="home">12</span><span class="cat">Aces</span><span class="away">8</span></div>'
        league_html = '<div class="tennisMatch" data-url="https://www.flashscore.com/match/tennis/a/b/" data-status="finished"><span class="p1">Alcaraz</span><span class="p2">Sinner</span></div>'
        pbp_html = '<div class="pbp">15-0</div><div class="pbp">30-15</div>'
        odds_html = '<div class="oddsRow" data-bk="16" data-name="bet365"><span class="o1">1.80</span><span class="o2">2.05</span></div>'

        for module_id, kind, code, html in [
            ("stats", ModuleKind.STATS, TENNIS_STATS_CODE, stats_html),
            ("league", ModuleKind.LEAGUE, TENNIS_LEAGUE_CODE, league_html),
            ("point_by_point", ModuleKind.CUSTOM, TENNIS_CUSTOM_CODE, pbp_html),
            ("home-away", ModuleKind.ODDS, TENNIS_ODDS_CODE, odds_html),
        ]:
            _, val = isolated_registry.save_custom(
                sport="tennis", module_id=module_id, kind=kind, code=code, description=module_id, html=html
            )
            assert val.ok is True, val.errors

        # stats registry fallback
        stats_parser = get_stats_parser("tennis")
        assert stats_parser.parse(stats_html) == {"Service": [{"category": "Aces", "home": "12", "away": "8"}]}

        # league registry fallback
        league_parser = get_league_parser("tennis")
        matches = league_parser.parse(league_html)
        assert len(matches) == 1
        assert matches[0].home == "Alcaraz"

        # odds parser fallback
        odds_parser = BaseOddsParser.create("tennis", "home-away")
        odds_rows = odds_parser.parse("https://www.flashscore.com/match/tennis/a/b/odds/home-away/", odds_html)
        assert len(odds_rows) == 1
        assert odds_rows[0].bookmaker_name == "bet365"

        # ScraperService.fetch_and_parse_module
        event_url = "https://www.flashscore.com/match/tennis/a/b/"
        pbp_url = "https://www.flashscore.com/match/tennis/a/b/summary/point-by-point/0/"
        engine = FakeEngine({pbp_url: pbp_html})
        service = ScraperService(engine, BaseParser.create("tennis"))
        result = service.fetch_and_parse_module("point_by_point", event_url, registry=isolated_registry)
        assert result["data"] == {"points": ["15-0", "30-15"]}
