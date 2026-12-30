from __future__ import annotations

from collections import Counter, OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal
import uuid

from bs4 import BeautifulSoup, Tag


@dataclass(frozen=True)
class PageSnapshot:
    snapshot_id: str
    url: str
    html: str
    created_at: str


class SnapshotStore:
    """In-memory LRU store for fetched Flashscore HTML pages with compact agent-friendly DOM inspection."""

    def __init__(self, max_entries: int = 32) -> None:
        self._max_entries = max_entries
        self._entries: OrderedDict[str, PageSnapshot] = OrderedDict()

    def put(self, url: str, html: str) -> PageSnapshot:
        snapshot = PageSnapshot(
            snapshot_id=f"snap_{uuid.uuid4().hex[:10]}",
            url=url,
            html=html,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._entries[snapshot.snapshot_id] = snapshot
        self._entries.move_to_end(snapshot.snapshot_id)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
        return snapshot

    def get(self, snapshot_id: str) -> PageSnapshot:
        snapshot = self._entries.get(snapshot_id)
        if snapshot is None:
            raise KeyError(
                f"Snapshot '{snapshot_id}' not found or evicted. Call fetch_page_snapshot first."
            )
        self._entries.move_to_end(snapshot_id)
        return snapshot

    def summarize(self, snapshot: PageSnapshot) -> dict[str, Any]:
        soup = BeautifulSoup(snapshot.html, "html.parser")
        title = soup.title.get_text(strip=True) if soup.title else None

        tabs = self._extract_tabs(soup)
        testid_counts: Counter[str] = Counter()
        class_counts: Counter[str] = Counter()

        for el in soup.find_all(True):
            testid = el.get("data-testid")
            if isinstance(testid, str) and testid:
                testid_counts[testid] += 1
            classes = el.get("class") or []
            if isinstance(classes, list):
                for cls_name in classes:
                    if isinstance(cls_name, str) and cls_name and not self._is_noisy_class(cls_name):
                        class_counts[cls_name] += 1

        main_node = soup.find("main") or soup.find("div", class_="detail") or soup.body or soup
        text_preview = " ".join(main_node.get_text(" ", strip=True).split())[:800] if main_node else ""

        return {
            "snapshot_id": snapshot.snapshot_id,
            "url": snapshot.url,
            "created_at": snapshot.created_at,
            "html_bytes": len(snapshot.html.encode("utf-8")),
            "title": title,
            "tabs": tabs,
            "top_testids": [{"testid": k, "count": v} for k, v in testid_counts.most_common(30)],
            "top_classes": [{"class": k, "count": v} for k, v in class_counts.most_common(40)],
            "text_preview": text_preview,
        }

    def inspect(
        self,
        snapshot_id: str,
        selector: str,
        *,
        mode: Literal["summary", "text", "html", "attrs"] = "summary",
        max_matches: int = 20,
        max_html_chars: int = 4000,
    ) -> dict[str, Any]:
        snapshot = self.get(snapshot_id)
        soup = BeautifulSoup(snapshot.html, "html.parser")
        matches = soup.select(selector)
        limited = matches[: max(1, min(max_matches, 100))]

        items: list[Any] = []
        remaining_html = max(200, min(max_html_chars, 20000))

        for el in limited:
            if mode == "text":
                items.append(" ".join(el.get_text(" ", strip=True).split())[:500])
            elif mode == "attrs":
                items.append(
                    {
                        "tag": el.name,
                        "attrs": {k: v for k, v in el.attrs.items()},
                        "text": " ".join(el.get_text(" ", strip=True).split())[:200],
                    }
                )
            elif mode == "html":
                raw_html = str(el)
                if len(raw_html) > remaining_html:
                    items.append(raw_html[:remaining_html] + " ...[truncated]")
                    remaining_html = 0
                    break
                items.append(raw_html)
                remaining_html -= len(raw_html)
            else:
                items.append(self._summarize_tag(el))

        return {
            "snapshot_id": snapshot.snapshot_id,
            "url": snapshot.url,
            "selector": selector,
            "mode": mode,
            "total_matches": len(matches),
            "returned_matches": len(items),
            "matches": items,
        }

    @staticmethod
    def _extract_tabs(soup: BeautifulSoup) -> list[dict[str, str | None]]:
        tabs: list[dict[str, str | None]] = []
        seen: set[tuple[str | None, str | None]] = set()

        for container in soup.find_all("div", attrs={"data-testid": "wcl-tabs"}):
            for a_tag in container.find_all("a"):
                btn = a_tag.find("button", attrs={"data-testid": "wcl-tab"})
                label = btn.get_text(strip=True) if btn else a_tag.get_text(strip=True)
                href = str(a_tag.get("href")) if a_tag.get("href") else None
                alias = str(a_tag.get("data-analytics-alias")) if a_tag.get("data-analytics-alias") else None
                key = (label, href)
                if label and key not in seen:
                    seen.add(key)
                    tabs.append({"label": label, "href": href, "alias": alias})
            for btn in container.find_all("button", attrs={"data-testid": "wcl-tab"}):
                if btn.find_parent("a") is not None:
                    continue
                label = btn.get_text(strip=True)
                key = (label, None)
                if label and key not in seen:
                    seen.add(key)
                    tabs.append({"label": label, "href": None, "alias": None})
        return tabs[:40]

    @staticmethod
    def _summarize_tag(el: Tag) -> dict[str, Any]:
        classes = [c for c in (el.get("class") or []) if isinstance(c, str)]
        child_tags = [child.name for child in el.find_all(recursive=False) if isinstance(child, Tag)]
        return {
            "tag": el.name,
            "classes": classes[:10],
            "testid": el.get("data-testid"),
            "href": el.get("href"),
            "child_tags": child_tags[:12],
            "text": " ".join(el.get_text(" ", strip=True).split())[:240],
        }

    @staticmethod
    def _is_noisy_class(cls_name: str) -> bool:
        # Filter out hashed CSS-in-JS utility tokens while keeping semantic Flashscore classes
        if cls_name.startswith("wcl-") and "_" in cls_name:
            return True
        return len(cls_name) > 40 and "_" in cls_name
