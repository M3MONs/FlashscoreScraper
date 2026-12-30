#!/usr/bin/env python3
"""Executable verification harness for FlashscoreScraper."""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import json
import os
import re
import shutil
import signal
import socket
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


async def _check_mcp_stdio(modules_dir: Path) -> dict[str, Any]:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    modules_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    params = StdioServerParameters(
        command="uv",
        args=["run", "flashscorescraper-mcp", "--modules-dir", str(modules_dir)],
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init = await session.initialize()
            tools_res = await session.list_tools()
            guide = await session.read_resource("flashscore://guide/authoring")
            caps = await session.call_tool("list_capabilities", {})
            tool_names = sorted(t.name for t in tools_res.tools)
            guide_text = guide.contents[0].text if guide.contents else ""
            return {
                "ok": (
                    init.server_info.name == "flashscorescraper"
                    and len(tool_names) == 9
                    and "BaseSportModule" in guide_text
                    and not caps.is_error
                ),
                "server_name": init.server_info.name,
                "tool_count": len(tool_names),
                "tools": tool_names,
                "guide_bytes": len(guide_text.encode("utf-8")),
                "duration_s": round(time.monotonic() - t0, 3),
            }


def cmd_doctor(args: argparse.Namespace) -> int:
    art_dir = _artifacts_dir(args.run_id)
    scratch = _scratch_dir(args.run_id)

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
        "mcp",
        "pytest",
    ]
    versions = {pkg: _package_version(pkg) for pkg in packages}

    pw_check: dict[str, Any]
    try:
        pw_check = asyncio.run(_check_playwright_launch())
    except Exception as exc:
        pw_check = {"ok": False, "error": str(exc)}

    curl_check = _check_curl_cffi()

    mcp_check: dict[str, Any]
    try:
        mcp_check = asyncio.run(_check_mcp_stdio(scratch / "doctor-modules"))
    except Exception as exc:
        mcp_check = {"ok": False, "error": str(exc)}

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
        "mcp_stdio_check": mcp_check,
        "pytest": pytest_result,
        "artifacts_dir": str(art_dir),
    }

    overall_ok = (
        report["has_pyproject"]
        and report["has_main_py"]
        and report["python_ok"]
        and all(versions.get(p) is not None for p in ("beautifulsoup4", "playwright", "curl-cffi", "mcp", "pytest"))
        and bool(pw_check.get("ok"))
        and bool(curl_check.get("ok"))
        and bool(mcp_check.get("ok"))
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


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _record_pid(scratch: Path, pid: int) -> None:
    pids_file = scratch / "pids.json"
    pids: list[int] = json.loads(pids_file.read_text(encoding="utf-8")) if pids_file.exists() else []
    if pid not in pids:
        pids.append(pid)
    pids_file.write_text(json.dumps(pids), encoding="utf-8")


def _decode_mcp_tool_result(result: Any) -> Any:
    if result.structured_content is not None:
        return result.structured_content
    texts = [block.text for block in result.content if hasattr(block, "text")]
    if not texts:
        return None
    if len(texts) == 1:
        try:
            return json.loads(texts[0])
        except Exception:
            return texts[0]
    return texts


def _interpolate(value: Any, results_by_name: dict[str, Any]) -> Any:
    if isinstance(value, str):
        pattern = re.compile(r"\$\{([a-zA-Z0-9_.-]+)\}")

        def _replace(match: re.Match[str]) -> str:
            parts = match.group(1).split(".")
            cur: Any = results_by_name
            for part in parts:
                if isinstance(cur, dict):
                    cur = cur[part]
                elif isinstance(cur, list):
                    cur = cur[int(part)]
                else:
                    raise KeyError(f"Cannot resolve '{match.group(1)}' at '{part}'")
            return str(cur)

        return pattern.sub(_replace, value)
    if isinstance(value, dict):
        return {k: _interpolate(v, results_by_name) for k, v in value.items()}
    if isinstance(value, list):
        return [_interpolate(item, results_by_name) for item in value]
    return value


async def _run_mcp_http_check(port: int, modules_dir: Path, scratch: Path) -> dict[str, Any]:
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    modules_dir.mkdir(parents=True, exist_ok=True)
    log_path = scratch / f"mcp-http-{port}.log"
    t0 = time.monotonic()
    with log_path.open("w", encoding="utf-8") as log_file:
        proc = subprocess.Popen(
            [
                "uv",
                "run",
                "flashscorescraper-mcp",
                "--transport",
                "streamable-http",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--modules-dir",
                str(modules_dir),
            ],
            stdout=log_file,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    _record_pid(scratch, proc.pid)

    url = f"http://127.0.0.1:{port}/mcp"
    last_error: str | None = None
    try:
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"MCP HTTP server exited early with code {proc.returncode}")
            try:
                async with streamable_http_client(url) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as session:
                        init = await session.initialize()
                        tools_res = await session.list_tools()
                        caps = await session.call_tool("list_capabilities", {})
                        caps_data = _decode_mcp_tool_result(caps)
                        return {
                            "ok": (
                                init.server_info.name == "flashscorescraper"
                                and len(tools_res.tools) == 9
                                and not caps.is_error
                            ),
                            "url": url,
                            "server_name": init.server_info.name,
                            "tool_count": len(tools_res.tools),
                            "sports": caps_data.get("sports", []) if isinstance(caps_data, dict) else [],
                            "duration_s": round(time.monotonic() - t0, 3),
                        }
            except Exception as exc:
                last_error = str(exc)
                await asyncio.sleep(0.3)
        return {
            "ok": False,
            "url": url,
            "error": last_error or "Timed out waiting for MCP streamable-http server",
            "log": log_path.read_text(encoding="utf-8") if log_path.exists() else "",
            "duration_s": round(time.monotonic() - t0, 3),
        }
    finally:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=5)
            except Exception:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except Exception:
                    pass


