"""Local, text-layer PDF adapter for tables without ruling lines."""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from io import BytesIO
from os import PathLike
from pathlib import Path
from typing import Sequence, TypeAlias

import pdfplumber
from pdfplumber.page import Page

from .models import (
    ExtractedRow, LogicalTable, PdfCellBox, PdfExtractionDiagnostics, PdfReadError,
    UnsupportedLayoutError, normalize,
)
from .rows import DESCRIPTIONS, IDENTIFIERS, NUMERIC, InvoiceRowAssembler, label

Source: TypeAlias = bytes | str | PathLike[str]
_SCHEDULE = {
    "date", "due date", "start", "end", "time", "start date", "end date", "start time",
    "end time", "task", "activity", "event", "location", "name", "status", "duration",
    "milestone", "payment", "installment", "period", "reference", "service", "product",
}
_KNOWN = IDENTIFIERS | DESCRIPTIONS | NUMERIC | _SCHEDULE | {"unit", "uom", "currency"}
_PAGE = re.compile(r"^(?:page\s+)?\d+\s*(?:of|/)\s*\d+$|^page\s+\d+\b", re.I)
_BANNER = re.compile(
    r"^(?:continued\b|prices? and amounts?\b|(?:invoice|order|payment) summary\b)"
    r"|\bcontinued\s*\)?$|\bpage\s+\d+\s+of\s+\d+\b", re.I,
)
_SUBTOTAL = re.compile(
    r"^(?:(?:page|section|group|category)\s+)?sub[ -]?total"
    r"(?:\s+(?:due|amount|payable))?\b"
    r"(?=\s*(?:$|[:(+$€£¥0-9−-]|[A-Z]{3}\s+\d))", re.I,
)
_TERMINAL_SUMMARY = re.compile(
    r"^(?:(?:(?:invoice|grand|net|order)\s+)?total(?:\s+(?:due|amount|payable))?|"
    r"(?:balance|amount)\s+due)\b"
    r"(?=\s*(?:$|[:(+$€£¥0-9−-]|[A-Z]{3}\s+\d))", re.I,
)
_END = re.compile(r"^(?:table continues|no payment due|continued on (?:the )?next page)\b", re.I)
_NUMERIC_WORD = re.compile(r"^[+\-−($€£¥]*\d[\d.,'’]*[%)]?-?$")


@dataclass(frozen=True, slots=True)
class _Span:
    """A word or header phrase in the page coordinate system.

    Args:
        text: Text in reading order.
        x0: Left edge.
        x1: Right edge.
        top: Upper edge.
        bottom: Lower edge.
    """

    text: str
    x0: float
    x1: float
    top: float
    bottom: float

    @property
    def center(self) -> float:
        """Locate the horizontal midpoint.

        Returns:
            Center in page points.
        """
        return (self.x0 + self.x1) / 2

    @classmethod
    def join(cls, words: Sequence[_Span]) -> _Span:
        """Enclose a nonempty group of words.

        Args:
            words: Ordered fragments of one cell or header.
        Returns:
            Combined text and bounding rectangle.
        """
        return cls(" ".join(w.text for w in words), words[0].x0, max(w.x1 for w in words),
                   min(w.top for w in words), max(w.bottom for w in words))


_Band: TypeAlias = list[_Span]


def _bands(page: Page) -> list[_Band]:
    """Cluster words by vertical position, independently of background fills.

    Args:
        page: Open pdfplumber page.
    Returns:
        Left-to-right word bands in top-to-bottom order.
    Raises:
        Exception: PDF parser errors propagate to the read boundary.
    """
    words = [_Span(w["text"], w["x0"], w["x1"], w["top"], w["bottom"])
             for w in page.extract_words(x_tolerance_ratio=0.15, y_tolerance=3)
             if w["text"].strip()]
    lines: list[_Band] = []
    for word in sorted(words, key=lambda w: w.top):
        if not lines or word.top - lines[-1][0].top > 3:
            lines.append([])
        lines[-1].append(word)
    return [sorted(line, key=lambda w: w.x0) for line in lines]


