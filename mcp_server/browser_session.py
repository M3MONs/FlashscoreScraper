from __future__ import annotations

import asyncio
from collections.abc import Coroutine
import logging
from typing import Any, Protocol
from urllib.parse import urlparse

from playwright.async_api import Browser, BrowserContext, Page, Playwright
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

logger = logging.getLogger(__name__)


def validate_http_url(url: str) -> str:
    """Rejects non-http(s) URLs (such as file://, data:, javascript:) before browser navigation."""
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Unsupported URL '{url}': only http and https URLs are allowed")
    return url


class PageFetcher(Protocol):
    async def fetch_page(
        self,
        url: str,
        wait_for_selector: str | None = None,
        load_more_selector: str | None = None,
        timeout: int = 15,
    ) -> str: ...

    async def fetch_pages(
        self,
        urls: dict[str, str],
        wait_for_selectors: dict[str, str | None] | None = None,
        timeout: int = 15,
    ) -> dict[str, str]: ...

    async def close(self) -> None: ...


class AsyncPlaywrightSession:
    """Native asyncio Playwright browser session shared across MCP calls."""

    _MAX_LOAD_MORE_CLICKS = 50

    def __init__(self, max_concurrent: int = 4) -> None:
        self._max_concurrent = max_concurrent
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._semaphore: asyncio.Semaphore | None = None
        self._init_lock: asyncio.Lock | None = None

    def _ensure_primitives(self) -> tuple[asyncio.Semaphore, asyncio.Lock]:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._max_concurrent)
        if self._init_lock is None:
            self._init_lock = asyncio.Lock()
        return self._semaphore, self._init_lock

    async def _reset_browser_locked(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

    async def _init_browser(self) -> Browser:
        _, lock = self._ensure_primitives()
        async with lock:
            if self._browser is not None and not self._browser.is_connected():
                logger.warning("Playwright Chromium browser disconnected; relaunching")
                await self._reset_browser_locked()
            if self._browser is None:
                from playwright.async_api import async_playwright

                logger.debug("Launching shared Playwright Chromium browser for MCP session")
                self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch(
                    headless=True,
                    args=[
                        "--disable-gpu",
                        "--disable-dev-shm-usage",
                        "--disable-extensions",
                        "--disable-background-networking",
                        "--disable-sync",
                        "--no-first-run",
                        "--no-default-browser-check",
                    ],
                )
            return self._browser

    async def fetch_page(
        self,
        url: str,
        wait_for_selector: str | None = None,
        load_more_selector: str | None = None,
        timeout: int = 15,
    ) -> str:
        validate_http_url(url)
        semaphore, _ = self._ensure_primitives()
        async with semaphore:
            browser = await self._init_browser()
            context: BrowserContext = await browser.new_context()
            page: Page = await context.new_page()

            async def _route_handler(route: Any, request: Any) -> None:
                if request.resource_type in {"image", "media", "font", "stylesheet"}:
                    await route.abort()
                else:
                    await route.continue_()

            await page.route("**/*", _route_handler)

            async def _load() -> str:
                wait_until = "domcontentloaded" if wait_for_selector else "networkidle"
                await page.goto(url, wait_until=wait_until, timeout=timeout * 1000)
                if wait_for_selector:
                    await page.wait_for_selector(wait_for_selector, timeout=timeout * 1000)
                if load_more_selector:
                    await self._click_load_more(page, load_more_selector, wait_for_selector, timeout)
                return await page.content()

            try:
                return await asyncio.wait_for(_load(), timeout=timeout + 10)
            finally:
                try:
                    await asyncio.wait_for(page.close(), timeout=5)
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(context.close(), timeout=5)
                except Exception:
                    pass

    async def _click_load_more(
        self,
        page: Page,
        load_more_selector: str,
        item_selector: str | None,
        timeout: int,
    ) -> None:
        for _ in range(self._MAX_LOAD_MORE_CLICKS):
            button = page.locator(load_more_selector).first
            if not await button.is_visible():
                return
            if item_selector:
                items_before = await page.locator(item_selector).count()
                await button.click(timeout=timeout * 1000)
                try:
                    await page.wait_for_function(
                        "([selector, count]) => document.querySelectorAll(selector).length > count",
                        arg=[item_selector, items_before],
                        timeout=timeout * 1000,
                    )
                except PlaywrightTimeoutError:
                    return
            else:
                html_len_before = await page.evaluate("() => document.body ? document.body.innerHTML.length : 0")
                await button.click(timeout=timeout * 1000)
                try:
                    await page.wait_for_function(
                        "([selector, prevLen]) => { const el = document.querySelector(selector); "
                        "const hidden = !el || el.offsetParent === null; "
                        "const changed = (document.body ? document.body.innerHTML.length : 0) !== prevLen; "
                        "return changed || hidden; }",
                        arg=[load_more_selector, html_len_before],
                        timeout=timeout * 1000,
                    )
                except PlaywrightTimeoutError:
                    return

    async def fetch_pages(
        self,
        urls: dict[str, str],
        wait_for_selectors: dict[str, str | None] | None = None,
        timeout: int = 15,
    ) -> dict[str, str]:
        selectors = wait_for_selectors or {}
        tasks = [
            self._wrap(key, self.fetch_page(url, selectors.get(key), timeout=timeout))
            for key, url in urls.items()
        ]
        results = await asyncio.gather(*tasks)
        return dict(results)

    @staticmethod
    async def _wrap(key: str, coro: Coroutine[Any, Any, str]) -> tuple[str, str]:
        try:
            return key, await coro
        except Exception as exc:
            logger.error("Failed to fetch %s: %s", key, exc)
            return key, ""

    async def close(self) -> None:
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
