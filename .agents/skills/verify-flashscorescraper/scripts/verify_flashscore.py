#!/usr/bin/env python3
"""Executable verification harness for FlashscoreScraper."""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ARTIFACTS_ROOT = Path(os.environ.get("FLASHSCORE_VERIFY_ARTIFACTS_ROOT", "/tmp/flashscorescraper-verification"))
SCRATCH_PREFIX = Path("/tmp")


def _artifacts_dir(run_id: str) -> Path:
    path = ARTIFACTS_ROOT / run_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _scratch_dir(run_id: str) -> Path:
    path = SCRATCH_PREFIX / f"flashscorescraper-scratch-{run_id}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


async def _check_playwright_launch() -> dict[str, Any]:
    from playwright.async_api import async_playwright

    t0 = time.monotonic()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--disable-gpu", "--disable-dev-shm-usage", "--no-first-run"],
        )
        try:
            version = browser.version
            context = await browser.new_context()
            page = await context.new_page()
            await page.set_content("<html><body><div id='ok'>ready</div></body></html>")
            text = await page.locator("#ok").text_content()
            await page.close()
            await context.close()
        finally:
            await browser.close()
    return {
        "ok": text == "ready",
        "chromium_version": version,
        "duration_s": round(time.monotonic() - t0, 3),
    }


def _check_curl_cffi() -> dict[str, Any]:
    from curl_cffi import requests as curl_requests

    t0 = time.monotonic()
    try:
        resp = curl_requests.get("https://www.flashscore.com/", timeout=10, impersonate="safari15_3")
        return {
            "ok": True,
            "impersonate": "safari15_3",
            "status_code": resp.status_code,
            "body_length": len(resp.text),
            "duration_s": round(time.monotonic() - t0, 3),
        }
    except Exception as exc:
        return {
            "ok": False,
            "impersonate": "safari15_3",
            "error": str(exc),
            "duration_s": round(time.monotonic() - t0, 3),
        }


def cmd_doctor(args: argparse.Namespace) -> int:
    art_dir = _artifacts_dir(args.run_id)
    _scratch_dir(args.run_id)

    repo_root = Path.cwd()
    packages = [
        "flashscorescraper",
        "beautifulsoup4",
        "soupsieve",
        "playwright",
        "curl-cffi",
        "cffi",
        "certifi",
        "greenlet",
        "pytest",
    ]
    versions = {pkg: _package_version(pkg) for pkg in packages}

    pw_check: dict[str, Any]
    try:
        pw_check = asyncio.run(_check_playwright_launch())
    except Exception as exc:
        pw_check = {"ok": False, "error": str(exc)}

    curl_check = _check_curl_cffi()

    pytest_result: dict[str, Any] = {"skipped": True}
    if not args.skip_pytest:
        t0 = time.monotonic()
        proc = subprocess.run(
            ["uv", "run", "pytest"],
            capture_output=True,
            text=True,
            check=False,
        )
        (art_dir / "pytest.log").write_text(proc.stdout + ("\n--- STDERR ---\n" + proc.stderr if proc.stderr else ""), encoding="utf-8")
        pytest_result = {
            "skipped": False,
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "duration_s": round(time.monotonic() - t0, 3),
            "log_path": str(art_dir / "pytest.log"),
        }

    report = {
        "timestamp": _utc_now(),
        "run_id": args.run_id,
        "repo_root": str(repo_root),
        "has_pyproject": (repo_root / "pyproject.toml").is_file(),
        "has_main_py": (repo_root / "main.py").is_file(),
        "python_version": sys.version.split()[0],
        "python_ok": sys.version_info >= (3, 13),
        "packages": versions,
        "playwright_check": pw_check,
        "curl_cffi_check": curl_check,
        "pytest": pytest_result,
        "artifacts_dir": str(art_dir),
    }

    overall_ok = (
        report["has_pyproject"]
        and report["has_main_py"]
        and report["python_ok"]
        and all(versions.get(p) is not None for p in ("beautifulsoup4", "playwright", "curl-cffi", "pytest"))
        and bool(pw_check.get("ok"))
        and bool(curl_check.get("ok"))
        and (pytest_result.get("skipped") or bool(pytest_result.get("ok")))
    )
    report["ok"] = overall_ok

    out_path = art_dir / "doctor.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if overall_ok else 1