def _header(words: _Band) -> _Band:
    """Recognize a vocabulary-backed header with tight multi-word phrases.

    Args:
        words: Candidate horizontal band.
    Returns:
        Ordered header spans or an empty list for insufficient evidence.
    """
    spans: _Band = []
    for word in words:
        if spans:
            last = spans[-1]
            gap = word.x0 - last.x1
            phrase = _Span.join((last, word))
            tight = gap <= min(12, 1.5 * max(last.bottom - last.top, word.bottom - word.top))
            known_pair = label(last.text) in _KNOWN and label(word.text) in _KNOWN
            if tight and (label(phrase.text) in _KNOWN or not known_pair):
                spans[-1] = phrase
                continue
        spans.append(word)
    if not any(b.x0 - a.x1 > (a.bottom - a.top) * 0.7 for a, b in zip(spans, spans[1:])):
        return []
    roles = [label(span.text) for span in spans]
    hits = sum(role in _KNOWN for role in roles)
    if hits < 2 or hits * 2 < len(spans) or not set(roles) & (IDENTIFIERS | DESCRIPTIONS | _SCHEDULE):
        return []
    if any(_NUMERIC_WORD.fullmatch(span.text) for span in spans):
        return []
    return spans


def _phrases(words: _Band) -> _Band:
    """Group adjacent words inside the same horizontal band into column-level phrases.

    Args:
        words: Sorted horizontal word spans on a physical band.
    Returns:
        Contiguous horizontal phrase spans separated by wider column gutters.
    """
    spans: _Band = []
    for word in words:
        if spans:
            last = spans[-1]
            gap = word.x0 - last.x1
            line_h = max(last.bottom - last.top, word.bottom - word.top)
            if gap <= min(12, 1.5 * line_h):
                spans[-1] = _Span.join((last, word))
                continue
        spans.append(word)
    return spans


def _has_leading_id(line: _Band, headers: _Band) -> bool:
    """Check whether a band carries a tight token inside a leading identifier column.

    Args:
        line: Candidate physical band.
        headers: Active column headers.
    Returns:
        True when column 0 is an identifier before summary labels and first phrase stays in col 0.
    """
    if not headers or not line:
        return False
    if label(headers[0].text) not in IDENTIFIERS or len(headers) < 2:
        return False
    spans = _phrases(line)
    if len(spans) < 2:
        return False
    first = spans[0]
    midpoint = (headers[0].x1 + headers[1].x0) / 2
    return first.x0 < midpoint and first.x1 < headers[1].x0


def _footer_kind(line: _Band, text: str, page: Page, body: list[_Band], headers: _Band) -> str | None:
    """Classify a summary or page-furniture band without misclassifying keyed rows.

    Args:
        line: Current physical band.
        text: Joined band text.
        page: Source page for position and number.
        body: Bands already accepted as data.
        headers: Active table header spans.
    Returns:
        'subtotal', 'terminal', or None for regular data rows.
    """
    if _has_leading_id(line, headers):
        return None
    if _SUBTOTAL.search(text):
        return "subtotal"
    if _END.search(text) or _TERMINAL_SUMMARY.search(text):
        return "terminal"
    if _PAGE.search(text) and (not headers or line[0].x0 <= headers[0].x1 or line[0].top >= page.height * 0.85):
        return "terminal"
    if body and text == str(page.page_number) and line[0].top >= page.height * 0.9:
        gap = line[0].top - max(w.bottom for w in body[-1])
        if gap > 2 * (line[0].bottom - line[0].top):
            return "terminal"
    return None


def _numeric_tail(headers: _Band, words: _Band, start: int) -> _Band:
    """Identify a complete run of trailing numeric cells by order and proximity.

    Args:
        headers: Column spans.
        words: Physical row in reading order.
        start: First column of the numeric suffix.
    Returns:
        One amount span per trailing column, or none if the run is incomplete.
    """
    if start == len(headers):
        return []
    tail: _Band = []
    pos = len(words)
    for index in range(len(headers) - 1, start - 1, -1):
        if not pos or not _NUMERIC_WORD.fullmatch(words[pos - 1].text):
            return []
        pos -= 1
        value = words[pos]
        if pos and words[pos - 1].text in {"$", "£", "€", "¥"}:
            pos -= 1
            value = _Span.join((words[pos], value))
        if index and value.center <= headers[index - 1].x1:
            return []
        if index + 1 < len(headers) and value.center >= headers[index + 1].x0:
            return []
        tail.append(value)
    if start and tail[-1].center < (headers[start - 1].x1 + headers[start].x0) / 2:
        return []
    return tail[::-1]


