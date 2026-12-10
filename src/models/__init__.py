from __future__ import annotations

from dataclasses import dataclass, field
from typing import TypedDict

__all__ = [
    "ChapterLink",
    "NovelMetadata",
    "ChapterResult",
    "CrawlError",
    "CrawlResult",
    "CrawlProgress",
    "TranslationProfile",
    "TranslationState",
    "initial_state",
]


@dataclass(frozen=True)
class ChapterLink:
    title: str
    url: str


@dataclass(frozen=True)
class NovelMetadata:
    title: str
    author: str | None
    source_url: str
    site_name: str
    localized: dict[str, dict[str, str | None]] = field(default_factory=dict)
    localization_meta: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    illustration_url: str | None = None
    summary: str | None = None
    source_language: str | None = None


@dataclass(frozen=True)
class ChapterResult:
    index: int
    title: str
    source_url: str
    path: str
    skipped: bool = False


class CrawlError(TypedDict):
    index: int
    url: str
    error: str


@dataclass(frozen=True)
class CrawlResult:
    metadata: NovelMetadata
    chapters: list[ChapterResult]
    output_dir: str
    chapter_output_dir: str
    errors: list[CrawlError] = field(default_factory=list)
    cancelled: bool = False


@dataclass(frozen=True)
class CrawlProgress:
    current: int
    total: int
    status: str
    title: str
    source_url: str
    path: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class TranslationProfile:
    """Atomic metadata snapshot used to configure one translation run."""

    source_language: str
    genres: tuple[str, ...] = ()
    title: str = ""


# Re-export TranslationState and initial_state from the state module
# to preserve the original `from src.models import TranslationState` API.
from src.models.state import TranslationState, initial_state  # noqa: E402
