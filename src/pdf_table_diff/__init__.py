"""Multi-page borderless PDF invoice and schedule table diffing toolkit."""

from .cli import DiffCommand, main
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

__version__ = "0.1.0"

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
