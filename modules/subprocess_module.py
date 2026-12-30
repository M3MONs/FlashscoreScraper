"""Subprocess-isolated BaseSportModule proxy for safe execution of agent-authored custom modules."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from bs4 import BeautifulSoup

from modules.base import BaseSportModule, ModuleMeta, ParseContext

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PARSE_TIMEOUT_S = 10.0


class SubprocessSportModule(BaseSportModule):
    """Executes an agent-authored custom module inside the hardened subprocess runner."""

    def __init__(
        self,
        meta: ModuleMeta,
        module_path: Path,
        *,
        parse_timeout_s: float = DEFAULT_PARSE_TIMEOUT_S,
    ) -> None:
        self.meta = meta
        self.sport = meta.sport
        self.module_id = meta.module_id
        self.kind = meta.kind
        self.target = meta.target
        self.description = meta.description
        self.url_path = meta.url_path
        self.wait_for_selector = meta.wait_for_selector
        self.load_more_selector = meta.load_more_selector
        self.sections = meta.sections
        self._module_path = module_path
        self._parse_timeout_s = parse_timeout_s

    def parse_html(self, html: str, context: ParseContext) -> Any:
        payload = {
            "mode": "parse",
            "sport": self.sport,
            "module_id": self.module_id,
            "module_path": str(self._module_path),
            "html": html,
            "url": context.url,
            "params": context.params,
        }
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(REPO_ROOT),
            "PYTHONIOENCODING": "utf-8",
        }
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "modules._runner"],
                input=json.dumps(payload, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=self._parse_timeout_s,
                cwd=str(REPO_ROOT),
                env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(
                f"Custom module '{self.sport}/{self.module_id}' timed out after {self._parse_timeout_s:.1f}s"
            ) from exc

        if completed.returncode != 0:
            stderr = completed.stderr.strip() or f"Subprocess exited with code {completed.returncode}"
            raise RuntimeError(f"Custom module '{self.sport}/{self.module_id}' runner failed: {stderr}")

        try:
            result = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Custom module '{self.sport}/{self.module_id}' returned invalid runner output: {exc}") from exc

        if not result.get("ok"):
            errors = result.get("errors") or ["Unknown error"]
            raise RuntimeError(f"Custom module '{self.sport}/{self.module_id}' failed: {errors[0]}")

        return result.get("data")

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> Any:
        return self.parse_html(str(soup), context)
