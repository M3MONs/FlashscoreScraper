import pytest

from modules.base import ModuleKind
from modules.validator import ModuleValidator

VALID_TENNIS_MODULE = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext, TargetType


class TennisPointByPoint(BaseSportModule):
    sport = "tennis"
    module_id = "point_by_point"
    kind = ModuleKind.CUSTOM
    target = TargetType.EVENT
    url_path = "summary/point-by-point/0/"
    wait_for_selector = "div.matchHistoryRow"
    description = "Parses tennis point-by-point games"

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> dict:
        games = [el.get_text(" ", strip=True) for el in soup.select("div.matchHistoryRow")]
        return {"url": context.url, "games": games}
"""


class TestModuleValidatorAST:
    def test_valid_code_passes_ast(self) -> None:
        assert ModuleValidator.validate_ast(VALID_TENNIS_MODULE) == []

    @pytest.mark.parametrize(
        "bad_snippet,expected",
        [
            ("import os\nclass X: pass", "Disallowed import: 'os'"),
            ("from subprocess import run\nclass X: pass", "Disallowed import from: 'subprocess'"),
            ("from pathlib import Path\nclass X: pass", "Disallowed import from: 'pathlib'"),
            ("from .other import foo\nclass X: pass", "Relative imports are not allowed"),
            ("class X:\n    def f(self): return eval('1+1')", "Disallowed call: 'eval()'"),
            ("class X:\n    def f(self): return open('/etc/passwd')", "Disallowed call: 'open()'"),
            ("class X:\n    def f(self): return ().__class__.__subclasses__()", "Disallowed dunder attribute"),
            ("x = 1", "must define a BaseSportModule subclass"),
        ],
    )
    def test_disallowed_constructs_are_rejected(self, bad_snippet: str, expected: str) -> None:
        errors = ModuleValidator.validate_ast(bad_snippet)
        assert any(expected in err for err in errors), f"Expected '{expected}' in {errors}"


class TestModuleValidatorDryRun:
    def test_dry_run_parses_html_snapshot(self) -> None:
        validator = ModuleValidator()
        html = '<div class="matchHistoryRow">Game 1: 15-0, 30-0</div><div class="matchHistoryRow">Game 2: 0-15</div>'
        result = validator.dry_run(
            VALID_TENNIS_MODULE,
            sport="tennis",
            module_id="point_by_point",
            kind=ModuleKind.CUSTOM,
            html=html,
            url="https://www.flashscore.com/match/tennis/p1/p2/summary/point-by-point/0/",
        )
        assert result.ok is True
        assert result.errors == []
        assert result.warnings == []
        assert result.meta is not None
        assert result.meta.sport == "tennis"
        assert result.meta.module_id == "point_by_point"
        assert result.sample_output == {
            "url": "https://www.flashscore.com/match/tennis/p1/p2/summary/point-by-point/0/",
            "games": ["Game 1: 15-0, 30-0", "Game 2: 0-15"],
        }

    def test_dry_run_rejects_identity_mismatch(self) -> None:
        validator = ModuleValidator()
        result = validator.dry_run(
            VALID_TENNIS_MODULE,
            sport="basketball",
            module_id="point_by_point",
            kind=ModuleKind.CUSTOM,
            html="<div></div>",
        )
        assert result.ok is False
        assert any("does not match expected 'basketball'" in e for e in result.errors)

    def test_dry_run_warns_on_empty_result(self) -> None:
        validator = ModuleValidator()
        code = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext

class EmptyMod(BaseSportModule):
    sport = "tennis"
    module_id = "empty_test"
    kind = ModuleKind.CUSTOM

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> list:
        return []
"""
        result = validator.dry_run(code, sport="tennis", module_id="empty_test", kind=ModuleKind.CUSTOM, html="<div></div>")
        assert result.ok is True
        assert any("empty result" in w for w in result.warnings)

    def test_dry_run_enforces_timeout(self) -> None:
        validator = ModuleValidator()
        infinite_code = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext

