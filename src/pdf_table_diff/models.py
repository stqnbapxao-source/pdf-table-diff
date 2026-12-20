"""Immutable values shared by the PDF adapter, row assembler and differ."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, TypeAlias

RowKey: TypeAlias = tuple[str, ...]


def normalize(name: str) -> str:
    """Normalize a column name for comparison, never a cell value.

    Args:
        name: Original header or user-supplied name.
    Returns:
        Case-folded name with whitespace collapsed.
    """
    return " ".join(name.casefold().split())


@dataclass(frozen=True, slots=True)
class PdfCellBox:
    """A cell fragment in PDF points measured from the top left.

    Args:
        page: One-based source page.
        x0: Left edge.
        top: Upper edge.
        x1: Right edge.
        bottom: Lower edge.
    """

    page: int
    x0: float
    top: float
    x1: float
    bottom: float


@dataclass(frozen=True, slots=True)
class ExtractedRow:
    """One physical or assembled row with original text and fragment locations.

    Args:
        page: One-based page on which the row starts.
        cells: Display header to string, including blank cells.
        boxes: Header to source boxes, in reading order.
    """

    page: int
    cells: Mapping[str, str]
    boxes: Mapping[str, tuple[PdfCellBox, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Copy mutable inputs into read-only mappings.

        Returns:
            None.
        """
        object.__setattr__(self, "cells", MappingProxyType(dict(self.cells)))
        boxes = {name: tuple(parts) for name, parts in self.boxes.items()}
        object.__setattr__(self, "boxes", MappingProxyType(boxes))


@dataclass(frozen=True, slots=True)
class PdfExtractionDiagnostics:
    """Evidence about the whole extraction or one page.

    Args:
        pages: One-based source page numbers.
        skipped_lines: Page-labelled summaries and boilerplate.
        warnings: Non-fatal checks, including arithmetic discrepancies.
        complete: Whether every page was confidently extracted.
    """

    pages: tuple[int, ...] = ()
    skipped_lines: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    complete: bool = True


@dataclass(frozen=True, slots=True)
class LogicalTable:
    """A table with a common ordered schema.

    Args:
        columns: Original display headers.
        rows: Rows in document order.
        diagnostics: Evidence for the extracted pages.
    """

    columns: tuple[str, ...]
    rows: tuple[ExtractedRow, ...]
    diagnostics: PdfExtractionDiagnostics = field(default_factory=PdfExtractionDiagnostics)


@dataclass(frozen=True, slots=True)
class RowKeyIssue:
    """An invalid key specification or row identity.

    Args:
        reason: Human-readable explanation.
        key: Offending key values, if available.
        pages: Pages containing the affected rows.
    """

    reason: str
    key: RowKey = ()
    pages: tuple[int, ...] = ()


class PdfReadError(Exception):
    """Input bytes or a local PDF could not be read or decoded.

    Args:
        message: Context for the underlying failure.
    """


class UnsupportedLayoutError(Exception):
    """The source cannot be represented as a complete table.

    Args:
        message: Description of the unsupported layout.
        diagnostics: Available page evidence.
    """

    def __init__(self, message: str, diagnostics: PdfExtractionDiagnostics | None = None) -> None:
        """Attach incomplete extraction evidence.

        Args:
            message: Error description.
            diagnostics: Evidence collected before rejection.
        Returns:
            None.
        """
        super().__init__(message)
        self.diagnostics = diagnostics or PdfExtractionDiagnostics(complete=False)


class KeyResolutionError(Exception):
    """A requested identity is missing, blank or ambiguous.

    Args:
        issue: Structured key failure.
    """

    def __init__(self, issue: RowKeyIssue) -> None:
        """Expose the reason through the normal exception interface.

        Args:
            issue: Details of the invalid key.
        Returns:
            None.
        """
        super().__init__(issue.reason)
        self.issue = issue


@dataclass(frozen=True, slots=True)
class CellDelta:
    """One verbatim cell change.

    Args:
        key: Composite identity in requested order.
        column: Original column name.
        before: Earlier value.
        after: Later value.
        before_page: Earlier page.
        after_page: Later page.
        line: Original printed line identifier, if available.
    """

    key: RowKey
    column: str
    before: str
    after: str
    before_page: int
    after_page: int
    line: str | None = None


@dataclass(frozen=True, slots=True)
class DiffResult:
    """Disjoint content categories with relocations indexed separately.

    Args:
        key_columns: Resolved key headers.
        added: New rows indexed by identity.
        removed: Disappeared rows indexed by identity.
        changed: Cell changes grouped by identity.
        unchanged: Equal identities, including relocations.
        moved_pages: Equal rows whose starting page changed.
        notes: Source-labelled diagnostics.
    """

    key_columns: tuple[str, ...]
    added: Mapping[RowKey, ExtractedRow]
    removed: Mapping[RowKey, ExtractedRow]
    changed: Mapping[RowKey, tuple[CellDelta, ...]]
    unchanged: tuple[RowKey, ...]
    moved_pages: Mapping[RowKey, tuple[int, int]]
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Detach the result from temporary mutable indexes.

        Returns:
            None.
        """
        for name in ("added", "removed", "changed", "moved_pages"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))

    @property
    def cell_deltas(self) -> tuple[CellDelta, ...]:
        """Flatten changes in document and column order.

        Returns:
            All changed cells.
        """
        return tuple(delta for group in self.changed.values() for delta in group)

    @property
    def has_changes(self) -> bool:
        """Check for content differences.

        Returns:
            True for additions, removals or edits.
        """
        return bool(self.added or self.removed or self.changed)

    @property
    def summary(self) -> dict[str, int]:
        """Count rows separately from cell deltas.

        Returns:
            Before and after totals and category counts.
        """
        common = len(self.unchanged) + len(self.changed)
        return {
            "before_items": common + len(self.removed),
            "after_items": common + len(self.added),
            "unchanged": len(self.unchanged),
            "changed": len(self.changed),
            "changed_cells": len(self.cell_deltas),
            "added": len(self.added),
            "removed": len(self.removed),
            "page_relocations": len(self.moved_pages),
        }
