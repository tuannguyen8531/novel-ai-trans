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
    store.record_usage(
        report_dir / "metadata.json",
        UsageSummary(prompt_tokens=300, completion_tokens=100, total_tokens=400, calls=1, cost_usd=0.0005).to_dict(),
    )

    by_chapter = store.load_chapter_usages(report_dir)
    assert set(by_chapter.keys()) == {1, 2}
    assert by_chapter[1].calls == 3

    novel_total = store.summarize_directory(report_dir)
    assert novel_total is not None
    assert novel_total.total_tokens == 5300
    assert novel_total.calls == 6
    assert novel_total.cost_usd is not None
    assert abs(novel_total.cost_usd - 0.0080) < 1e-9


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


def test_publisher_rollback_recovery_preserves_usage_without_breaking_hash(tmp_path: Path) -> None:
    from src.services.translation.checkpoints import CheckpointStore
    from src.services.translation.publisher import ChapterPublication, ChapterPublisher, PublicationError
    from src.services.translation.storage import TranslationStorage

    output_dir = tmp_path / "output"
    report_dir = tmp_path / "reports"
    progress_path = tmp_path / "progress.json"
    tx_dir = tmp_path / "transactions"
    report_path = report_dir / "chapter_001.json"

    storage = TranslationStorage()
    reports = ReportStore()
    checkpoints = CheckpointStore()
    attempt_usage = UsageSummary(prompt_tokens=1000, completion_tokens=500, total_tokens=1500, calls=1, cost_usd=0.25).to_dict()

    def failing_replace(src: Path, dst: Path) -> None:
        raise OSError("disk full before replace")

    failing_publisher = ChapterPublisher(storage, reports, checkpoints, replace=failing_replace)
    prepared1 = reports.prepare_output_check(report_path, issue_codes=[], content="draft 1", usage=attempt_usage)
    with pytest.raises(PublicationError):
        failing_publisher.publish(
            ChapterPublication(
                chapter=1,
                output_dir=output_dir,
                report_path=report_path,
                progress_path=progress_path,
                transaction_dir=tx_dir,
                content="draft 1",
                report=prepared1,
                checkpoint={"completed": [], "failed": []},
                usage=attempt_usage,
            )
        )

    # Simulate an interrupted recovery: rollback usage was written, but journal remained on disk.
    journal_files = list(tx_dir.glob("*.json"))
    assert len(journal_files) == 1
    saved_journal = journal_files[0].read_text(encoding="utf-8")

    # Recovery rolls back uncommitted output while preserving attempt 1 usage without hash conflict.
    publisher = ChapterPublisher(storage, reports, checkpoints)
    assert (
        publisher.recover(output_dir=output_dir, report_dir=report_dir, progress_path=progress_path, transaction_dir=tx_dir) == 1
    )
    assert not (output_dir / "chapter_001.txt").exists()
    assert abs(reports.load(report_path)["usage"]["cost_usd"] - 0.25) < 1e-9

    # Replaying the same journal after rollback usage was already written must be idempotent (no conflict, no double count).
    journal_files[0].write_text(saved_journal, encoding="utf-8")
    assert (
        publisher.recover(output_dir=output_dir, report_dir=report_dir, progress_path=progress_path, transaction_dir=tx_dir) == 1
    )
    assert abs(reports.load(report_path)["usage"]["cost_usd"] - 0.25) < 1e-9
    assert reports.load(report_path)["usage"]["calls"] == 1

    # Attempt 2 succeeds and accumulates cleanly to $0.50.
    prepared2 = reports.prepare_output_check(report_path, issue_codes=[], content="final 1", usage=attempt_usage)
    publisher.publish(
        ChapterPublication(
            chapter=1,
            output_dir=output_dir,
            report_path=report_path,
            progress_path=progress_path,
            transaction_dir=tx_dir,
            content="final 1",
            report=prepared2,
            checkpoint={"completed": [], "failed": []},
            usage=attempt_usage,
        )
    )
    total = reports.summarize_directory(report_dir)
    assert total is not None
    assert total.calls == 2
    assert total.cost_usd is not None
    assert abs(total.cost_usd - 0.50) < 1e-9


