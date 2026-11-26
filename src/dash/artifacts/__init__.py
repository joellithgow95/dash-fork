"""Versioned artifacts backed by the built-in `artifacts` git hub."""

import re
import secrets
from enum import StrEnum
from pathlib import PurePosixPath

from dash.files import DEFAULT_FILES_MAX_BYTES, media_info

MAX_CONTENT_CHARS = 1_000_000
MAX_LANGUAGE_CHARS = 40
MAX_SUMMARY_CHARS = 300
MAX_TITLE_CHARS = 200
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
DEFAULT_HUB = "artifacts"

ARTIFACT_ID = re.compile(r"[a-z0-9][a-z0-9_-]{1,79}")
NON_SLUG = re.compile(r"[^a-z0-9]+")

ARTIFACT_HINT = (
    "Use artifacts for substantial, self-contained outputs that belong beside the chat rather "
    "than buried in scrollback: plans, proposals, specifications, interactive HTML/CSS/JS "
    "explainers or visualizations, SVG diagrams, structured tables (CSV/JSON), long code "
    "listings, images and PDFs. Call create_artifact for a new artifact and update_artifact to "
    "revise an existing one by id. Do not duplicate the full artifact body in your chat reply; "
    "summarize what you created or changed instead."
)


class ArtifactKind(StrEnum):
    """Supported artifact formats."""

    CODE = "code"
    CSV = "csv"
    FILE = "file"
    HTML = "html"
    IMAGE = "image"
    JSON = "json"
    MARKDOWN = "markdown"
    PDF = "pdf"
    SVG = "svg"


TEXT_KINDS = frozenset(
    {
        ArtifactKind.CODE,
        ArtifactKind.CSV,
        ArtifactKind.HTML,
        ArtifactKind.JSON,
        ArtifactKind.MARKDOWN,
        ArtifactKind.SVG,
    }
)

EXTENSIONS: dict[ArtifactKind, str] = {
    ArtifactKind.CODE: "txt",
    ArtifactKind.CSV: "csv",
    ArtifactKind.FILE: "bin",
    ArtifactKind.HTML: "html",
    ArtifactKind.IMAGE: "png",
    ArtifactKind.JSON: "json",
    ArtifactKind.MARKDOWN: "md",
    ArtifactKind.PDF: "pdf",
    ArtifactKind.SVG: "svg",
}

LANGUAGE_EXTENSIONS: dict[str, str] = {
    "bash": "sh",
    "css": "css",
    "go": "go",
    "html": "html",
    "javascript": "js",
    "js": "js",
    "json": "json",
    "python": "py",
    "py": "py",
    "rust": "rs",
    "sh": "sh",
    "shell": "sh",
    "sql": "sql",
    "ts": "ts",
    "typescript": "ts",
    "yaml": "yaml",
    "yml": "yml",
}


def new_artifact_id(title: str) -> str:
    """Return a short URL-safe artifact id derived from the title plus a random suffix."""
    slug = NON_SLUG.sub("-", title.lower()).strip("-")[:32].rstrip("-") or "artifact"
    return f"{slug}-{secrets.token_hex(4)}"


def artifact_extension(kind: ArtifactKind, language: str | None = None) -> str:
    """Return the file extension for the given kind and optional language."""
    if kind == ArtifactKind.CODE and language:
        return LANGUAGE_EXTENSIONS.get(language.strip().lower(), "txt")
    return EXTENSIONS[kind]


def derive_filename(title: str, kind: ArtifactKind, language: str | None = None) -> str:
    """Return a clean filename for an inline artifact derived from its title and kind."""
    slug = NON_SLUG.sub("-", title.lower()).strip("-")[:48].rstrip("-") or "artifact"
    ext = artifact_extension(kind, language)
    return f"{slug}.{ext}"


def kind_from_filename(filename: str) -> tuple[ArtifactKind, str | None]:
    """Derive `(ArtifactKind, language)` from a file name using the files extension allowlist."""
    info = media_info(PurePosixPath(filename).name)
    return ArtifactKind(info.kind), info.language


__all__ = [
    "ARTIFACT_HINT",
    "ARTIFACT_ID",
    "DEFAULT_FILES_MAX_BYTES",
    "DEFAULT_HUB",
    "DEFAULT_LIMIT",
    "MAX_CONTENT_CHARS",
    "MAX_LANGUAGE_CHARS",
    "MAX_LIMIT",
    "MAX_SUMMARY_CHARS",
    "MAX_TITLE_CHARS",
    "TEXT_KINDS",
    "ArtifactKind",
    "artifact_extension",
    "derive_filename",
    "kind_from_filename",
    "new_artifact_id",
]
