"""Assemble page bands, resolve exact row identities and check arithmetic."""

from __future__ import annotations

import re
from dataclasses import replace
from decimal import Decimal, InvalidOperation, localcontext
from typing import Iterable, Sequence

from .models import (
    ExtractedRow, KeyResolutionError, LogicalTable, PdfExtractionDiagnostics,
    RowKey, RowKeyIssue, UnsupportedLayoutError, normalize,
)

DESCRIPTIONS = {"description", "desc", "details", "item description", "product description"}
QUANTITIES = {"qty", "quantity", "hours", "units"}
PRICES = {"unit price", "unit cost", "price", "rate"}
AMOUNTS = {"amount", "line total", "total", "extended price"}
NUMERIC = QUANTITIES | PRICES | AMOUNTS | {"discount", "tax", "cost", "balance", "value"}
IDENTIFIERS = {
    "line", "line no", "line number", "no", "#", "item", "item no", "sku", "code",
    "part", "part no", "part number", "id", "item code", "product code", "ref",
}
_NUMBER = re.compile(r"([+-]?)[$€£¥]?((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)")
_CURRENCY_ONLY = re.compile(
    r"^[+\-−]?\s*(?:(?:[$€£¥₹]|USD|EUR|GBP|CAD|AUD|CHF|JPY)\s*)?\d[\d.,'’]*"
    r"(?:\s*(?:[$€£¥₹]|USD|EUR|GBP|CAD|AUD|CHF|JPY|%))?$",
    re.I,
)


def label(name: str) -> str:
    """Identify a header's semantic role independently of key matching.

    Args:
        name: Display header.
    Returns:
        Normalized vocabulary label without trailing punctuation.
    """
    return normalize(name).rstrip(".:#% ") or normalize(name)


def _decimal(text: str) -> Decimal | None:
    """Parse unambiguous dot-decimal prices and quantities for diagnostics.

    Args:
        text: Verbatim cell text.
    Returns:
        A finite decimal or None for unrecognized formats.
    """
    value = text.strip().replace(" ", "")
    negative = value.startswith("(") and value.endswith(")")
    match = _NUMBER.fullmatch(value[1:-1] if negative else value)
    if not match or (negative and match[1]):
        return None
    try:
        return Decimal(("-" if negative else match[1]) + match[2].replace(",", ""))
    except InvalidOperation:
        return None


