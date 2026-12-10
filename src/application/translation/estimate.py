"""Read-only chapter workload estimates and calibration from published runs."""

from pathlib import Path

from src import paths
from src.application.translation.models import TranslationRequest
from src.application.translation.selection import select_chapters
from src.config import Config
from src.domain.chunking import estimate_token_count, split_into_chunks
from src.prompts import render_prompt
from src.services import chapters
from src.services.llm.openai import normalize_openai_base_url
from src.services.translation.checkpoints import CheckpointStore
from src.services.translation.reports import ReportStore
from src.services.translation.storage import TranslationStorage

_REVIEW_OUTPUT_PER_CHUNK = 150
_SUMMARY_OUTPUT_PER_CHAPTER = 200


def sample_settings(config: Config, request: TranslationRequest) -> dict[str, object]:
    provider = request.provider or config.llm_provider
    settings: dict[str, object] = {
        "provider": provider,
        "model": getattr(config, f"{provider}_model", ""),
        "review": request.review,
        "summary": request.summary,
        "source": request.source_language,
    }
    if provider == "openai":
        settings["base_url"] = normalize_openai_base_url(config.openai_base_url)
    return settings


def estimate_batch(config: Config, request: TranslationRequest, runtime: Path) -> tuple[int, int, int, int]:
    novel = request.novel
    target = request.target_language or config.target_language
    available = chapters.scan(paths.novel_input_dir(config, novel))
    translated = chapters.numbers(paths.novel_output_dir(config, novel, target))
    checkpoint = CheckpointStore().load(
        paths.translation_progress_path(config, novel, target, progress_root=runtime / "progress")
    )
    checkpoint["completed"] = sorted(translated)
    selected = select_chapters(request, available, translated, checkpoint)
    if not selected:
        return 0, 0, 0, 0

    source_tokens = chunk_count = 0
    storage = TranslationStorage()
    nonempty = 0
    for number in selected:
        source = chapters.deduplicate_leading_headings(storage.read(available[number]))
        if not source.strip():
            continue
        nonempty += 1
        _, body = chapters.split_leading_chapter_heading(source, number)
        chunks = split_into_chunks(body, config.chunk_size, overlap=0, mode=config.chunk_mode)
        source_tokens += estimate_token_count(source)
        chunk_count += len(chunks)

    # A baseline for repeated instructions and the source/draft shown to each stage.
    prompt_names = ["translate"]
    if request.review:
        prompt_names.append("review")
    overhead = sum(estimate_token_count(render_prompt(name, target_language=target)) for name in prompt_names)
    summary_overhead = estimate_token_count(render_prompt("summarize", target_language=target)) if request.summary else 0

    chapter_overhead = estimate_token_count(render_prompt("learn", target_language=target)) + summary_overhead

    def baseline(size: int, chunks: int, count: int) -> tuple[int, int]:
        inputs = size * (3 + 2 * int(request.review) + int(request.summary)) + chunks * overhead + count * chapter_overhead
        outputs = (
            size
            + chunks * _REVIEW_OUTPUT_PER_CHUNK * int(request.review)
            + count * _SUMMARY_OUTPUT_PER_CHAPTER * int(request.summary)
        )
        return inputs, outputs

    inputs, outputs = baseline(source_tokens, chunk_count, nonempty)
    directory = paths.translation_report_path(config, novel, 1, target, report_root=runtime / "reports").parent
    settings = sample_settings(config, request)
    samples = observed_in = observed_out = base_in = base_out = 0
    store = ReportStore()
    for _, report in store.chapter_reports(directory):
        history = report.get("estimate_samples")
        if not isinstance(history, list):
            continue
        for sample in history:
            if not isinstance(sample, dict) or sample.get("settings") != settings:
                continue
            values = [sample.get(key, 0) for key in ("source_tokens", "chunks", "prompt_tokens", "completion_tokens")]
            if not all(isinstance(value, int) and value > 0 for value in values):
                continue
            size, chunks_used, prompt, completion = values
            sample_in, sample_out = baseline(size, chunks_used, 1)
            base_in += sample_in
            base_out += sample_out
            observed_in += prompt
            observed_out += completion
            samples += 1
    if samples:
        inputs = round(inputs * observed_in / base_in)
        outputs = round(outputs * observed_out / base_out)
    return len(selected), inputs, outputs, samples