def test_localize_metadata_persists_usage_under_custom_report_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.application.novel.localization import localize_metadata
    from src.services.llm.usage import current_usage_accumulator

    novel_root = tmp_path / "novels"
    report_root = tmp_path / "custom-runtime" / "reports"
    progress_root = tmp_path / "custom-runtime" / "progress"
    catalog.create(novel_root, "demo", title="Original Title", source_language="zh")

    class FakeLLM:
        def generate(self, system_prompt: str, user_prompt: str, call_type: str) -> str:
            acc = current_usage_accumulator()
            assert acc is not None
            acc.add(UsageSummary(prompt_tokens=500, completion_tokens=100, total_tokens=600, calls=1, cost_usd=0.10))
            return '{"title": "Tieu de dich"}'

    monkeypatch.setattr("src.application.novel.localization.get_llm", lambda: FakeLLM())
    monkeypatch.setattr("src.application.novel.localization.log_ai_call", lambda *args, **kwargs: None)

    result = localize_metadata(novel_root, "demo", "vi", fields=("title",), report_root=report_root)
    assert result.usage is not None
    assert abs((result.usage.cost_usd or 0.0) - 0.10) < 1e-9

    summary = catalog.summarize(
        novel_root,
        "demo",
        progress_root=progress_root,
        report_root=report_root,
        target_language="vi",
    )
    assert summary.usage is not None
    assert summary.usage.cost_usd is not None
    assert abs(summary.usage.cost_usd - 0.10) < 1e-9


def test_estimate_uses_selected_sources_and_matching_runs(tmp_path: Path) -> None:
    from src.application.translation.estimate import estimate_batch, sample_settings
    from src.application.translation.models import TranslationRequest
    from src.config import Config
    from src.domain.chunking import estimate_token_count

    config = Config(translated_dir=str(tmp_path))
    request = TranslationRequest(novel="demo", target_language="vi", start_chapter=2, limit=1)
    source = paths.novel_input_dir(config, "demo")
    output = paths.novel_output_dir(config, "demo", "vi")
    source.mkdir(parents=True)
    output.mkdir()
    for number in (1, 2, 5):
        (source / f"chapter_{number}.txt").write_text("短文", encoding="utf-8")
    (output / "chapter_2.txt").write_text("Done", encoding="utf-8")
    count, inputs, outputs, samples = estimate_batch(config, request, tmp_path)
    assert (count, outputs, samples) == (1, estimate_token_count("短文"), 0)
    assert inputs > outputs
    report = paths.translation_report_path(config, "demo", 2, "vi", report_root=tmp_path / "reports")
    sample = dict(
        settings=sample_settings(config, request), source_tokens=outputs, chunks=1, prompt_tokens=200, completion_tokens=30
    )
    ReportStore().save(report, {"estimate_samples": [sample]})
    assert estimate_batch(config, request, tmp_path) == (1, 200, 30, 1)
    request.review = True
    _, _, review_outputs, review_samples = estimate_batch(config, request, tmp_path)
    assert review_samples == 0
    review_delta_short = review_outputs - outputs
    assert review_delta_short > 0

    long_text = "短文" * 100
    (source / "chapter_5.txt").write_text(long_text, encoding="utf-8")
    long_review_outputs = estimate_batch(config, request, tmp_path)[2]
    assert long_review_outputs - estimate_token_count(long_text) == review_delta_short

    request.summary = True
    assert estimate_batch(config, request, tmp_path)[2] > long_review_outputs
    request.end_chapter = 4
    assert estimate_batch(config, request, tmp_path) == (0, 0, 0, 0)

    openai_req = TranslationRequest(novel="demo", target_language="vi", provider="openai")
    a = sample_settings(Config(openai_base_url="https://gw1.example/v1/"), openai_req)
    b = sample_settings(Config(openai_base_url="https://gw1.example/v1"), openai_req)
    c = sample_settings(Config(openai_base_url="https://gw1.example/v1/chat/completions"), openai_req)
    d = sample_settings(Config(openai_base_url="https://gw2.example/v1"), openai_req)
    assert a == b == c
    assert a != d