class InvoiceRowAssembler:
    """Combine compatible pages and validate identities without type coercion.

    Args:
        check_arithmetic: Enable informational quantity times price checks.
    """

    def __init__(self, check_arithmetic: bool = True) -> None:
        """Configure the optional diagnostic.

        Args:
            check_arithmetic: Whether to check row arithmetic.
        Returns:
            None.
        """
        self.check_arithmetic = check_arithmetic

    @staticmethod
    def resolve_key(columns: Sequence[str], key: str | Sequence[str]) -> tuple[str, ...]:
        """Match case and whitespace normalized names only.

        Args:
            columns: Display headers.
            key: Comma-separated names or an ordered sequence of names.
        Returns:
            Display names in requested order.
        Raises:
            KeyResolutionError: A key name is missing, blank or repeated.
        """
        names = key.split(",") if isinstance(key, str) else key
        requested = tuple(map(normalize, names))
        if not requested or not all(requested) or len(set(requested)) != len(requested):
            raise KeyResolutionError(RowKeyIssue("Key columns must be nonempty and distinct"))
        lookup = {normalize(name): name for name in columns}
        if len(lookup) != len(columns):
            raise KeyResolutionError(RowKeyIssue("Ambiguous duplicate column names"))
        missing = [name for name in requested if name not in lookup]
        if missing:
            raise KeyResolutionError(RowKeyIssue(f"Missing key column(s) {', '.join(missing)}"))
        return tuple(lookup[name] for name in requested)

    @classmethod
    def index(cls, table: LogicalTable, key: str | Sequence[str]) -> dict[RowKey, ExtractedRow]:
        """Build a unique ordered index without discarding any row.

        Args:
            table: Assembled logical table.
            key: Required key names.
        Returns:
            Identity tuples mapped to rows.
        Raises:
            KeyResolutionError: Missing columns, empty values or duplicate tuples.
        """
        names = cls.resolve_key(table.columns, key)
        result: dict[RowKey, ExtractedRow] = {}
        for row in table.rows:
            values = tuple(row.cells.get(name, "") for name in names)
            if any(not value.strip() for value in values):
                raise KeyResolutionError(RowKeyIssue(
                    f"Blank key {values!r} on page {row.page}", values, (row.page,)
                ))
            if values in result:
                pages = (result[values].page, row.page)
                raise KeyResolutionError(RowKeyIssue(
                    f"Duplicate key {values!r} on pages {pages[0]} and {pages[1]}", values, pages
                ))
            result[values] = row
        return result

    def assemble(
        self, pages: Iterable[LogicalTable] | LogicalTable, key: str | Sequence[str] | None = None
    ) -> LogicalTable:
        """Stitch repeated headers, retaining the first page's spelling.

        Args:
            pages: Physical page tables in source order.
            key: Optional identity to validate after folding.
        Returns:
            Complete table with source evidence and diagnostic notes.
        Raises:
            UnsupportedLayoutError: Incomplete, incompatible or ambiguous input.
            KeyResolutionError: Invalid requested identity.
        """
        parts = (pages,) if isinstance(pages, LogicalTable) else tuple(pages)
        if not parts or not parts[0].columns:
            raise UnsupportedLayoutError("No table to assemble")
        columns = parts[0].columns
        schema = tuple(map(normalize, columns))
        if not all(schema) or len(set(schema)) != len(schema):
            raise UnsupportedLayoutError("Empty or ambiguous table headers")
        rows: list[ExtractedRow] = []
        for page in parts:
            if not page.diagnostics.complete or not page.rows:
                raise UnsupportedLayoutError("Incomplete page extraction", replace(
                    page.diagnostics, complete=False
                ))
            if tuple(map(normalize, page.columns)) != schema:
                raise UnsupportedLayoutError(f"Incompatible headers on page {page.rows[0].page}")
            rename = dict(zip(page.columns, columns, strict=True))
            for band in page.rows:
                if band.cells.keys() != rename.keys() or not band.boxes.keys() <= rename.keys():
                    raise UnsupportedLayoutError(f"Incomplete row schema on page {band.page}")
                row = ExtractedRow(
                    band.page,
                    {new: band.cells[old] for old, new in rename.items()},
                    {rename[name]: boxes for name, boxes in band.boxes.items()},
                )
                self._append(rows, row)
        warnings = [note for part in parts for note in part.diagnostics.warnings]
        if self.check_arithmetic:
            warnings.extend(self._arithmetic(columns, rows))
        diagnostics = PdfExtractionDiagnostics(
            pages=tuple(p for part in parts for p in part.diagnostics.pages),
            skipped_lines=tuple(s for part in parts for s in part.diagnostics.skipped_lines),
            warnings=tuple(dict.fromkeys(warnings)),
        )
        table = LogicalTable(columns, tuple(rows), diagnostics)
        if key is not None:
            self.index(table, self.resolve_key(columns, key))
        return table

    @staticmethod
    def _is_prose_fragment(text: str) -> bool:
        """Return True for prose descriptions rather than currency-qualified numbers.

        Args:
            text: Isolated description band text.
        Returns:
            True when text contains non-currency words.
        """
        stripped = text.strip()
        if not stripped or _CURRENCY_ONLY.fullmatch(stripped):
            return False
        return any(ch.isalpha() for ch in stripped)

    @classmethod
    def _append(cls, rows: list[ExtractedRow], row: ExtractedRow) -> None:
        """Join isolated prose fragments independently of diff keys and reject unkeyed numeric bands.

        Args:
            rows: Accumulator of logical rows.
            row: Current physical band.
        Returns:
            None.
        Raises:
            UnsupportedLayoutError: Orphaned prose, currency-only fragment, or unkeyed numeric row.
        """
        filled = [name for name, value in row.cells.items() if value.strip()]
        roles = {label(name) for name in filled}
        id_cols = [col for col in row.cells if label(col) in IDENTIFIERS]
        has_identifier = any(row.cells[col].strip() for col in id_cols)
        isolated = len(filled) == 1 and bool(roles & DESCRIPTIONS)
        if isolated:
            name = filled[0]
            text = row.cells[name]
            if not rows or not cls._is_prose_fragment(text):
                raise UnsupportedLayoutError(f"Ambiguous description continuation on page {row.page}")
            previous = rows[-1]
            cells = dict(previous.cells)
            cells[name] = f"{cells[name]} {text}".strip()
            boxes = dict(previous.boxes)
            boxes[name] = boxes.get(name, ()) + row.boxes.get(name, ())
            rows[-1] = ExtractedRow(previous.page, cells, boxes)
            return
        if not filled or (id_cols and not has_identifier and (roles & NUMERIC)):
            raise UnsupportedLayoutError(f"Ambiguous unkeyed numeric band on page {row.page}")
        rows.append(row)

    @staticmethod
    def _arithmetic(columns: tuple[str, ...], rows: list[ExtractedRow]) -> Iterable[str]:
        """Check multiplication only when each operand has one clear column.

        Args:
            columns: Common schema.
            rows: Logical rows.
        Returns:
            Iterable of non-mutating mismatch warnings.
        """
        operands = [[c for c in columns if label(c) in group]
                    for group in (QUANTITIES, PRICES, AMOUNTS)]
        if any(len(group) != 1 for group in operands):
            return
        for number, row in enumerate(rows, 1):
            qty, price, amount = (_decimal(row.cells[group[0]]) for group in operands)
            if qty is None or price is None or amount is None:
                continue
            with localcontext() as context:
                context.prec = max(context.prec, len(qty.as_tuple().digits) + len(price.as_tuple().digits))
                expected = qty * price
            if expected != amount:
                yield (f"Arithmetic mismatch on page {row.page}, row {number} "
                       f"({qty} × {price} = {expected}, printed {amount})")