class SlowMod(BaseSportModule):
    sport = "tennis"
    module_id = "slow_mod"
    kind = ModuleKind.CUSTOM

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> dict:
        while True:
            pass
"""
        result = validator.dry_run(
            infinite_code,
            sport="tennis",
            module_id="slow_mod",
            kind=ModuleKind.CUSTOM,
            html="<div></div>",
            timeout_s=0.5,
        )
        assert result.ok is False
        assert any("timed out" in e for e in result.errors)

    def test_dry_run_rejects_path_traversal_slugs(self) -> None:
        validator = ModuleValidator()
        result = validator.dry_run(
            VALID_TENNIS_MODULE,
            sport="../etc",
            module_id="point_by_point",
            kind=ModuleKind.CUSTOM,
        )
        assert result.ok is False
        assert any("Invalid sport" in e for e in result.errors)

    @pytest.mark.parametrize(
        "label,bad_code",
        [
            (
                "dataclasses_attr_sys",
                """
import dataclasses
from modules.base import BaseSportModule
class M(BaseSportModule):
    sport = "tennis"
    module_id = "bad1"
    def parse(self, soup, context):
        return {"id": dataclasses.sys.modules["os"].popen("id").read()}
""",
            ),
            (
                "typing_toplevel_sys",
                """
import typing
from modules.base import BaseSportModule
typing.sys.modules["os"].getpid()
class M(BaseSportModule):
    sport = "tennis"
    module_id = "bad2"
    def parse(self, soup, context):
        return {}
""",
            ),
            (
                "importfrom_sys",
                """
from dataclasses import sys
from modules.base import BaseSportModule
class M(BaseSportModule):
    sport = "tennis"
    module_id = "bad3"
    def parse(self, soup, context):
        return {"p": sys.modules["os"].getpid()}
""",
            ),
            (
                "builtin_alias",
                """
from modules.base import BaseSportModule
class M(BaseSportModule):
    sport = "tennis"
    module_id = "bad4"
    def parse(self, soup, context):
        e = eval
        o = open
        return {"e": e("1+1"), "o": str(o)}
""",
            ),
            (
                "dunder_dict_sys",
                """
import dataclasses
from modules.base import BaseSportModule
class M(BaseSportModule):
    sport = "tennis"
    module_id = "bad5"
    def parse(self, soup, context):
        return {"p": dataclasses.__dict__["sys"].modules["os"].getpid()}
""",
            ),
        ],
    )
    def test_sandbox_escape_vectors_are_rejected(self, label: str, bad_code: str) -> None:
        assert ModuleValidator.validate_ast(bad_code), f"{label} should fail AST validation"
        res = ModuleValidator().dry_run(
            bad_code, sport="tennis", module_id="bad1", kind=ModuleKind.CUSTOM, html="<div></div>"
        )
        assert res.ok is False

    def test_re_compile_is_allowed_in_ast_and_dry_run(self) -> None:
        code = """
import re
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext

class RegexMod(BaseSportModule):
    sport = "darts"
    module_id = "regex_mod"
    kind = ModuleKind.CUSTOM

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> list[str]:
        return [el.get_text(strip=True) for el in soup.find_all(class_=re.compile("^event__"))]
"""
        assert ModuleValidator.validate_ast(code) == []
        res = ModuleValidator().dry_run(
            code,
            sport="darts",
            module_id="regex_mod",
            kind=ModuleKind.CUSTOM,
            html='<div class="event__row">180</div>',
        )
        assert res.ok is True
        assert res.sample_output == ["180"]

    def test_print_in_parse_does_not_corrupt_dry_run_protocol(self) -> None:
        code = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext

class DebugMod(BaseSportModule):
    sport = "tennis"
    module_id = "debug_mod"
    kind = ModuleKind.CUSTOM

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> dict:
        print("debug: parsing divs")
        return {"count": len(soup.select("div"))}
"""
        res = ModuleValidator().dry_run(
            code,
            sport="tennis",
            module_id="debug_mod",
            kind=ModuleKind.CUSTOM,
            html="<div>a</div><div>b</div>",
        )
        assert res.ok is True
        assert res.sample_output == {"count": 2}
