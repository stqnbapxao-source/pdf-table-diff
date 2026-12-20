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
_SUMMARY = re.compile(
    r"^(?:(?:(?:page|invoice|grand|net|order|section)\s+)?(?:sub[ -]?)?total"
    r"(?:\s+(?:due|amount|payable))?|(?:balance|amount) due)\b"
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


def _is_footer(line: _Band, text: str, page: Page, body: list[_Band]) -> bool:
    """Recognize labelled footers and isolated folios at the foot of a page.

    Args:
        line: Current physical band.
        text: Joined band text.
        page: Source page for position and number.
        body: Bands already accepted as data.
    Returns:
        True for a summary, terminal notice or page number.
    """
    if _PAGE.search(text) or _END.search(text) or _SUMMARY.search(text):
        return True
    if not body or text != str(page.page_number) or line[0].top < page.height * 0.9:
        return False
    gap = line[0].top - max(w.bottom for w in body[-1])
    return gap > 2 * (line[0].bottom - line[0].top)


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
    """Refine gutters with aligned body edges, including right-justified numbers.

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
    # The same right edge can serve values of very different widths. Measure the
    # full extent of each complete run before placing boundaries for sparse rows.
    for i, column in enumerate(zip(*tails), start):
        left[i] = min(word.x0 for word in column)
        right[i] = max(word.x1 for word in column)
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
        for line in lines:
            text = _Span.join(line).text
            if ended or _is_footer(line, text, page, body):
                skipped.append(f"Page {number} — {text}")
                ended = bool(body)
                continue
            if _BANNER.search(text):
                skipped.append(f"Page {number} — {text}")
                continue
            candidate = _header(line)
            if not candidate:
                if headers:
                    body.append(line)
                continue
            names = [normalize(h.text) for h in candidate]
            if len(set(names)) != len(names):
                raise reject("has duplicate headers")
            if names == [normalize(h.text) for h in headers]:
                continue
            if headers:
                roles = {label(h.text) for h in headers}
                metadata = {"date", "reference", "amount", "balance", "tax", "total", "discount"}
                if not roles <= metadata or len(candidate) <= len(headers) or len(body) > 1:
                    raise reject("contains competing table headers")
                skipped.extend(f"Page {number} — {_Span.join(band).text}"
                               for band in [headers, *body])
                body.clear()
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
