"""Translation quality-report persistence."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from src.domain.pricing import UsageSummary, merge_usage_summaries
from src.utils.files import write_text_atomic

_CHAPTER_REPORT_RE = re.compile(r"chapter_(\d+)\.json$")


def content_hash(content: str | bytes) -> str:
    """Return a stable fingerprint for report decisions tied to exact content."""
    payload = content if isinstance(content, bytes) else content.encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def issue_is_ignored(report: dict[str, Any], code: str, fingerprint: str) -> bool:
    """Return whether an issue was reviewed for the exact current content."""
    ignored = report.get("ignored_post_checks")
    if not isinstance(ignored, list):
        return False
    return any(
        isinstance(item, dict) and "key" not in item and item.get("code") == code and item.get("content_hash") == fingerprint
        for item in ignored
    )


def review_key_is_ignored(report: dict[str, Any], key: str, fingerprint: str) -> bool:
    """Return whether one granular post-check item was reviewed."""
    ignored = report.get("ignored_post_checks")
    if not isinstance(ignored, list):
        return False
    return any(isinstance(item, dict) and item.get("key") == key and item.get("content_hash") == fingerprint for item in ignored)


def post_check_review_key(code: str, detail: str) -> str:
    """Build a stable key for one granular post-check item."""
    return f"{code}:{content_hash(detail)[:16]}"


class ReportStore:
    """Persist per-chapter translation quality reports."""

    def save(self, path: Path, report: dict[str, Any]) -> None:
        write_text_atomic(path, self.serialize(report))

    def serialize(self, report: dict[str, Any]) -> str:
        return json.dumps(report, ensure_ascii=False, indent=2)

    def load(self, path: Path) -> dict[str, Any]:
        """Load a report defensively."""
        if not path.exists():
            return {}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError, OSError:
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def save_output_check(
        self,
        path: Path,
        *,
        issue_codes: list[str],
        content: str,
        usage: dict[str, Any] | None = None,
    ) -> None:
        """Record current-output warnings and clear any rejected candidate."""
        self.save(
            path,
            self.prepare_output_check(path, issue_codes=issue_codes, content=content, usage=usage),
        )

    def prepare_output_check(
        self,
        path: Path,
        *,
        issue_codes: list[str],
        content: str,
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build current-output warning state without publishing it."""
        report = self.load(path)
        fingerprint = content_hash(content)
        ignored = report.get("ignored_post_checks")
        retained = (
            [item for item in ignored if isinstance(item, dict) and item.get("content_hash") == fingerprint]
            if isinstance(ignored, list)
            else []
        )
        prepared: dict[str, Any] = {
            "manual_post_check_issues": list(dict.fromkeys(issue_codes)),
            "ignored_post_checks": retained,
            "issues": [],
            "candidate_translation": None,
            "partial": False,
            "failed_chunk_index": None,
            "total_chunks": None,
        }
        if isinstance(report.get("estimate_samples"), list):
            prepared["estimate_samples"] = report["estimate_samples"]
        merged_usage = _merge_usage_dicts(report.get("usage"), usage)
        if merged_usage is not None:
            prepared["usage"] = merged_usage
        return prepared

    def save_rejection(
        self,
        path: Path,
        *,
        issues: list[dict[str, str]],
        candidate_translation: str,
        partial: bool,
        failed_chunk_index: int,
        total_chunks: int,
        usage: dict[str, Any] | None = None,
    ) -> None:
        """Record a rejected attempt without replacing current-output state."""
        report = self.load(path)
        saved: dict[str, Any] = {
            "manual_post_check_issues": _string_list(report.get("manual_post_check_issues")),
            "ignored_post_checks": _dict_list(report.get("ignored_post_checks")),
            "issues": issues,
            "candidate_translation": candidate_translation,
            "partial": partial,
            "failed_chunk_index": failed_chunk_index,
            "total_chunks": total_chunks,
        }
        if isinstance(report.get("estimate_samples"), list):
            saved["estimate_samples"] = report["estimate_samples"]
        merged_usage = _merge_usage_dicts(report.get("usage"), usage)
        if merged_usage is not None:
            saved["usage"] = merged_usage
        self.save(path, saved)

    def prepare_usage(self, path: Path, usage: dict[str, Any] | None) -> dict[str, Any] | None:
        """Build the report dict at *path* with *usage* merged in, without writing to disk."""
        if not usage:
            return None
        report = self.load(path)
        merged_usage = _merge_usage_dicts(report.get("usage"), usage)
        if merged_usage is None:
            return None
        report["usage"] = merged_usage
        return report

    def record_usage(self, path: Path, usage: dict[str, Any] | None) -> None:
        """Merge *usage* into the report at *path* without altering other report fields."""
        prepared = self.prepare_usage(path, usage)
        if prepared is not None:
            self.save(path, prepared)

    def chapter_reports(self, directory: Path) -> Iterator[tuple[int, dict[str, Any]]]:
        try:
            entries = sorted(directory.iterdir())
        except OSError:
            return
        for entry in entries:
            match = _CHAPTER_REPORT_RE.fullmatch(entry.name)
            if match and entry.is_file():
                yield int(match.group(1)), self.load(entry)

    def load_chapter_usages(self, directory: Path) -> dict[int, UsageSummary]:
        """Load accumulated usage summaries keyed by chapter number from *directory*."""
        usages: dict[int, UsageSummary] = {}
        for chapter_number, report in self.chapter_reports(directory):
            usage = UsageSummary.from_dict(report.get("usage"))
            if usage is None or usage.is_empty:
                continue
            if chapter_number in usages:
                usages[chapter_number] = merge_usage_summaries(usages[chapter_number], usage)
            else:
                usages[chapter_number] = usage
        return usages

    def summarize_directory(self, directory: Path) -> UsageSummary | None:
        """Sum usage across all chapter reports and metadata localization in *directory*."""
        summaries: list[UsageSummary] = list(self.load_chapter_usages(directory).values())
        metadata_report = directory / "metadata.json"
        if metadata_report.is_file():
            metadata_usage = UsageSummary.from_dict(self.load(metadata_report).get("usage"))
            if metadata_usage is not None and not metadata_usage.is_empty:
                summaries.append(metadata_usage)
        if not summaries:
            return None
        merged = merge_usage_summaries(*summaries)
        return merged if not merged.is_empty else None

    def save_manual_check(
        self,
        path: Path,
        *,
        issue_codes: list[str],
        content: str,
    ) -> None:
        """Update the current manual-edit check while preserving the translation report."""
        report = self.load(path)
        fingerprint = content_hash(content)
        ignored = report.get("ignored_post_checks")
        if isinstance(ignored, list):
            report["ignored_post_checks"] = [
                item for item in ignored if isinstance(item, dict) and item.get("content_hash") == fingerprint
            ]
        report.update(
            {
                "manual_post_check_issues": issue_codes,
            }
        )
        self.save(path, report)

    def set_issue_ignored(
        self,
        path: Path,
        *,
        code: str,
        fragments: list[str],
        content: str,
        ignored: bool,
    ) -> None:
        """Set or clear a review decision for one issue on exact content."""
        report = self.load(path)
        decisions = report.get("ignored_post_checks")
        retained = (
            [item for item in decisions if isinstance(item, dict) and item.get("code") != code]
            if isinstance(decisions, list)
            else []
        )
        if ignored:
            retained.append(
                {
                    "code": code,
                    "fragments": fragments,
                    "content_hash": content_hash(content),
                    "reason": "manual_review",
                }
            )
        report.update(
            {
                "ignored_post_checks": retained,
            }
        )
        self.save(path, report)

    def set_issues_ignored(
        self,
        path: Path,
        *,
        issue_codes: list[str],
        content: str,
    ) -> None:
        """Set code-level review decisions for all current issues."""
        codes = list(dict.fromkeys(code for code in issue_codes if isinstance(code, str)))
        if not codes:
            return
        report = self.load(path)
        decisions = _dict_list(report.get("ignored_post_checks"))
        retained = [item for item in decisions if item.get("code") not in codes]
        fingerprint = content_hash(content)
        retained.extend(
            {
                "code": code,
                "content_hash": fingerprint,
                "reason": "manual_review",
            }
            for code in codes
        )
        report["ignored_post_checks"] = retained
        self.save(path, report)

    def set_review_ignored(
        self,
        path: Path,
        *,
        key: str,
        code: str,
        detail: str,
        content: str,
        ignored: bool,
    ) -> None:
        """Set or clear a granular review decision for exact content."""
        report = self.load(path)
        decisions = report.get("ignored_post_checks")
        retained = (
            [item for item in decisions if isinstance(item, dict) and item.get("key") != key]
            if isinstance(decisions, list)
            else []
        )
        if ignored:
            retained.append(
                {
                    "key": key,
                    "code": code,
                    "detail": detail,
                    "content_hash": content_hash(content),
                    "reason": "manual_review",
                }
            )
        report.update(
            {
                "ignored_post_checks": retained,
            }
        )
        self.save(path, report)


def _string_list(value: Any) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _dict_list(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _merge_usage_dicts(existing: Any, incoming: dict[str, Any] | None) -> dict[str, Any] | None:
    prev = UsageSummary.from_dict(existing)
    curr = UsageSummary.from_dict(incoming)
    if prev is None and curr is None:
        return None
    merged = merge_usage_summaries(prev, curr)
    return merged.to_dict() if not merged.is_empty else None