def cmd_mcp_http_check(args: argparse.Namespace) -> int:
    art_dir = _artifacts_dir(args.run_id) / "mcp-sport-modules"
    art_dir.mkdir(parents=True, exist_ok=True)
    scratch = _scratch_dir(args.run_id)
    port = args.port or _pick_free_port()
    modules_dir = Path(args.modules_dir) if args.modules_dir else (scratch / "http-modules")

    result = asyncio.run(_run_mcp_http_check(port, modules_dir, scratch))
    result["timestamp"] = _utc_now()
    result["run_id"] = args.run_id
    out_path = art_dir / "mcp_http_check.json"
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok") else 1


async def _run_mcp_session(steps: list[dict[str, Any]], modules_dir: Path) -> dict[str, Any]:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    modules_dir.mkdir(parents=True, exist_ok=True)
    params = StdioServerParameters(
        command="uv",
        args=["run", "flashscorescraper-mcp", "--modules-dir", str(modules_dir)],
    )
    results_by_name: dict[str, Any] = {}
    recorded_steps: list[dict[str, Any]] = []
    all_ok = True

    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init = await session.initialize()
            for idx, step in enumerate(steps):
                name = step.get("name") or f"step_{idx + 1}"
                t0 = time.monotonic()
                if "resource" in step:
                    uri = _interpolate(step["resource"], results_by_name)
                    res = await session.read_resource(uri)
                    payload = res.contents[0].text if res.contents else ""
                    is_error = False
                    results_by_name[name] = payload
                    recorded_steps.append(
                        {
                            "name": name,
                            "type": "resource",
                            "uri": uri,
                            "is_error": is_error,
                            "duration_s": round(time.monotonic() - t0, 3),
                            "output_preview": payload[:2000],
                        }
                    )
                else:
                    tool = step["tool"]
                    try:
                        arguments = _interpolate(step.get("arguments") or {}, results_by_name)
                    except (KeyError, IndexError, ValueError) as exc:
                        all_ok = False
                        recorded_steps.append(
                            {
                                "name": name,
                                "type": "tool",
                                "tool": tool,
                                "is_error": True,
                                "ok": False,
                                "duration_s": round(time.monotonic() - t0, 3),
                                "output": {"interpolation_error": str(exc)},
                            }
                        )
                        break
                    expect_error = bool(step.get("expect_error", False))
                    res = await session.call_tool(tool, arguments)
                    decoded = _decode_mcp_tool_result(res)
                    is_error = bool(res.is_error)
                    step_ok = is_error if expect_error else (not is_error)
                    if not step_ok:
                        all_ok = False
                    results_by_name[name] = decoded
                    recorded_steps.append(
                        {
                            "name": name,
                            "type": "tool",
                            "tool": tool,
                            "arguments": arguments,
                            "is_error": is_error,
                            "expect_error": expect_error,
                            "ok": step_ok,
                            "duration_s": round(time.monotonic() - t0, 3),
                            "output": decoded,
                        }
                    )

    disk_files = sorted(str(p.relative_to(modules_dir)) for p in modules_dir.rglob("*") if p.is_file())
    return {
        "ok": all_ok,
        "server_name": init.server_info.name,
        "modules_dir": str(modules_dir),
        "disk_files": disk_files,
        "steps": recorded_steps,
    }


