"""Batch translation orchestration and canonical entry point."""

from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from threading import Event
from typing import Protocol, cast

from src import paths
from src.application import config as app_config
from src.application.errors import (
    ApplicationValidationError,
    OperationCancelledError,
    PersistenceError,
    ResourceNotFoundError,
)
from src.application.genres import normalize_genres
from src.application.locks import novel_lock
from src.application.progress import ProgressEvent
from src.application.translation.chapter import TranslationGraph, translate_chapter
from src.application.translation.estimate import sample_settings
from src.application.translation.models import TranslationRequest, TranslationResult
from src.application.translation.selection import select_chapters
from src.application.translation.validation import apply_request_overrides, validate_provider
from src.config import Config
from src.domain.chunking import estimate_token_count
from src.domain.language import normalize_source_language
from src.graph.builder import TranslationQualityError, build_graph
from src.models import TranslationProfile
from src.prompts import prompt_cache_scope
from src.services import chapters as chapter_utils
from src.services.genres import genre_cache_scope
from src.services.llm.cancellation import GenerationCancelledError, cancellation_scope
from src.services.llm.factory import reset_llm
from src.services.llm.usage import usage_scope
from src.services.logger import log_error
from src.services.metadata import load_translation_profile
from src.services.rules import rule_snapshot_scope
from src.services.translation.checkpoints import CheckpointStore
from src.services.translation.publisher import ChapterPublication, ChapterPublisher, PublicationError
from src.services.translation.reports import ReportStore
from src.services.translation.storage import TranslationStorage


class GraphFactory(Protocol):
    def __call__(self, review: bool, summary: bool) -> TranslationGraph: ...


def close_translation_provider() -> None:
    """Best-effort cleanup for an adapter ending its translation lifecycle."""
    with suppress(Exception):
        reset_llm()