def _boundaries(headers: _Band, body: list[_Band]) -> list[float]:
    """Refine gutters with aligned body phrases, including right-justified numbers and wide text.

    Args:
        headers: Ordered, non-overlapping column labels.
        body: Filtered physical bands.
    Returns:
        Separators between adjacent columns in reading order.
    """
    edges = [(a.x1 + b.x0) / 2 for a, b in zip(headers, headers[1:])]
    left = [h.x0 for h in headers]
    right = [h.x1 for h in headers]
    roles = [label(h.text) for h in headers]
    start = len(headers)
    while start and roles[start - 1] in NUMERIC:
        start -= 1
    tails = [tail for words in body if (tail := _numeric_tail(headers, words, start))]
    for words in body:
        for word in words:
            index = bisect_right(edges, word.center)
            if abs(word.x0 - headers[index].x0) <= (word.bottom - word.top) / 2:
                left[index] = min(left[index], word.x0)
                right[index] = max(right[index], word.x1)
        for span in _phrases(words):
            index = bisect_right(edges, span.x0)
            tolerance = max(6.0, (span.bottom - span.top) / 2)
            # Expand cell bounds from aligned column phrases without crossing into the next column.
            if abs(span.x0 - headers[index].x0) <= tolerance or abs(span.x1 - headers[index].x1) <= tolerance:
                if index + 1 == len(headers) or span.x1 < left[index + 1] - 1:
                    left[index] = min(left[index], span.x0)
                    right[index] = max(right[index], span.x1)
    # The same right edge can serve values of very different widths. Measure the
    # full extent of each complete run before placing boundaries for sparse rows.
    for i, column in enumerate(zip(*tails), start):
        left[i] = min(word.x0 for word in column)
        right[i] = max(word.x1 for word in column)
    for words in body:
        for span in _phrases(words):
            index = bisect_right(edges, span.x0)
            if index + 1 < len(headers) and span.x0 < right[index] and span.x1 >= left[index + 1]:
                # Only reject genuine bridges where a single phrase overlaps the next column's left edge.
                if span.center < headers[index + 1].x0:
                    raise UnsupportedLayoutError(
                        f"Overlapping phrase across adjacent columns '{headers[index].text}' and '{headers[index + 1].text}'"
                    )
            if index + 1 < len(headers) and span.x0 >= left[index] - 6 and span.x1 < left[index + 1] - 1:
                right[index] = max(right[index], span.x1)
    for i in range(len(edges)):
        if roles[i] in DESCRIPTIONS and roles[i + 1] in NUMERIC:
            # Leave the whole prose area available to long wrapped descriptions.
            edges[i] = min(left[i + 1], headers[i + 1].x0)
        elif right[i] <= left[i + 1]:
            edges[i] = (right[i] + left[i + 1]) / 2
    return edges


def _row(page: int, headers: _Band, edges: list[float], words: _Band) -> ExtractedRow:
    """Assign every word once and preserve source boxes.

    Args:
        page: One-based page number.
        headers: Column spans.
        edges: Horizontal separators.
        words: One physical data line.
    Returns:
        Uncoerced cells with provenance.
    """
    groups: list[_Band] = [[] for _ in headers]
    for word in words:
        groups[bisect_right(edges, word.center)].append(word)
    cells = {h.text: "" for h in headers}
    boxes: dict[str, tuple[PdfCellBox, ...]] = {}
    for header, group in zip(headers, groups, strict=True):
        if not group:
            continue
        span = _Span.join(group)
        cells[header.text] = span.text
        boxes[header.text] = (PdfCellBox(page, span.x0, span.top, span.x1, span.bottom),)
    return ExtractedRow(page, cells, boxes)


