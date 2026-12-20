"""Multi-page borderless PDF invoice and schedule table diffing toolkit."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .diff import TableDiffer
from .extractor import PdfPlumberExtractor
from .models import (
    CellDelta,
    DiffResult,
    ExtractedRow,
    KeyResolutionError,
    LogicalTable,
    PdfExtractionDiagnostics,
    PdfReadError,
    UnsupportedLayoutError,
)
from .rows import InvoiceRowAssembler

if TYPE_CHECKING:
    from .cli import DiffCommand, main

__version__ = "0.1.2"


def __getattr__(name: str) -> Any:
    """Lazily expose CLI entry points so `python -m pdf_table_diff.cli` avoids runpy warnings.

    Args:
        name: Attribute requested from package namespace.
    Returns:
        Exported CLI symbol matching `name`.
    Raises:
        AttributeError: If `name` is not exported by `pdf_table_diff`.
    """
    if name in {"DiffCommand", "main"}:
        from .cli import DiffCommand, main

        return DiffCommand if name == "DiffCommand" else main
    raise AttributeError(f"module 'pdf_table_diff' has no attribute {name!r}")


__all__ = [
    "__version__",
    "CellDelta",
    "DiffCommand",
    "DiffResult",
    "ExtractedRow",
    "InvoiceRowAssembler",
    "KeyResolutionError",
    "LogicalTable",
    "PdfExtractionDiagnostics",
    "PdfPlumberExtractor",
    "PdfReadError",
    "TableDiffer",
    "UnsupportedLayoutError",
    "main",
]
