import pytest

from mcp_server.snapshot_store import SnapshotStore

SAMPLE_HTML = """
<html>
  <head><title>Alcaraz vs Sinner | Flashscore</title></head>
  <body>
    <div data-testid="wcl-tabs">
      <a href="/match/tennis/alcaraz/sinner/summary/" data-analytics-alias="match-summary">
        <button data-testid="wcl-tab">Summary</button>
      </a>
      <a href="/match/tennis/alcaraz/sinner/summary/point-by-point/0/" data-analytics-alias="point-by-point">
        <button data-testid="wcl-tab">Point by Point</button>
      </a>
    </div>
    <main>
      <div class="matchHistoryRow wcl-simpleText_abc123" data-testid="pbp-row">
        <span class="score">15-0</span>
        <span class="score">30-0</span>
      </div>
      <div class="matchHistoryRow" data-testid="pbp-row">
        <span class="score">40-0</span>
      </div>
    </main>
  </body>
</html>
"""


class TestSnapshotStore:
    def test_summarize_extracts_tabs_testids_and_filters_noisy_classes(self) -> None:
        store = SnapshotStore(max_entries=2)
        snap = store.put("https://www.flashscore.com/match/tennis/alcaraz/sinner/", SAMPLE_HTML)
        summary = store.summarize(snap)

        assert summary["snapshot_id"] == snap.snapshot_id
        assert summary["title"] == "Alcaraz vs Sinner | Flashscore"
        assert any(t["label"] == "Point by Point" for t in summary["tabs"])
        assert any(t["testid"] == "pbp-row" and t["count"] == 2 for t in summary["top_testids"])
        classes = {c["class"] for c in summary["top_classes"]}
        assert "matchHistoryRow" in classes
        assert "wcl-simpleText_abc123" not in classes

    def test_inspect_modes_and_truncation(self) -> None:
        store = SnapshotStore()
        snap = store.put("https://www.flashscore.com/match/tennis/alcaraz/sinner/", SAMPLE_HTML)

        summary_res = store.inspect(snap.snapshot_id, "div.matchHistoryRow", mode="summary")
        assert summary_res["total_matches"] == 2
        assert summary_res["matches"][0]["testid"] == "pbp-row"

        text_res = store.inspect(snap.snapshot_id, "span.score", mode="text", max_matches=2)
        assert text_res["total_matches"] == 3
        assert text_res["returned_matches"] == 2
        assert text_res["matches"] == ["15-0", "30-0"]

        html_res = store.inspect(snap.snapshot_id, "main", mode="html", max_html_chars=200)
        assert html_res["returned_matches"] == 1
        assert html_res["matches"][0].endswith("...[truncated]")

    def test_lru_eviction(self) -> None:
        store = SnapshotStore(max_entries=2)
        s1 = store.put("https://a", "<div>1</div>")
        s2 = store.put("https://b", "<div>2</div>")
        store.get(s1.snapshot_id)  # mark s1 most-recently-used
        s3 = store.put("https://c", "<div>3</div>")

        assert store.get(s1.snapshot_id).url == "https://a"
        assert store.get(s3.snapshot_id).url == "https://c"
        with pytest.raises(KeyError):
            store.get(s2.snapshot_id)
