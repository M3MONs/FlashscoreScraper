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
def isolated_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FLASHSCORE_MODULES_DIR", str(tmp_path / "sport_modules"))
    reset_registry()
    reg = get_registry()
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

    def test_malformed_meta_version_null_is_quarantined(self, tmp_path: Path) -> None:
        mod_dir = tmp_path / "q_null" / "darts" / "bad"
        mod_dir.mkdir(parents=True)
        (mod_dir / "module.py").write_text("x(\n", encoding="utf-8")
        (mod_dir / "meta.json").write_text('{"kind":"custom","version":null}', encoding="utf-8")

        reg = ModuleRegistry(store=ModuleStore(tmp_path / "q_null"))
        meta = reg.get_meta("darts", "bad")
        assert meta.status == "error"
        assert meta.version == 1

    def test_overwrite_false_enforced_across_registries_and_concurrent_threads(self, tmp_path: Path) -> None:
        import threading

        code_tmpl = """
from modules.base import BaseSportModule, ModuleKind
class M(BaseSportModule):
    sport = "darts"
    module_id = "x"
    kind = ModuleKind.CUSTOM
    def parse(self, soup, context):
        return {{"author": "{author}"}}
"""
        shared_dir = tmp_path / "shared_mods"
        reg_a = ModuleRegistry(store=ModuleStore(shared_dir))
        reg_b = ModuleRegistry(store=ModuleStore(shared_dir))
        _, v_a = reg_a.save_custom(
            sport="darts", module_id="x", kind=ModuleKind.CUSTOM, code=code_tmpl.format(author="A"), description="A"
        )
        assert v_a.ok is True
        with pytest.raises(FileExistsError):
            reg_b.save_custom(
                sport="darts",
                module_id="x",
                kind=ModuleKind.CUSTOM,
                code=code_tmpl.format(author="B"),
                description="B",
                overwrite=False,
            )
        assert ModuleStore(shared_dir).read_meta("darts", "x")["description"] == "A"

        race_dir = tmp_path / "race_mods"
        reg_race = ModuleRegistry(store=ModuleStore(race_dir))
        barrier = threading.Barrier(2)
        outcomes: list[tuple[str, str | int]] = []

        def worker(author: str) -> None:
            barrier.wait()
            try:
                meta, _ = reg_race.save_custom(
                    sport="darts",
                    module_id="x",
                    kind=ModuleKind.CUSTOM,
                    code=code_tmpl.format(author=author),
                    description=author,
                    overwrite=False,
                )
                outcomes.append(("saved", meta.version))
            except FileExistsError:
                outcomes.append(("raised", "FileExistsError"))

        t1 = threading.Thread(target=worker, args=("w1",))
        t2 = threading.Thread(target=worker, args=("w2",))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert sorted(outcomes) == [("raised", "FileExistsError"), ("saved", 1)]

    def test_get_registry_with_explicit_dir_does_not_hijack_default(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from flashscorescraper import list_modules

        d1 = tmp_path / "default_dir"
        d2 = tmp_path / "other_dir"
        monkeypatch.setenv("FLASHSCORE_MODULES_DIR", str(d1))
        reset_registry()
        assert get_registry().store.root_dir == d1.resolve()
        list_modules(modules_dir=str(d2))
        assert get_registry().store.root_dir == d1.resolve()

    def test_detect_sport_from_url_rejects_non_flashscore_legacy_and_substring_hijacks(
        self, isolated_registry: ModuleRegistry
    ) -> None:
        for sport_slug in ("hockey", "f1"):
            isolated_registry.save_custom(
                sport=sport_slug,
                module_id="m",
                kind=ModuleKind.CUSTOM,
                description=sport_slug,
                code=f'from modules.base import BaseSportModule\nclass M(BaseSportModule):\n    sport="{sport_slug}"; module_id="m"\n    def parse(self, s, c): return {{}}\n',
            )

        assert (
            detect_sport_from_url(
                "https://www.flashscore.com/field-hockey/world/olympic-games/results/", registry=isolated_registry
            )
            == "field-hockey"
        )
        for bad_url in (
            "https://example.com/unknown/page",
            "https://example.com/af1b",
            "https://www.flashscore.com/match/abc12345/summary/",
            "https://www.flashscore.com/match/xY9zAb12/odds/1x2-odds/",
            "https://www.flashscore.com/match/xF1yz123/",
        ):
            with pytest.raises(ValueError):
                detect_sport_from_url(bad_url, registry=isolated_registry)

    def test_custom_dispatch_football_event_info_odds_event_league_stats_and_injected_registry(
        self, tmp_path: Path
    ) -> None:
        import asyncio
        from mcp_server.runner import AsyncScraperRunner

        class TrackFetcher:
            def __init__(self, pages: dict[str, str]) -> None:
                self.pages = pages
                self.calls: list[tuple[str, str | None]] = []

            async def fetch_page(
                self, url: str, wait_for_selector: str | None = None, load_more_selector: str | None = None, timeout: int = 15
            ) -> str:
                self.calls.append((url, wait_for_selector))
                return self.pages.get(url, "")

            async def fetch_pages(
                self, urls: dict[str, str], wait_for_selectors: dict[str, str | None] | None = None, timeout: int = 15
            ) -> dict[str, str]:
                return {k: await self.fetch_page(u, (wait_for_selectors or {}).get(k)) for k, u in urls.items()}

            async def close(self) -> None:
                pass

        # Use a separate registry NOT bound to FLASHSCORE_MODULES_DIR to verify AsyncScraperRunner uses self.registry
        reg = ModuleRegistry(store=ModuleStore(tmp_path / "injected_only"))
        reg.save_custom(
            sport="football",
            module_id="corners",
            kind=ModuleKind.ODDS,
            description="corners",
            code="""
from modules.base import BaseSportModule, ModuleKind
class M(BaseSportModule):
    sport = "football"; module_id = "corners"; kind = ModuleKind.ODDS
    def parse(self, soup, ctx):
        return [{"bookmaker_id": 16, "bookmaker_name": "bet365", "bookmaker_link": None, "odds_values": [{"value": "9.5", "type": "Over", "odds": "1.90"}]}]
""",
        )
        reg.save_custom(
            sport="football",
            module_id="h2h",
            kind=ModuleKind.EVENT_INFO,
            description="h2h",
            code="""
from modules.base import BaseSportModule, ModuleKind
class M(BaseSportModule):
    sport = "football"; module_id = "h2h"; kind = ModuleKind.EVENT_INFO; url_path = "h2h/overall/"
    def parse(self, soup, ctx): return {"matches": ["A 2-1 B"]}
""",
        )
        reg.save_custom(
            sport="tennis",
            module_id="point-by-point",
            kind=ModuleKind.EVENT_INFO,
            description="pbp",
            code="""
from modules.base import BaseSportModule, ModuleKind
class M(BaseSportModule):
    sport = "tennis"; module_id = "point-by-point"; kind = ModuleKind.EVENT_INFO
    url_path = "summary/point-by-point/0/"; wait_for_selector = "div.pbp"
    def parse(self, soup, ctx): return {"custom_parsed": True}
""",
        )
        reg.save_custom(
            sport="tennis",
            module_id="home-away",
            kind=ModuleKind.ODDS,
            description="ha",
            code="""
from modules.base import BaseSportModule, ModuleKind
class M(BaseSportModule):
    sport = "tennis"; module_id = "home-away"; kind = ModuleKind.ODDS
    url_path = "odds/home-away/full-time/"; wait_for_selector = "div.customOdds"
    def parse(self, soup, ctx):
        return [{"bookmaker_id": 16, "bookmaker_name": "CUSTOM", "bookmaker_link": None, "odds_values": [{"value": "1", "type": "1", "odds": "1.5"}]}]
""",
        )
        reg.save_custom(
            sport="tennis",
            module_id="event",
            kind=ModuleKind.EVENT,
            description="ev",
            code="""
from modules.base import BaseSportModule, ModuleKind, TargetType
class M(BaseSportModule):
    sport = "tennis"; module_id = "event"; kind = ModuleKind.EVENT; target = TargetType.EVENT
    url_path = "summary/"; wait_for_selector = "div.tennisHeader"
    def parse(self, soup, ctx):
        el = soup.select_one("div.tennisHeader")
        return {"header": el.get_text(strip=True) if el else None, "ctx_url": ctx.url}
""",
        )
        reg.save_custom(
            sport="tennis",
            module_id="league",
            kind=ModuleKind.LEAGUE,
            description="lg",
            code="""
from modules.base import BaseSportModule, ModuleKind, TargetType
class M(BaseSportModule):
    sport = "tennis"; module_id = "league"; kind = ModuleKind.LEAGUE; target = TargetType.LEAGUE
    sections = ("results",); wait_for_selector = "div.m"
    def parse(self, soup, ctx):
        return [{"event_url": f"{ctx.url}#m1", "status": "finished", "round": "R1", "date": "2026-07-01", "home": "A", "away": "B", "score_home": 2, "score_away": 0}]
""",
        )
        reg.save_custom(
            sport="tennis",
            module_id="stats",
            kind=ModuleKind.STATS,
            description="st",
            code="""
from modules.base import BaseSportModule, ModuleKind, TargetType
class M(BaseSportModule):
    sport = "tennis"; module_id = "stats"; kind = ModuleKind.STATS; target = TargetType.EVENT
    url_path = "summary/stats/0/"
    def parse(self, soup, ctx):
        return {"source_url": ctx.url, "Service": [{"category": "Aces", "home": "10", "away": "5"}]}
""",
        )

        fb = "https://www.flashscore.com/match/football/a/b/"
        tn = "https://www.flashscore.com/match/tennis/a/b/"
        lg = "https://www.flashscore.com/tennis/atp/wimbledon/"
        fetcher = TrackFetcher({
            fb: '<div data-testid="wcl-tabs"><a href="/match/football/a/b/h2h/overall/" data-analytics-alias="h2h"><button data-testid="wcl-tab">H2H</button></a></div>',
            fb + "odds/corners": "<div></div>",
            fb + "h2h/overall/": "<div></div>",
            tn: '<div data-testid="wcl-tabs"><a href="/match/tennis/a/b/summary/point-by-point/0/" data-analytics-alias="point-by-point"><button data-testid="wcl-tab">Point by Point</button></a></div>',
            tn + "summary/": "<div class='tennisHeader'>Alcaraz vs Sinner</div>",
            tn + "summary/point-by-point/0/": "<div class='pbp'>game 1</div>",
            tn + "summary/stats/0/": "<div></div>",
            tn + "odds/": '<a href="/match/tennis/a/b/odds/home-away/full-time/">Home/Away</a>',
            tn + "odds/home-away/full-time": "<div class='customOdds'>1.5</div>",
            lg + "results/": "<div class='m'></div>",
            lg + "fixtures/": "<div class='m'></div>",
        })
        runner = AsyncScraperRunner(fetcher, reg)

        fb_odds = asyncio.run(runner.scrape(command="odds", url=fb, odds_types=["corners"], bookmakers=["16"]))
        assert fb_odds["odds"][0]["data"][0]["bookmaker_id"] == "16"

        fb_info = asyncio.run(runner.scrape(command="event_info", url=fb))
        assert fb_info["h2h"]["data"] == {"matches": ["A 2-1 B"]}

        fetcher.calls.clear()
        tn_info = asyncio.run(runner.scrape(command="event_info", url=tn))
        assert tn_info["point by point"]["data"] == {"custom_parsed": True}
        assert (tn + "summary/point-by-point/0/", "div.pbp") in fetcher.calls

        fetcher.calls.clear()
        tn_odds_auto = asyncio.run(runner.scrape(command="odds", url=tn))
        assert tn_odds_auto["odds"][0]["data"][0]["bookmaker_name"] == "CUSTOM"

        fetcher.calls.clear()
        tn_odds_exp = asyncio.run(runner.scrape(command="odds", url=tn, odds_types=["home-away"], bookmakers=["16"]))
        assert tn_odds_exp["odds"][0]["data"][0]["bookmaker_id"] == "16"
        assert (tn + "odds/home-away/full-time", "div.customOdds") in fetcher.calls

        fetcher.calls.clear()
        tn_ev = asyncio.run(runner.scrape(command="event_with_stats", url=tn))
        assert tn_ev["header"] == "Alcaraz vs Sinner"
        assert tn_ev["stats"]["source_url"] == tn + "summary/stats/0/"
        assert (tn + "summary/", "div.tennisHeader") in fetcher.calls

        fetcher.calls.clear()
        tn_lg = asyncio.run(runner.scrape(command="league", url=lg))
        assert [c[0] for c in fetcher.calls] == [lg + "results/"]
        assert tn_lg["matches"][0]["event_url"] == lg + "results/#m1"