@dataclass
class TranslationWorkflow:
    """Coordinate translation collaborators without owning their persistence."""

    config: Config
    storage: TranslationStorage
    checkpoints: CheckpointStore
    reports: ReportStore
    graph_factory: GraphFactory
    profile_loader: Callable[[str], TranslationProfile]
    progress_root: Path | None = None
    report_root: Path | None = None
    transaction_root: Path | None = None
    publisher: ChapterPublisher | None = None
    clock: Callable[[], float] = time.time

    def run(
        self,
        request: TranslationRequest,
        *,
        progress_callback: Callable[[ProgressEvent], None] | None = None,
        cancel_event: Event | None = None,
    ) -> TranslationResult:
        started_at = self.clock()
        novel = request.novel
        target = apply_request_overrides(self.config, request)
        input_dir = paths.novel_input_dir(self.config, novel)
        output_dir = paths.novel_output_dir(self.config, novel, target)
        checkpoint_path = paths.translation_progress_path(
            self.config,
            novel,
            target,
            progress_root=self.progress_root,
        )
        report_dir = paths.translation_report_path(
            self.config,
            novel,
            1,
            target,
            report_root=self.report_root,
        ).parent
        transaction_dir = paths.translation_transaction_dir(
            novel,
            target,
            transaction_root=self.transaction_root,
        )

        if not self.storage.directory_exists(input_dir):
            raise ResourceNotFoundError(f"Input directory not found: {input_dir}")
        chapters = self.storage.scan(input_dir)
        if not chapters:
            raise ResourceNotFoundError(f"No chapter files found in {input_dir}")

        if request.dry_run:
            translated_numbers = self.storage.translated_numbers(output_dir)
            checkpoint = self.checkpoints.load(checkpoint_path)
            checkpoint["completed"] = sorted(translated_numbers)
            selected = select_chapters(
                request,
                chapters,
                translated_numbers,
                checkpoint,
            )
            self._emit(
                progress_callback,
                ProgressEvent(
                    kind="dry_run",
                    novel=novel,
                    total=len(chapters),
                    current=len(selected),
                    message=f"{len(selected)} of {len(chapters)} chapters would be translated",
                ),
            )
            return TranslationResult(
                novel=novel,
                total=len(selected),
                success=0,
                failed=0,
                skipped=True,
                dry_run=True,
                chapters_attempted=list(selected),
                failures=[],
                started_at=started_at,
                finished_at=self.clock(),
            )

        publisher = self.publisher or ChapterPublisher(self.storage, self.reports, self.checkpoints)
        try:
            publisher.recover(
                output_dir=output_dir,
                report_dir=report_dir,
                progress_path=checkpoint_path,
                transaction_dir=transaction_dir,
            )
        except PublicationError as error:
            raise PersistenceError(f"Could not recover interrupted publication for {novel!r}.") from error

        translated_numbers = self.storage.translated_numbers(output_dir)
        checkpoint = self.checkpoints.load(checkpoint_path)
        checkpoint["completed"] = sorted(translated_numbers)
        selected = select_chapters(
            request,
            chapters,
            translated_numbers,
            checkpoint,
        )

        if not selected:
            self._emit(
                progress_callback,
                ProgressEvent(kind="skipped", novel=novel, total=len(chapters), current=len(chapters)),
            )
            return TranslationResult(
                novel=novel,
                total=0,
                success=0,
                failed=0,
                skipped=True,
                dry_run=False,
                chapters_attempted=[],
                failures=[],
                started_at=started_at,
                finished_at=self.clock(),
            )

        self._check_cancel(cancel_event)
        validate_provider(self.config)

        total = len(selected)
        self._emit(
            progress_callback,
            ProgressEvent(
                kind="started",
                novel=novel,
                current=0,
                total=total,
                message=f"{len(chapters)} chapters found, {total} to translate",
            ),
        )

        requested_source_language = normalize_source_language(request.source_language)
        try:
            profile = self.profile_loader(novel)
        except ValueError as error:
            raise ApplicationValidationError(str(error)) from error
        metadata_source_language = normalize_source_language(profile.source_language)
        source_language = requested_source_language or metadata_source_language
        stored_genres = list(profile.genres)
        if stored_genres and requested_source_language and requested_source_language != metadata_source_language:
            raise ApplicationValidationError("Translation source-language override does not match the novel metadata genres.")
        genres = normalize_genres(source_language, stored_genres)
        title_catalog = {number: chapter_utils.read_title(path, f"Chapter {number}") for number, path in chapters.items()}
        graph = self.graph_factory(request.review, request.summary)
        success_count = 0
        failures: list[int] = []
        attempted: list[int] = []
        cancelled = False

        with usage_scope(propagate=False) as run_usage_acc:
            for chapter_number in selected:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break

                chapter_path = chapters[chapter_number]
                file_size, source_size, size_unit = self._source_size(chapter_path)
                done_count = success_count + len(failures)
                self._emit(
                    progress_callback,
                    ProgressEvent(
                        kind="chapter_started",
                        novel=novel,
                        current=done_count,
                        total=total,
                        chapter=chapter_number,
                        pct=round(done_count / total * 100, 2),
                        extra={"file_size": file_size, "source_size": source_size, "size_unit": size_unit},
                    ),
                )

                with usage_scope() as chapter_usage_acc:
                    report_path = paths.translation_report_path(
                        self.config,
                        novel,
                        chapter_number,
                        target,
                        report_root=self.report_root,
                    )
                    usage_persisted = False

                    def persist_unrecorded_usage(
                        *,
                        active_report_path: Path = report_path,
                    ) -> None:
                        nonlocal usage_persisted
                        if usage_persisted:
                            return
                        snapshot = chapter_usage_acc.snapshot()
                        if snapshot.is_empty:
                            return
                        self.reports.record_usage(active_report_path, snapshot.to_dict())
                        usage_persisted = True

                    try:
                        published_checkpoint: dict[str, list[int]] | None = None

                        sample: dict[str, int] = {}

                        def publish(
                            content: str,
                            issue_codes: list[str],
                            *,
                            active_report_path: Path = report_path,
                            active_chapter: int = chapter_number,
                            active_sample: dict[str, int] = sample,
                            active_checkpoint: dict[str, list[int]] = checkpoint,
                        ) -> None:
                            nonlocal published_checkpoint, usage_persisted
                            chapter_snapshot = chapter_usage_acc.snapshot()
                            usage_payload = chapter_snapshot.to_dict() if not chapter_snapshot.is_empty else None
                            report = self.reports.prepare_output_check(
                                active_report_path,
                                issue_codes=issue_codes,
                                content=content,
                                usage=usage_payload,
                            )
                            if (
                                chapter_snapshot.prompt_tokens
                                and chapter_snapshot.completion_tokens
                                and active_sample.get("chunks")
                            ):
                                settings = sample_settings(self.config, request)
                                existing_samples = report.get("estimate_samples")
                                samples = [
                                    item
                                    for item in (existing_samples if isinstance(existing_samples, list) else [])
                                    if isinstance(item, dict) and item.get("settings") != settings
                                ]
                                samples.append(
                                    {
                                        **active_sample,
                                        "settings": settings,
                                        "prompt_tokens": chapter_snapshot.prompt_tokens,
                                        "completion_tokens": chapter_snapshot.completion_tokens,
                                    }
                                )
                                report["estimate_samples"] = samples[-10:]
                            published_checkpoint = publisher.publish(
                                ChapterPublication(
                                    chapter=active_chapter,
                                    output_dir=output_dir,
                                    report_path=active_report_path,
                                    progress_path=checkpoint_path,
                                    transaction_dir=transaction_dir,
                                    content=content,
                                    report=report,
                                    checkpoint=active_checkpoint,
                                    usage=usage_payload,
                                )
                            )
                            usage_persisted = True

                        ok, output_chars, elapsed, new_terms = translate_chapter(
                            chapter_path,
                            novel=novel,
                            chapter=chapter_number,
                            source_language=source_language,
                            target_language=target,
                            genres=genres,
                            title_catalog=title_catalog,
                            novel_title=profile.title,
                            graph=graph,
                            storage=self.storage,
                            publish=publish,
                            sample=sample,
                            clock=self.clock,
                            cancel_event=cancel_event,
                        )
                    except OperationCancelledError, GenerationCancelledError:
                        persist_unrecorded_usage()
                        cancelled = True
                        break
                    except TranslationQualityError as error:
                        rejected_usage = chapter_usage_acc.snapshot()
                        self.reports.save_rejection(
                            report_path,
                            issues=[
                                {
                                    "key": f"rejected:{index}:{code}",
                                    "code": code,
                                    "severity": "error",
                                    "message": error.feedback,
                                }
                                for index, code in enumerate(error.issue_codes)
                            ],
                            candidate_translation=error.candidate_translation,
                            partial=error.failed_chunk_index < error.total_chunks - 1,
                            failed_chunk_index=error.failed_chunk_index,
                            total_chunks=error.total_chunks,
                            usage=rejected_usage.to_dict() if not rejected_usage.is_empty else None,
                        )
                        usage_persisted = True
                        run_snapshot = run_usage_acc.snapshot()
                        self._record_failure(
                            checkpoint,
                            checkpoint_path,
                            failures,
                            attempted,
                            chapter_number,
                            error,
                            progress_callback,
                            success_count,
                            total,
                            novel,
                            usage=rejected_usage.to_dict() if not rejected_usage.is_empty else None,
                            run_usage=run_snapshot.to_dict() if not run_snapshot.is_empty else None,
                        )
                        if cancel_event is not None and cancel_event.is_set():
                            cancelled = True
                            break
                        continue
                    except PublicationError as error:
                        log_error(
                            f"Publication failed for chapter {chapter_number}",
                            error,
                            chapter=chapter_number,
                            novel=novel,
                        )
                        raise PersistenceError(
                            f"Could not safely publish chapter {chapter_number}; recovery is required."
                        ) from error
                    except Exception as error:  # noqa: BLE001 - record and continue
                        persist_unrecorded_usage()
                        failed_usage = chapter_usage_acc.snapshot()
                        run_snapshot = run_usage_acc.snapshot()
                        self._record_failure(
                            checkpoint,
                            checkpoint_path,
                            failures,
                            attempted,
                            chapter_number,
                            error,
                            progress_callback,
                            success_count,
                            total,
                            novel,
                            usage=failed_usage.to_dict() if not failed_usage.is_empty else None,
                            run_usage=run_snapshot.to_dict() if not run_snapshot.is_empty else None,
                        )
                        if cancel_event is not None and cancel_event.is_set():
                            cancelled = True
                            break
                        continue

                    attempted.append(chapter_number)
                    if ok:
                        if published_checkpoint is None:
                            raise PersistenceError(f"Chapter {chapter_number} completed without publication state.")
                        checkpoint = published_checkpoint
                        success_count += 1
                    else:
                        persist_unrecorded_usage()
                        failures.append(chapter_number)
                        checkpoint.setdefault("failed", []).append(chapter_number)
                        self.checkpoints.save(checkpoint_path, checkpoint)

                    post_count = success_count + len(failures)
                    output_size, output_unit = self._output_size(output_dir, chapter_number, output_chars, ok)
                    chapter_snapshot = chapter_usage_acc.snapshot()
                    run_snapshot = run_usage_acc.snapshot()
                    chapter_extra: dict[str, object] = {
                        "ok": ok,
                        "elapsed": round(elapsed, 3),
                        "chars_out": output_chars,
                        "output_size": output_size,
                        "size_unit": output_unit,
                        "new_terms": new_terms,
                    }
                    if not chapter_snapshot.is_empty:
                        chapter_extra["usage"] = chapter_snapshot.to_dict()
                    if not run_snapshot.is_empty:
                        chapter_extra["run_usage"] = run_snapshot.to_dict()
                    self._emit(
                        progress_callback,
                        ProgressEvent(
                            kind="chapter_completed" if ok else "chapter_failed",
                            novel=novel,
                            current=post_count,
                            total=total,
                            chapter=chapter_number,
                            pct=round(post_count / total * 100, 2),
                            extra=chapter_extra,
                        ),
                    )
                    if cancel_event is not None and cancel_event.is_set():
                        cancelled = True
                        break

        run_usage = run_usage_acc.snapshot()
        self._emit(
            progress_callback,
            ProgressEvent(
                kind=("completed" if not cancelled and not failures else ("cancelled" if cancelled else "degraded")),
                novel=novel,
                current=len(attempted),
                total=total,
                extra={"run_usage": run_usage.to_dict()} if not run_usage.is_empty else {},
            ),
        )
        return TranslationResult(
            novel=novel,
            total=total,
            success=success_count,
            failed=len(failures),
            skipped=False,
            dry_run=False,
            chapters_attempted=attempted,
            failures=failures,
            started_at=started_at,
            finished_at=self.clock(),
            cancelled=cancelled,
            usage=run_usage if not run_usage.is_empty else None,
        )

    def _record_failure(
        self,
        checkpoint: dict,
        checkpoint_path: Path,
        failures: list[int],
        attempted: list[int],
        chapter_number: int,
        error: Exception,
        progress_callback: Callable[[ProgressEvent], None] | None,
        success_count: int,
        total: int,
        novel: str,
        *,
        usage: dict[str, object] | None = None,
        run_usage: dict[str, object] | None = None,
    ) -> None:
        failures.append(chapter_number)
        attempted.append(chapter_number)
        checkpoint.setdefault("failed", []).append(chapter_number)
        self.checkpoints.save(checkpoint_path, checkpoint)
        log_error(
            f"Translation failed for chapter {chapter_number}",
            error,
            chapter=chapter_number,
            novel=novel,
        )
        post_count = success_count + len(failures)
        extra: dict[str, object] = {"error": str(error)}
        if usage is not None:
            extra["usage"] = usage
        if run_usage is not None:
            extra["run_usage"] = run_usage
        self._emit(
            progress_callback,
            ProgressEvent(
                kind="chapter_failed",
                novel=novel,
                current=post_count,
                total=total,
                chapter=chapter_number,
                pct=round(post_count / total * 100, 2),
                extra=extra,
            ),
        )

    def _source_size(self, chapter_path: Path) -> tuple[int, int, str]:
        try:
            source = self.storage.read(chapter_path)
            file_size = len(source)
            source_size = estimate_token_count(source) if self.config.chunk_mode == "tokens" else file_size
        except OSError:
            file_size = 0
            source_size = 0
        unit = "tokens" if self.config.chunk_mode == "tokens" else "chars"
        return file_size, source_size, unit

    def _output_size(
        self,
        output_dir: Path,
        chapter: int,
        output_chars: int,
        succeeded: bool,
    ) -> tuple[int, str]:
        if succeeded and self.config.chunk_mode == "tokens":
            try:
                return estimate_token_count(self.storage.read_translation(output_dir, chapter)), "tokens"
            except OSError:
                pass
        return output_chars, "chars"

    @staticmethod
    def _emit(callback: Callable[[ProgressEvent], None] | None, event: ProgressEvent) -> None:
        if callback is not None:
            with suppress(Exception):
                callback(event)

    @staticmethod
    def _check_cancel(cancel_event: Event | None) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise OperationCancelledError("Translation cancelled.")


def run_translation(
    request: TranslationRequest,
    *,
    progress_callback: Callable[[ProgressEvent], None] | None = None,
    cancel_event: Event | None = None,
    progress_root: Path | None = None,
    report_root: Path | None = None,
    transaction_root: Path | None = None,
    lock_dir: Path | None = None,
) -> TranslationResult:
    """Construct default collaborators and run one locked translation batch."""
    with (
        novel_lock(request.novel, lock_dir=lock_dir),
        cancellation_scope(cancel_event),
        genre_cache_scope(),
        rule_snapshot_scope(),
        prompt_cache_scope(),
    ):
        config = app_config.get_config()
        workflow = TranslationWorkflow(
            config=config,
            storage=TranslationStorage(),
            checkpoints=CheckpointStore(),
            reports=ReportStore(),
            graph_factory=cast(
                GraphFactory,
                partial(
                    build_graph,
                    address_chunk_size=config.chunk_size,
                    address_chunk_overlap=config.chunk_overlap,
                    address_chunk_mode=config.chunk_mode,
                ),
            ),
            profile_loader=load_translation_profile,
            progress_root=progress_root,
            report_root=report_root,
            transaction_root=transaction_root,
        )
        return workflow.run(
            request,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