def cmd_cli(args: argparse.Namespace) -> int:
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("Error: no command specified after --", file=sys.stderr)
        return 2

    art_dir = _artifacts_dir(args.run_id) / args.feature
    art_dir.mkdir(parents=True, exist_ok=True)
    scratch = _scratch_dir(args.run_id)
    step_name = args.name or args.entry_point.replace(" ", "_").replace(":", "_").replace("/", "_")

    t0 = time.monotonic()
    proc = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "TMPDIR": str(scratch)},
    )
    duration = round(time.monotonic() - t0, 3)

    stdout_path = art_dir / f"{step_name}.stdout.json"
    stderr_path = art_dir / f"{step_name}.stderr.log"
    meta_path = art_dir / f"{step_name}.meta.json"

    stdout_path.write_text(proc.stdout, encoding="utf-8")
    stderr_path.write_text(proc.stderr, encoding="utf-8")

    json_valid = False
    json_error: str | None = None
    top_keys: list[str] = []
    has_app_error = False
    try:
        parsed = json.loads(proc.stdout)
        json_valid = True
        if isinstance(parsed, dict):
            top_keys = list(parsed.keys())
            has_app_error = "error" in parsed
    except Exception as exc:
        json_error = str(exc)

    meta = {
        "timestamp": _utc_now(),
        "run_id": args.run_id,
        "feature": args.feature,
        "entry_point": args.entry_point,
        "step_name": step_name,
        "command": command,
        "exit_code": proc.returncode,
        "duration_s": duration,
        "json_valid": json_valid,
        "json_error": json_error,
        "top_keys": top_keys,
        "has_app_error": has_app_error,
        "stdout_bytes": len(proc.stdout.encode("utf-8")),
        "stdout_path": str(stdout_path),
        "stderr_path": str(stderr_path),
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps(meta, indent=2))
    return proc.returncode


async def _capture_screenshot(
    url: str,
    out_path: Path,
    wait_selector: str | None,
    timeout: int,
    full_page: bool,
) -> dict[str, Any]:
    from playwright.async_api import async_playwright

    t0 = time.monotonic()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--disable-gpu", "--disable-dev-shm-usage", "--no-first-run"],
        )
        try:
            context = await browser.new_context(viewport={"width": 1440, "height": 1150})
            page = await context.new_page()
            wait_until = "load" if wait_selector else "networkidle"
            await page.goto(url, wait_until=wait_until, timeout=timeout * 1000)

            selector_matched = True
            if wait_selector:
                try:
                    await page.wait_for_selector(wait_selector, timeout=timeout * 1000)
                except Exception:
                    selector_matched = False

            # Dismiss Flashscore OneTrust cookie consent banner reliably once rendered.
            for consent_selector in ("#onetrust-accept-btn-handler", "button:has-text('I Accept')"):
                try:
                    btn = page.locator(consent_selector).first
                    await btn.wait_for(state="visible", timeout=4000)
                    await btn.click(timeout=3000)
                    try:
                        await page.locator("#onetrust-banner-sdk").wait_for(state="hidden", timeout=4000)
                    except Exception:
                        await page.wait_for_timeout(500)
                    break
                except Exception:
                    pass

            # Scroll past top header ads so the match/league header and scraped table/stats stay in frame.
            if wait_selector and selector_matched:
                try:
                    await page.evaluate(
                        """(sel) => {
                            const header = document.querySelector('.detail__breadcrumbs') || document.querySelector('.heading');
                            const target = document.querySelector(sel);
                            const anchor = header || target;
                            if (anchor) {
                                const top = anchor.getBoundingClientRect().top + window.scrollY - 24;
                                window.scrollTo(0, Math.max(0, top));
                            }
                        }""",
                        wait_selector,
                    )
                except Exception:
                    pass

            await page.wait_for_timeout(600)
            title = await page.title()
            final_url = page.url
            await page.screenshot(path=str(out_path), full_page=full_page)
            await page.close()
            await context.close()
        finally:
            await browser.close()

    return {
        "timestamp": _utc_now(),
        "url": url,
        "final_url": final_url,
        "title": title,
        "wait_selector": wait_selector,
        "selector_matched": selector_matched,
        "screenshot_path": str(out_path),
        "bytes": out_path.stat().st_size if out_path.exists() else 0,
        "duration_s": round(time.monotonic() - t0, 3),
    }


def cmd_screenshot(args: argparse.Namespace) -> int:
    art_dir = _artifacts_dir(args.run_id) / args.feature
    art_dir.mkdir(parents=True, exist_ok=True)
    out_path = art_dir / f"{args.name}.png"
    meta_path = art_dir / f"{args.name}.screenshot.meta.json"

    result = asyncio.run(
        _capture_screenshot(
            url=args.url,
            out_path=out_path,
            wait_selector=args.wait_selector,
            timeout=args.timeout,
            full_page=args.full_page,
        )
    )
    meta_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result["bytes"] > 0 and result["selector_matched"] else 1


