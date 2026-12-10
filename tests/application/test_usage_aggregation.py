"""Integration tests for report usage persistence, aggregation, and console formatting."""

from __future__ import annotations

from pathlib import Path

import pytest

from src import paths
from src.api.events import _format_console_progress
from src.application.novel import catalog, chapters
from src.application.pricing import format_usage_line
from src.application.progress import ProgressEvent
from src.domain.pricing import UsageSummary
from src.services.translation.reports import ReportStore


def test_report_store_accumulates_and_summarizes_usage(tmp_path: Path) -> None:
    store = ReportStore()
    report_dir = tmp_path / "reports" / "vi" / "my-novel"
    ch1 = report_dir / "chapter_001.json"
    ch2 = report_dir / "chapter_002.json"

    first = UsageSummary(
        prompt_tokens=1000,
        completion_tokens=400,
        total_tokens=1400,
        calls=2,
        cost_usd=0.0020,
    )
    second = UsageSummary(
        prompt_tokens=500,
        completion_tokens=200,
        total_tokens=700,
        calls=1,
        cost_usd=0.0010,
    )

    store.save_rejection(
        ch1,
        issues=[{"key": "rejected:0:len", "code": "len", "severity": "error", "message": "too short"}],
        candidate_translation="draft",
        partial=False,
        failed_chunk_index=0,
        total_chunks=1,
        usage=first.to_dict(),
    )
    store.save_output_check(
        ch1,
        issue_codes=["cjk"],
        content="translated",
        usage=second.to_dict(),
    )
    store.save_manual_check(ch1, issue_codes=[], content="edited")

    loaded_ch1 = store.load(ch1)
    assert loaded_ch1["usage"]["total_tokens"] == 2100
    assert abs(loaded_ch1["usage"]["cost_usd"] - 0.0030) < 1e-9

    store.save_output_check(
        ch2,
        issue_codes=[],
        content="chapter 2",
        usage=UsageSummary(prompt_tokens=2000, completion_tokens=800, total_tokens=2800, calls=2, cost_usd=0.0045).to_dict(),
    )

    by_chapter = store.load_chapter_usages(report_dir)
    assert set(by_chapter.keys()) == {1, 2}
    assert by_chapter[1].calls == 3

    novel_total = store.summarize_directory(report_dir)
    assert novel_total is not None
    assert novel_total.total_tokens == 4900
    assert novel_total.calls == 5
    assert novel_total.cost_usd is not None
    assert abs(novel_total.cost_usd - 0.0075) < 1e-9


def test_catalog_and_chapters_expose_persisted_usage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    novel_root = tmp_path / "novels"
    report_root = tmp_path / "reports"
    progress_root = tmp_path / "progress"
    catalog.create(novel_root, "demo", title="Demo", source_language="zh")
    input_dir = paths.novel_input_dir_from_root(novel_root / "demo")
    output_dir = paths.novel_output_dir_from_root(novel_root / "demo", "vi")
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    (input_dir / "chapter_001.txt").write_text("Chapter 1\nBody", encoding="utf-8")
    (output_dir / "chapter_001.txt").write_text("Chương 1\nNội dung", encoding="utf-8")

    store = ReportStore()
    store.save_output_check(
        report_root / "vi" / "demo" / "chapter_001.json",
        issue_codes=[],
        content="Chương 1\nNội dung",
        usage=UsageSummary(prompt_tokens=3000, completion_tokens=1000, total_tokens=4000, calls=3, cost_usd=0.0042).to_dict(),
    )

    summary = catalog.summarize(
        novel_root,
        "demo",
        progress_root=progress_root,
        report_root=report_root,
        target_language="vi",
    )
    assert summary.usage is not None
    assert summary.usage.total_tokens == 4000
    assert summary.usage.cost_usd is not None
    assert abs(summary.usage.cost_usd - 0.0042) < 1e-9
    vi_progress = next(item for item in summary.targets if item.target == "vi")
    assert vi_progress.usage is not None
    assert vi_progress.usage.calls == 3

    listed = chapters.list_chapters(novel_root, "demo", report_root=report_root)
    vi_ch1 = next(item for item in listed if item.number == 1 and item.target == "vi")
    assert vi_ch1.usage is not None
    assert vi_ch1.usage.total_tokens == 4000
    assert vi_ch1.usage.cost_usd is not None
    assert abs(vi_ch1.usage.cost_usd - 0.0042) < 1e-9


def test_format_usage_line_and_console_progress() -> None:
    summary = UsageSummary(prompt_tokens=10000, completion_tokens=2450, total_tokens=12450, calls=4, cost_usd=0.0054)
    assert format_usage_line(summary) == "12,450 tokens ($0.0054)"

    line = _format_console_progress(
        ProgressEvent(
            kind="chapter_completed",
            novel="demo",
            current=1,
            total=2,
            chapter=1,
            extra={
                "output_size": 3200,
                "size_unit": "chars",
                "elapsed": 4.2,
                "new_terms": 2,
                "usage": summary.to_dict(),
            },
        )
    )
    assert line == "OK Ch.1 -> 3,200 chars - 4.2s [+ 2 terms] · 12,450 tokens ($0.0054)"