class PdfPlumberExtractor:
    """Extract a single repeating table from bytes or a local path.

    Args:
        min_chars_per_page: Minimum number of non-whitespace text characters.
        check_arithmetic: Include optional arithmetic warnings on assembly.
    """

    def __init__(self, min_chars_per_page: int = 25, check_arithmetic: bool = True) -> None:
        """Configure the text threshold and assembly policy.

        Args:
            min_chars_per_page: Minimum text count per page.
            check_arithmetic: Enable informational multiplication checks.
        Returns:
            None.
        Raises:
            ValueError: The threshold is negative.
        """
        if min_chars_per_page < 0:
            raise ValueError("min_chars_per_page must be nonnegative")
        self.min_chars_per_page = min_chars_per_page
        self.assembler = InvoiceRowAssembler(check_arithmetic)

    def extract(self, source: Source, key: str | Sequence[str] | None = None) -> LogicalTable:
        """Read and assemble all pages as a single logical table.

        Args:
            source: Local PDF path or raw bytes.
            key: Optional column names to validate.
        Returns:
            Stitched rows in source order.
        Raises:
            PdfReadError: Invalid or inaccessible PDF.
            UnsupportedLayoutError: Unsupported page or ambiguous band.
            KeyResolutionError: Missing or duplicate identity.
        """
        return self.assembler.assemble(self.extract_pages(source), key)

    def extract_pages(self, source: Source) -> tuple[LogicalTable, ...]:
        """Read physical bands while the local PDF stream is open.

        Args:
            source: Local path or PDF bytes.
        Returns:
            Page tables before wrapping and stitching.
        Raises:
            PdfReadError: File or parser failure.
            UnsupportedLayoutError: Empty PDF or unsupported page.
        """
        context = "PDF bytes" if isinstance(source, bytes) else str(source)
        try:
            stream = BytesIO(source) if isinstance(source, bytes) else Path(source).open("rb")
            with stream, pdfplumber.open(stream) as pdf:
                if not pdf.pages:
                    raise UnsupportedLayoutError("PDF has no pages")
                return tuple(self._page(page) for page in pdf.pages)
        except UnsupportedLayoutError:
            raise
        except Exception as exc:
            # pdfminer may raise several unrelated exceptions for damaged streams.
            raise PdfReadError(f"Cannot read {context} ({exc})") from exc

    def _page(self, page: Page) -> LogicalTable:
        """Locate the header and reject partial or ambiguous page extractions.

        Args:
            page: Open PDF page.
        Returns:
            One physical table with page diagnostics.
        Raises:
            UnsupportedLayoutError: Insufficient text, no data or ambiguous columns.
        """
        number = page.page_number
        lines = _bands(page)
        skipped: list[str] = []

        def reject(reason: str) -> UnsupportedLayoutError:
            """Build a page-specific rejection.

            Args:
                reason: Explanation of the failure.
            Returns:
                Domain error with page evidence.
            """
            return UnsupportedLayoutError(
                f"Page {number} {reason}",
                PdfExtractionDiagnostics((number,), tuple(skipped), (reason,), complete=False),
            )

        count = sum(len(word.text) for line in lines for word in line)
        if count < self.min_chars_per_page:
            raise reject(f"has too little text ({count} characters)")
        headers: _Band = []
        body: list[_Band] = []
        ended = False
        after_subtotal = False
        for line in lines:
            text = _Span.join(line).text
            footer = _footer_kind(line, text, page, body, headers)
            if footer == "terminal":
                skipped.append(f"Page {number} — {text}")
                ended = bool(body)
                continue
            if footer == "subtotal":
                skipped.append(f"Page {number} — {text}")
                if body:
                    after_subtotal = True
                continue
            if ended:
                if headers and _has_leading_id(line, headers):
                    raise reject("contains table rows after terminal summary")
                skipped.append(f"Page {number} — {text}")
                continue
            if not headers and _BANNER.search(text):
                skipped.append(f"Page {number} — {text}")
                continue
            candidate = _header(line)
            if not candidate:
                if headers:
                    if after_subtotal and len(_phrases(line)) < 2:
                        skipped.append(f"Page {number} — {text}")
                        continue
                    after_subtotal = False
                    body.append(line)
                continue
            names = [normalize(h.text) for h in candidate]
            if len(set(names)) != len(names):
                raise reject("has duplicate headers")
            if names == [normalize(h.text) for h in headers]:
                after_subtotal = False
                continue
            if headers:
                roles = {label(h.text) for h in headers}
                metadata = {"date", "reference", "amount", "balance", "tax", "total", "discount"}
                if not roles <= metadata or len(candidate) <= len(headers) or len(body) > 1:
                    raise reject("contains competing table headers")
                skipped.extend(f"Page {number} — {_Span.join(band).text}"
                               for band in [headers, *body])
                body.clear()
            after_subtotal = False
            headers = candidate
        if not headers or not body:
            raise reject("has no confident table header and data")
        edges = _boundaries(headers, body)
        if any(a >= b for a, b in zip(edges, edges[1:])):
            raise reject("has ambiguous overlapping columns")
        rows = tuple(_row(number, headers, edges, line) for line in body)
        if not any(sum(bool(value) for value in row.cells.values()) >= 2 for row in rows):
            raise reject("has no aligned data rows")
        return LogicalTable(tuple(h.text for h in headers), rows,
                            PdfExtractionDiagnostics((number,), tuple(skipped)))