def cmd_mcp_session(args: argparse.Namespace) -> int:
    art_dir = _artifacts_dir(args.run_id) / args.feature
    art_dir.mkdir(parents=True, exist_ok=True)
    scratch = _scratch_dir(args.run_id)
    modules_dir = Path(args.modules_dir) if args.modules_dir else (scratch / "mcp-modules")
    steps = json.loads(Path(args.steps_file).read_text(encoding="utf-8"))

    result = asyncio.run(_run_mcp_session(steps, modules_dir))
    result["timestamp"] = _utc_now()
    result["run_id"] = args.run_id
    out_path = art_dir / f"{args.name}.json"
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": result["ok"], "output_path": str(out_path), "disk_files": result["disk_files"], "step_count": len(result["steps"])}, indent=2))
    return 0 if result.get("ok") else 1


def cmd_cleanup(args: argparse.Namespace) -> int:
    scratch = SCRATCH_PREFIX / f"flashscorescraper-scratch-{args.run_id}"
    art_dir = ARTIFACTS_ROOT / args.run_id
    terminated_pids: list[int] = []
    pids_file = scratch / "pids.json"
    if pids_file.exists():
        for pid in json.loads(pids_file.read_text(encoding="utf-8")):
            try:
                os.killpg(int(pid), signal.SIGTERM)
                terminated_pids.append(int(pid))
            except ProcessLookupError:
                pass
            except Exception:
                pass

    removed_scratch = False
    if scratch.exists():
        shutil.rmtree(scratch)
        removed_scratch = True

    result = {
        "timestamp": _utc_now(),
        "run_id": args.run_id,
        "terminated_pids": terminated_pids,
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

    p_mhttp = sub.add_parser("mcp-http-check", help="Verify flashscorescraper-mcp over streamable-http transport")
    p_mhttp.add_argument("--run-id", required=True)
    p_mhttp.add_argument("--port", type=int, default=0)
    p_mhttp.add_argument("--modules-dir", default=None)
    p_mhttp.set_defaults(func=cmd_mcp_http_check)

    p_msess = sub.add_parser("mcp-session", help="Drive a multi-step stdio MCP session and capture full evidence")
    p_msess.add_argument("--run-id", required=True)
    p_msess.add_argument("--feature", default="mcp-sport-modules")
    p_msess.add_argument("--name", required=True)
    p_msess.add_argument("--steps-file", required=True)
    p_msess.add_argument("--modules-dir", default=None)
    p_msess.set_defaults(func=cmd_mcp_session)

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