def cmd_library_check(args: argparse.Namespace) -> int:
    from flashscorescraper import scrape_event, scrape_event_info, scrape_league, scrape_odds
    from models.odds_filter import OddsFilter
    from utils.json_formatter import JsonFormatter

    art_dir = _artifacts_dir(args.run_id) / "library-api"
    art_dir.mkdir(parents=True, exist_ok=True)

    results: dict[str, Any] = {"timestamp": _utc_now(), "run_id": args.run_id, "checks": {}}

    t0 = time.monotonic()
    league_data = scrape_league(args.league_url, timeout=args.timeout)
    matches = league_data.get("matches", [])
    results["checks"]["scrape_league"] = {
        "ok": "error" not in league_data and len(matches) > 0,
        "match_count": len(matches),
        "finished_count": sum(1 for m in matches if getattr(m, "status", None) == "finished"),
        "scheduled_count": sum(1 for m in matches if getattr(m, "status", None) == "scheduled"),
        "duration_s": round(time.monotonic() - t0, 3),
    }

    t0 = time.monotonic()
    event_data = scrape_event(args.finished_match_url, with_stats=True, timeout=args.timeout)
    results["checks"]["scrape_event_with_stats"] = {
        "ok": "error" not in event_data and bool(event_data.get("participants")) and bool(event_data.get("stats")),
        "participants": [p.get("name") for p in event_data.get("participants", [])],
        "score": event_data.get("score"),
        "stats_sections": list((event_data.get("stats") or {}).keys()),
        "duration_s": round(time.monotonic() - t0, 3),
    }

    t0 = time.monotonic()
    info_data = scrape_event_info(args.finished_match_url, timeout=args.timeout)
    info_keys = [k for k in info_data.keys() if k != "event_url"]
    results["checks"]["scrape_event_info"] = {
        "ok": "error" not in info_data and len(info_keys) > 0,
        "info_types": info_keys,
        "duration_s": round(time.monotonic() - t0, 3),
    }

    odds_target = args.upcoming_match_url or args.finished_match_url
    t0 = time.monotonic()
    odds_data = scrape_odds(
        odds_target,
        odds_filter=OddsFilter(odds=["1x2-odds", "over-under"]),
        timeout=args.timeout,
    )
    odds_summary = [
        {
            "odd_type": item.odd_type,
            "error": item.error,
            "rows": len(item.data) if isinstance(item.data, list) else 0,
        }
        for item in odds_data.odds
    ]
    results["checks"]["scrape_odds"] = {
        "ok": any(item["rows"] > 0 and item["error"] is None for item in odds_summary),
        "target_url": odds_target,
        "markets": odds_summary,
        "duration_s": round(time.monotonic() - t0, 3),
    }

    results["ok"] = all(c["ok"] for c in results["checks"].values())
    out_path = art_dir / "library_check.json"
    out_path.write_text(JsonFormatter.to_json(results), encoding="utf-8")
    print(JsonFormatter.to_json(results))
    return 0 if results["ok"] else 1


def cmd_cleanup(args: argparse.Namespace) -> int:
    scratch = SCRATCH_PREFIX / f"flashscorescraper-scratch-{args.run_id}"
    art_dir = ARTIFACTS_ROOT / args.run_id
    removed_scratch = False
    if scratch.exists():
        shutil.rmtree(scratch)
        removed_scratch = True

    result = {
        "timestamp": _utc_now(),
        "run_id": args.run_id,
        "scratch_removed": removed_scratch,
        "scratch_path": str(scratch),
        "artifacts_preserved": art_dir.exists(),
        "artifacts_path": str(art_dir),
    }
    print(json.dumps(result, indent=2))
    return 0 if result["artifacts_preserved"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verification harness for FlashscoreScraper")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_doc = sub.add_parser("doctor", help="Read-only environment and dependency health check")
    p_doc.add_argument("--run-id", required=True)
    p_doc.add_argument("--skip-pytest", action="store_true")
    p_doc.set_defaults(func=cmd_doctor)

    p_cli = sub.add_parser("cli", help="Run a FlashscoreScraper CLI command and capture evidence")
    p_cli.add_argument("--run-id", required=True)
    p_cli.add_argument("--feature", required=True)
    p_cli.add_argument("--entry-point", required=True)
    p_cli.add_argument("--name", default=None)
    p_cli.add_argument("command", nargs=argparse.REMAINDER)
    p_cli.set_defaults(func=cmd_cli)

    p_ss = sub.add_parser("screenshot", help="Capture a live Flashscore browser screenshot")
    p_ss.add_argument("--run-id", required=True)
    p_ss.add_argument("--feature", required=True)
    p_ss.add_argument("--name", required=True)
    p_ss.add_argument("--url", required=True)
    p_ss.add_argument("--wait-selector", default=None)
    p_ss.add_argument("--timeout", type=int, default=25)
    p_ss.add_argument("--full-page", action="store_true")
    p_ss.set_defaults(func=cmd_screenshot)

    p_lib = sub.add_parser("library-check", help="Verify public Python library API functions")
    p_lib.add_argument("--run-id", required=True)
    p_lib.add_argument("--league-url", required=True)
    p_lib.add_argument("--finished-match-url", required=True)
    p_lib.add_argument("--upcoming-match-url", default=None)
    p_lib.add_argument("--timeout", type=int, default=25)
    p_lib.set_defaults(func=cmd_library_check)

    p_clean = sub.add_parser("cleanup", help="Remove run scratch directory while preserving proof artifacts")
    p_clean.add_argument("--run-id", required=True)
    p_clean.set_defaults(func=cmd_cleanup)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
