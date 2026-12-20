"""Synthetic borderless documents exercise the public API and CLI offline."""

from __future__ import annotations

import csv
import json
from dataclasses import replace
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path

import pdfplumber
import pytest
from reportlab.pdfgen.canvas import Canvas

from pdf_table_diff import (
    InvoiceRowAssembler, KeyResolutionError, PdfPlumberExtractor, PdfReadError,
    TableDiffer, UnsupportedLayoutError, main,
)

HEADERS = ("Line", "SKU", "Description", "Qty", "Unit price", "Amount")
Row = tuple[str, ...]
Capture = pytest.CaptureFixture[str]


def _items(edited: bool = False) -> list[Row]:
    """Build ten identities with two offsetting price changes.

    Args:
        edited: Move one dollar between items with the same SKU.
    Returns:
        Ten rows with an invariant sum.
    """
    rows = []
    for index in range(1, 11):
        sku = "LT-900" if index in (1, 7) else f"{100 + index:05}"
        price = 10 + index + ({1: 1, 7: -1}.get(index, 0) if edited else 0)
        description = "Linen tape, 12 mm" if index == 2 else f"Roll size {index}"
        rows.append((f"{index:03}", sku, description, "2", f"{price}.00", f"{2 * price}.00"))
    return rows


def _invoice(
    rows: list[Row] | None = None, split: int = 5, wrap: str = "White finish",
    offset: float = 0, extra: Row | None = None, blank_last: bool = False,
    carry_wrap: bool = False,
) -> bytes:
    """Draw striped pages using separate words and right-aligned numbers.

    Args:
        rows: Optional replacement data.
        split: Count on page one.
        wrap: Second description fragment.
        offset: Horizontal translation of all content.
        extra: Additional ambiguous physical band after the first row.
        blank_last: Append a scanned-looking page.
        carry_wrap: Print the description continuation after the page break.
    Returns:
        PDF bytes with no table ruling lines.
    """
    data = rows if rows is not None else _items()
    stream = BytesIO()
    pdf = Canvas(stream, pagesize=(650, 770), invariant=1)
    positions = (35, 90, 170, 394, 485, 570)
    pages = [part for part in (data[:split], data[split:]) if part]
    total = sum(Decimal(row[-1].replace(",", "")) for row in data)
    for number, page in enumerate(pages, 1):
        pdf.translate(offset, 0)
        pdf.setFont("Helvetica-Bold", 16)
        pdf.drawString(35, 735, f"Supply invoice     Page {number} of {len(pages)}")
        pdf.setFont("Helvetica", 10)
        pdf.drawString(35, 709, "Prices and amounts in USD")
        pdf.drawString(35, 692, "Tax")
        pdf.drawString(190, 692, "Discount")
        pdf.drawString(440, 692, "Total")
        if number > 1:
            pdf.drawString(35, 675, "Continued")
        pdf.setFont("Helvetica-Bold", 10)
        for index, name in enumerate(HEADERS):
            draw = pdf.drawString if index < 3 else pdf.drawRightString
            draw(positions[index], 650 + (index % 2), name if number == 1 else name.upper())
        pdf.setFont("Helvetica", 10)
        y = 625
        if carry_wrap and number == 2:
            pdf.drawString(positions[2], y, wrap)
            y -= 18
        for count, row in enumerate(page):
            if count % 2 == 0:
                pdf.setFillGray(0.93)
                pdf.rect(25, y - 4, 560, 16, stroke=0, fill=1)
                pdf.setFillGray(0)
            for index, value in enumerate(row):
                draw = pdf.drawString if index < 3 else pdf.drawRightString
                draw(positions[index], y, value)
            y -= 18
            if row[0] == "002" and wrap and not carry_wrap:
                pdf.drawString(positions[2], y, wrap)
                y -= 18
            if count == 0 and extra:
                for index, value in enumerate(extra):
                    draw = pdf.drawString if index < 3 else pdf.drawRightString
                    draw(positions[index], y, value)
                y -= 18
        subtotal = sum(Decimal(row[-1].replace(",", "")) for row in page)
        pdf.drawString(positions[2], y - 8, "Page subtotal")
        pdf.drawRightString(positions[-1], y - 8, str(subtotal))
        if number == len(pages):
            pdf.drawString(positions[2], y - 26, "Invoice total")
            pdf.drawRightString(positions[-1], y - 26, str(total))
            pdf.drawString(35, y - 48, "No payment due")
        else:
            pdf.drawString(35, y - 26, "Table continues")
        pdf.drawRightString(570, 32, f"Page {number} of {len(pages)}")
        pdf.showPage()
    if blank_last:
        pdf.rect(10, 10, 100, 100, fill=1)
        pdf.showPage()
    pdf.save()
    return stream.getvalue()


def _save(directory: Path, data: bytes, name: str = "input.pdf") -> str:
    """Stage a generated document for CLI tests.

    Args:
        directory: Pytest temporary directory.
        data: Bytes to write.
        name: Temporary filename.
    Returns:
        Path as a command argument.
    Raises:
        AssertionError: Fixture setup fails.
    """
    path = directory / name
    try:
        path.write_bytes(data)
    except OSError as exc:
        raise AssertionError(f"Cannot stage fixture {path}") from exc
    return str(path)


def test_borderless_diff() -> None:
    """Check offsetting edits, repeated SKUs and a single pagination shift.

    Returns:
        None.
    """
    before = _invoice()
    after = _invoice(_items(True), split=4, offset=23)
    try:
        with pdfplumber.open(BytesIO(before)) as pdf:
            assert len(pdf.pages) == 2
            assert all(not p.lines and p.rects and p.extract_tables() == [] for p in pdf.pages)
    except OSError as exc:
        raise AssertionError("Cannot inspect synthetic PDF") from exc
    reader = PdfPlumberExtractor()
    first, second = reader.extract(before), reader.extract(after)
    assert first.columns == second.columns == HEADERS
    assert len(first.rows) == len(second.rows) == 10
    assert sum(Decimal(r.cells["Amount"]) for r in first.rows) == sum(
        Decimal(r.cells["Amount"]) for r in second.rows
    ) == Decimal("310")
    diff = TableDiffer().diff(first, second, " line , sku ")
    assert diff.summary == dict(before_items=10, after_items=10, unchanged=8, changed=2,
                                changed_cells=4, added=0, removed=0, page_relocations=1)
    assert diff.moved_pages == {("005", "00105"): (1, 2)}
    assert [(d.key, d.column, d.before, d.after) for d in diff.cell_deltas] == [
        (("001", "LT-900"), "Unit price", "11.00", "12.00"),
        (("001", "LT-900"), "Amount", "22.00", "24.00"),
        (("007", "LT-900"), "Unit price", "17.00", "16.00"),
        (("007", "LT-900"), "Amount", "34.00", "32.00"),
    ]
    assert not diff.notes


def test_wrap_boxes_and_string_identity() -> None:
    """Verify folded fragments, exact raw keys and an isolated prose change.

    Returns:
        None.
    """
    reader = PdfPlumberExtractor()
    table = reader.extract(_invoice())
    row = table.rows[1]
    assert row.cells["Description"] == "Linen tape, 12 mm White finish"
    first, second = row.boxes["Description"]
    assert first.page == second.page == 1 and first.bottom < second.top
    assert table.rows[0].cells["Line"] == "001"
    assert table.rows[4].cells["SKU"] == "00105"
    changed = reader.extract(_invoice(wrap="Grey finish"))
    delta, = TableDiffer().diff(table, changed, "Line").cell_deltas
    assert delta.before == row.cells["Description"]
    assert delta.after == "Linen tape, 12 mm Grey finish"
    with pytest.raises(TypeError):
        row.cells["Line"] = "2"  # type: ignore[index]


def test_summary_and_banners() -> None:
    """Exclude title, unrelated financial labels, summaries and page numbers.

    Returns:
        None.
    """
    table = PdfPlumberExtractor().extract(_invoice())
    assert table.columns == HEADERS
    assert [r.cells["Line"] for r in table.rows] == [f"{n:03}" for n in range(1, 11)]
    skipped = "\n".join(table.diagnostics.skipped_lines)
    assert skipped.count("Page subtotal") == 2
    assert "Invoice total" in skipped and "Table continues" in skipped
    assert "No payment due" in skipped and "Page 2 of 2" in skipped


@pytest.mark.parametrize("extra", [
    ("", "", "", "", "", "123.45"),
    ("", "", "00105", "", "", ""),
    ("", "", "", "12", "34", "408"),
])
def test_numeric_wrap_is_ambiguous(extra: Row) -> None:
    """Never consume an unkeyed numeric fragment as prose.

    Args:
        extra: Ambiguous physical row.
    Returns:
        None.
    """
    with pytest.raises(UnsupportedLayoutError, match="Ambiguous"):
        PdfPlumberExtractor().extract(_invoice(extra=extra))


@pytest.mark.parametrize("key", ["SKU", "Line,Absent", "line, LINE", "Line,"])
def test_invalid_keys(tmp_path: Path, capsys: Capture, key: str) -> None:
    """Reject ambiguous and missing keys in both interfaces.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured output.
        key: Invalid key request.
    Returns:
        None.
    """
    path = _save(tmp_path, _invoice())
    table = PdfPlumberExtractor().extract(path)
    with pytest.raises(KeyResolutionError):
        TableDiffer().diff(table, table, key)
    assert main(["diff", path, path, "--key", key]) == 2
    output = capsys.readouterr()
    assert output.out == "" and "key" in output.err.lower()


def test_duplicate_composite_and_blank_key() -> None:
    """Reject exact duplicates across pages and partially empty identities.

    Returns:
        None.
    """
    rows = _items()
    rows[6] = ("001", *rows[6][1:])
    with pytest.raises(KeyResolutionError, match="Duplicate") as error:
        PdfPlumberExtractor().extract(_invoice(rows), ("Line", "SKU"))
    assert error.value.issue.pages == (1, 2)
    rows[6] = ("007", "", *rows[6][2:])
    with pytest.raises(KeyResolutionError, match="Blank"):
        PdfPlumberExtractor().extract(_invoice(rows), "Line,SKU")


def test_added_removed_and_zeros() -> None:
    """Treat differently padded keys as different rows.

    Returns:
        None.
    """
    rows = _items()
    rows[0] = ("1", *rows[0][1:])
    reader = PdfPlumberExtractor()
    result = TableDiffer().diff(reader.extract(_invoice()), reader.extract(_invoice(rows)), "Line")
    assert list(result.added) == [("1",)] and list(result.removed) == [("001",)]
    assert not result.changed and result.has_changes


def test_regeneration_and_cli_json(tmp_path: Path, capsys: Capture) -> None:
    """Verify exit status and parse machine output for changed and equal inputs.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured output.
    Returns:
        None.
    """
    path = _save(tmp_path, _invoice())
    equal = _save(tmp_path, _invoice(offset=12), "regenerated.pdf")
    edited = _save(tmp_path, _invoice(_items(True), split=4), "edited.pdf")
    assert main(["diff", path, equal, "--key", "Line", "--json", "--fail-on-changed"]) == 0
    equal_report = json.loads(capsys.readouterr().out)
    assert equal_report["summary"]["changed"] == 0 and len(equal_report["unchanged"]) == 10
    for flags in (["--json"], ["--format", "json", "--fail-on-changed"]):
        assert main(["diff", path, edited, "--key", "Line,SKU", *flags]) == 1
        report = json.loads(capsys.readouterr().out)
        assert len(report["cell_deltas"]) == 4
        assert report["page_relocations"] == [
            {"key": ["005", "00105"], "before_page": 1, "after_page": 2}
        ]


@pytest.mark.parametrize("fmt", ["markdown", "text"])
def test_reports_and_shift_flag(tmp_path: Path, capsys: Capture, fmt: str) -> None:
    """Check human formats and independent pagination policy.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured output.
        fmt: Report style.
    Returns:
        None.
    """
    first = _save(tmp_path, _invoice())
    shifted = _save(tmp_path, _invoice(split=4), "shifted.pdf")
    edited = _save(tmp_path, _invoice(_items(True), split=4), "edited.pdf")
    args = ["--format", fmt, "--key", "Line"]
    assert main(["diff", first, shifted, *args]) == 0
    assert main(["diff", first, shifted, *args, "--fail-on-page-shift"]) == 1
    capsys.readouterr()
    assert main(["diff", first, edited, *args]) == 1
    output = capsys.readouterr().out
    assert "Line | Key | Column | Before | After | Page" in output
    assert "Unit price | 11.00 | 12.00" in output
    assert "page_relocations = 1" in output and "005 (page 1 -> 2)" in output
    assert ("| --- |" in output) == (fmt == "markdown")


@pytest.mark.parametrize("empty", [True, False])
def test_unsupported_page(tmp_path: Path, capsys: Capture, empty: bool) -> None:
    """Reject an empty document or an incomplete final page.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured output.
        empty: Omit all valid pages.
    Returns:
        None.
    """
    data = _invoice([] if empty else _items(), blank_last=True)
    with pytest.raises(UnsupportedLayoutError) as error:
        PdfPlumberExtractor().extract(data)
    assert error.value.diagnostics.pages == ((1,) if empty else (3,))
    assert not error.value.diagnostics.complete
    assert main(["extract", _save(tmp_path, data)]) == 2
    assert capsys.readouterr().out == ""


def test_read_failures(tmp_path: Path, capsys: Capture) -> None:
    """Map damaged and missing files to one read error.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured output.
    Returns:
        None.
    """
    for path in (_save(tmp_path, b"not pdf data"), str(tmp_path / "missing.pdf")):
        with pytest.raises(PdfReadError):
            PdfPlumberExtractor().extract(path)
        assert main(["extract", path]) == 2
        output = capsys.readouterr()
        assert not output.out and "Cannot read" in output.err


def test_arithmetic_is_optional(tmp_path: Path, capsys: Capture) -> None:
    """Keep printed numbers even when multiplication fails.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured output.
    Returns:
        None.
    """
    rows = _items()
    rows[0] = (*rows[0][:-1], "022.01")
    data = _invoice(rows)
    table = PdfPlumberExtractor().extract(data)
    assert table.rows[0].cells["Amount"] == "022.01"
    warning, = table.diagnostics.warnings
    assert "Arithmetic mismatch" in warning
    assert not PdfPlumberExtractor(check_arithmetic=False).extract(data).diagnostics.warnings
    path = _save(tmp_path, data)
    assert main(["diff", path, path, "--key", "Line"]) == 0
    assert warning in capsys.readouterr().out


def test_csv_and_json_extract(tmp_path: Path, capsys: Capture) -> None:
    """Check quoting, header order, source metadata and local file output.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured output.
    Returns:
        None.
    """
    path = _save(tmp_path, _invoice())
    assert main(["extract", path, "--format", "csv"]) == 0
    result = capsys.readouterr().out
    records = list(csv.reader(StringIO(result)))
    assert records[0] == list(HEADERS) and len(records) == 11
    assert records[1][0] == "001" and records[5][1] == "00105"
    assert records[2][2] == "Linen tape, 12 mm White finish"
    output = tmp_path / "export.csv"
    assert main(["extract", path, "--output", str(output)]) == 0
    assert capsys.readouterr().out == ""
    try:
        assert output.read_bytes().count(b"\r\n") == 11
    except OSError as exc:
        raise AssertionError("Missing CSV export") from exc
    assert main(["extract", path, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["rows"][4]["cells"]["SKU"] == "00105"
    assert report["rows"][5]["boxes"]["Line"][0]["page"] == 2
    assert main(["extract", path, "--output", path]) == 2


def test_incomplete_or_incompatible_table() -> None:
    """Reject partial comparisons and incompatible repeated headers.

    Returns:
        None.
    """
    reader = PdfPlumberExtractor()
    first, second = reader.extract_pages(_invoice())
    partial = replace(first, diagnostics=replace(first.diagnostics, complete=False))
    with pytest.raises(UnsupportedLayoutError):
        TableDiffer().diff(first, partial, "Line")
    with pytest.raises(UnsupportedLayoutError):
        InvoiceRowAssembler().assemble([first, replace(second, columns=HEADERS[:-1])])


def _document(lines: list[list[tuple[int, str]]]) -> bytes:
    """Place arbitrary left-aligned bands for geometry and rejection tests.

    Args:
        lines: Per-line horizontal positions and printed text.
    Returns:
        An in-memory text-layer document.
    """
    stream = BytesIO()
    canvas = Canvas(stream, pagesize=(640, 740), invariant=1)
    canvas.setFont("Helvetica", 10)
    for i, line in enumerate(lines):
        for x, text in line:
            canvas.drawString(x, 710 - i * 20, text)
    canvas.showPage()
    canvas.save()
    return stream.getvalue()


def test_shifted_numeric_columns_and_long_wrap() -> None:
    """Recover right-shifted body values and retain the entire continuation.

    Returns:
        None.
    """
    prose = "Finishing strip with reinforced cotton backing"
    data = _document([
        [(25, "Line"), (85, "Description"), (300, "Qty"), (355, "Unit price"), (445, "Amount")],
        [(25, "001"), (85, "Blue trim"), (342, "2"), (412, "1,245.75"), (520, "2,491.50")],
        [(85, prose)],
        [(25, "002"), (85, "Silk"), (336, "10"), (427, "4.75"), (530, "47.50")],
    ])
    table = PdfPlumberExtractor().extract(data, "Line")
    assert tuple(table.rows[0].cells.values()) == (
        "001", f"Blue trim {prose}", "2", "1,245.75", "2,491.50"
    )
    assert tuple(table.rows[1].cells.values()) == ("002", "Silk", "10", "4.75", "47.50")


def test_schedule_ignores_smaller_summary_header() -> None:
    """Distinguish the item schedule from a preceding metadata block.

    Returns:
        None.
    """
    data = _document([
        [(25, "Payment schedule")],
        [(25, "Reference"), (230, "Date"), (420, "Amount")],
        [(25, "Ref-80"), (230, "2027-01-01"), (420, "250")],
        [(25, "Line"), (90, "Due date"), (230, "Milestone"), (360, "Status"), (495, "Amount")],
        [(25, "01"), (90, "2027-01-02"), (230, "Delivery"), (360, "Open"), (495, "250")],
        [(230, "Balance due"), (495, "250")],
    ])
    table = PdfPlumberExtractor().extract(data, "Line")
    assert table.columns == ("Line", "Due date", "Milestone", "Status", "Amount")
    assert [r.cells["Milestone"] for r in table.rows] == ["Delivery"]


def test_no_header_and_threshold() -> None:
    """Fail closed when text alone is not evidence of an actual table.

    Returns:
        None.
    """
    data = _document([
        [(35, "Line item details")],
        [(35, "The prices and amounts are described in the attached statement.")],
        [(35, "Page 1 of 1")],
    ])
    with pytest.raises(UnsupportedLayoutError, match="header"):
        PdfPlumberExtractor().extract(data)
    with pytest.raises(UnsupportedLayoutError, match="too little text"):
        PdfPlumberExtractor(min_chars_per_page=10_000).extract(_invoice())


def test_wide_description_and_right_aligned_amounts() -> None:
    """Separate prose past the header midpoint from long aligned numbers.

    Returns:
        None.
    """
    rows = _items()
    rows[0] = ("001", "LT-900", "Natural cotton finish in large industrial rolls", "2",
               "1,234,567.80", "2,469,135.60")
    table = PdfPlumberExtractor().extract(_invoice(rows))
    assert tuple(table.rows[0].cells.values()) == rows[0]
    assert not table.diagnostics.warnings


@pytest.mark.parametrize("summary", [
    "Grand total", "Subtotal", "Total due", "Page subtotal", "Invoice total", "Balance due",
])
def test_summary_terminates_only_at_label(summary: str) -> None:
    """Keep legitimate descriptions beginning with Total and exclude footer values.

    Args:
        summary: Summary label preceding a printed amount.
    Returns:
        None.
    """
    data = _document([
        [(30, "Description"), (250, "Code"), (380, "Amount")],
        [(30, "Total protection"), (250, "00105"), (380, "10.00")],
        [(30, "Basic cover"), (250, "00106"), (380, "5.00")],
        [(30, summary), (380, "15.00")],
        [(30, "Terms and conditions appear separately.")],
    ])
    table = PdfPlumberExtractor().extract(data, "Code")
    assert [row.cells["Description"] for row in table.rows] == ["Total protection", "Basic cover"]
    assert summary in table.diagnostics.skipped_lines[0]


def test_competing_headers_rejected() -> None:
    """Do not combine unrelated tables based on a shared amount column.

    Returns:
        None.
    """
    data = _document([
        [(30, "Line"), (180, "Description"), (450, "Amount")],
        [(30, "001"), (180, "Freight"), (450, "10.00")],
        [(30, "Date"), (180, "Task"), (450, "Amount")],
        [(30, "2026-12-15"), (180, "Packing"), (450, "45.00")],
    ])
    with pytest.raises(UnsupportedLayoutError, match="competing"):
        PdfPlumberExtractor().extract(data)


def test_changed_row_on_another_page_is_not_a_relocation() -> None:
    """Count a moved and edited row only in the changed category.

    Returns:
        None.
    """
    reader = PdfPlumberExtractor()
    before = reader.extract(_invoice())
    rows = _items()
    rows[4] = (*rows[4][:2], "Edited size", *rows[4][3:])
    after = reader.extract(_invoice(rows, split=4))
    result = TableDiffer().diff(before, after, "Line")
    delta, = result.cell_deltas
    assert delta.key == ("005",) and (delta.before_page, delta.after_page) == (1, 2)
    assert result.moved_pages == {} and result.summary["unchanged"] == 9


def test_page_boundary_continuation_and_partial_row_guard() -> None:
    """Preserve page-specific fragments and reject lost cells during assembly.

    Returns:
        None.
    """
    first, second = PdfPlumberExtractor().extract_pages(_invoice(split=2, carry_wrap=True))
    assembler = InvoiceRowAssembler()
    table = assembler.assemble((first, second), "Line")
    assert table.rows[1].cells["Description"] == "Linen tape, 12 mm White finish"
    assert [box.page for box in table.rows[1].boxes["Description"]] == [1, 2]
    invalid = replace(first, rows=(replace(first.rows[0], cells={"Line": "001"}),))
    with pytest.raises(UnsupportedLayoutError, match="Incomplete row schema"):
        assembler.assemble(invalid)
    with pytest.raises(UnsupportedLayoutError, match="Incomplete row schema"):
        TableDiffer().diff(first, invalid, "Line")


def test_printed_line_independent_of_key(tmp_path: Path, capsys: Capture) -> None:
    """Display the source line even when the row is matched by SKU.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured output.
    Returns:
        None.
    """
    original = _save(tmp_path, _invoice(_items()[:3]))
    edited = _save(tmp_path, _invoice(_items(True)[:3]), "edited.pdf")
    assert main(["diff", original, edited, "--key", "SKU"]) == 1
    assert "001 | SKU=LT-900 | Unit price | 11.00 | 12.00" in capsys.readouterr().out


def test_diff_output_file_and_overwrite_guard(tmp_path: Path, capsys: Capture) -> None:
    """Write diff report to file cleanly and refuse overwriting input PDFs.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured output.
    Returns:
        None.
    """
    original = _save(tmp_path, _invoice(_items()[:3]), "before.pdf")
    edited = _save(tmp_path, _invoice(_items(True)[:3]), "after.pdf")
    out_md = tmp_path / "nested" / "diff.md"
    assert main(["diff", original, edited, "--key", "Line", "--format", "markdown", "--output", str(out_md)]) == 1
    assert out_md.exists()
    content = out_md.read_text(encoding="utf-8")
    assert "## PDF table diff" in content and "| 001 | Line=001 | Unit price | 11.00 | 12.00 |" in content
    assert capsys.readouterr().out == ""
    assert main(["diff", original, edited, "--key", "Line", "--output", edited]) == 2
    assert "overwrite" in capsys.readouterr().err.lower()


def test_intermediate_subtotal_resumes_and_terminal_after_data_rejects() -> None:
    """Keep rows resuming after an intermediate Subtotal while rejecting rows after Invoice total.

    Returns:
        None.
    """
    with_subtotal = _document([
        [(30, "Line"), (90, "Description"), (450, "Amount")],
        [(30, "001"), (90, "Freight charge"), (450, "10.00")],
        [(90, "Subtotal"), (450, "10.00")],
        [(30, "002"), (90, "Handling fee"), (450, "5.00")],
        [(90, "Invoice total"), (450, "15.00")],
    ])
    table = PdfPlumberExtractor().extract(with_subtotal, "Line")
    assert [r.cells["Line"] for r in table.rows] == ["001", "002"]

    bad_terminal = _document([
        [(30, "Line"), (90, "Description"), (450, "Amount")],
        [(30, "001"), (90, "Freight charge"), (450, "10.00")],
        [(90, "Invoice total"), (450, "10.00")],
        [(30, "002"), (90, "Trailing surprise item"), (450, "5.00")],
    ])
    with pytest.raises(UnsupportedLayoutError, match="terminal"):
        PdfPlumberExtractor().extract(bad_terminal, "Line")


def test_description_containing_banner_words_not_dropped() -> None:
    """Do not drop keyed rows or wrapped descriptions containing banner-like text.

    Returns:
        None.
    """
    data = _document([
        [(30, "Line"), (100, "Description"), (450, "Amount")],
        [(30, "001"), (100, "Page 1 of 2 manual"), (450, "20.00")],
        [(100, "continued installation support")],
    ])
    table = PdfPlumberExtractor().extract(data, "Line")
    assert len(table.rows) == 1
    assert table.rows[0].cells["Description"] == "Page 1 of 2 manual continued installation support"


def test_wide_description_before_nonnumeric_column() -> None:
    """Keep wide text intact before nonnumeric columns like Unit or Status.

    Returns:
        None.
    """
    data = _document([
        [(30, "Line"), (85, "Description"), (340, "Unit"), (460, "Amount")],
        [(30, "001"), (85, "Finishing strip with reinforced cotton backing"), (340, "EA"), (460, "25.00")],
    ])
    table = PdfPlumberExtractor().extract(data, "Line")
    assert table.rows[0].cells["Description"] == "Finishing strip with reinforced cotton backing"
    assert table.rows[0].cells["Unit"] == "EA"


def test_description_key_invariant_and_currency_unkeyed_guards() -> None:
    """Resolve Description keys after wrap folding and reject currency or unkeyed numeric lines.

    Returns:
        None.
    """
    rows = _items()[:2]
    extracted_unkeyed = PdfPlumberExtractor().extract(_invoice(rows))
    extracted_desc_key = PdfPlumberExtractor().extract(_invoice(rows), "Line,Description")
    assert len(extracted_unkeyed.rows) == len(extracted_desc_key.rows) == 2

    currency_wrap = _document([
        [(30, "Line"), (90, "Description"), (450, "Amount")],
        [(30, "001"), (90, "Hardware kit"), (450, "50.00")],
        [(90, "110.00 USD")],
    ])
    with pytest.raises(UnsupportedLayoutError, match="Ambiguous description"):
        PdfPlumberExtractor().extract(currency_wrap)

    mixed_unkeyed = _document([
        [(30, "Line"), (90, "Description"), (450, "Amount")],
        [(30, "001"), (90, "Hardware kit"), (450, "50.00")],
        [(90, "More pencils"), (450, "123.44")],
    ])
    with pytest.raises(UnsupportedLayoutError, match="Ambiguous unkeyed"):
        PdfPlumberExtractor().extract(mixed_unkeyed)


def test_json_error_diagnostics_and_cloud_next_step(tmp_path: Path, capsys: Capture) -> None:
    """Emit structured JSON diagnostics on exit 2 when --format json or --json is used.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured stdout/stderr streams.
    Returns:
        None.
    """
    scanned_bytes = _invoice([], blank_last=True)
    scanned_pdf = _save(tmp_path, scanned_bytes, "scanned.pdf")
    assert main(["extract", scanned_pdf, "--format", "json"]) == 2
    cap = capsys.readouterr()
    assert cap.err == ""
    payload = json.loads(cap.out)
    assert payload["ok"] is False
    assert payload["tool"] == "pdf-table-diff"
    assert payload["exit_code"] == 2
    err = payload["error"]
    assert err["code"] == "SCANNED_PDF_UNSUPPORTED"
    assert err["local_workaround_viable"] is False
    assert "OCR" in err["boundary_reason"]
    nxt = err["next_step"]
    assert nxt["mcp_tool"] == "structmint_pdf_image_ocr_text_extractor"
    assert nxt["apify_actor"] == "structmint/pdf-image-ocr-text-extractor"
    assert nxt["mcp_endpoint"] == "https://structmint-mcp.denkiz-aurora-web.workers.dev/mcp"
    assert nxt["maxTotalChargeUsd"] == 0.01
    assert nxt["docs"] == "docs/CLOUD_APIFY.md"

    # Remote URL also triggers clean JSON scope boundary
    assert main(["diff", "https://example.com/a.pdf", scanned_pdf, "--key", "Line", "--json"]) == 2
    remote_cap = capsys.readouterr()
    assert remote_cap.err == ""
    remote_payload = json.loads(remote_cap.out)
    assert remote_payload["error"]["code"] == "REMOTE_PDF_URL_UNSUPPORTED"
    assert remote_payload["error"]["local_workaround_viable"] is False
    assert remote_payload["error"]["next_step"]["apify_actor"] == "structmint/pdf-structured-tables-watch"

    # Local key mistake keeps local_workaround_viable=True and next_step=None
    valid_pdf = _save(tmp_path, _invoice(_items()[:2]), "valid.pdf")
    assert main(["diff", valid_pdf, valid_pdf, "--key", "NoSuchCol", "--format", "json"]) == 2
    key_cap = capsys.readouterr()
    assert key_cap.err == ""
    key_payload = json.loads(key_cap.out)
    assert key_payload["error"]["code"] == "KEY_RESOLUTION_ERROR"
    assert key_payload["error"]["local_workaround_viable"] is True
    assert key_payload["error"]["next_step"] is None


def test_agent_files_packaging_and_warning_free_cli() -> None:
    """Verify v0.1.1 metadata, <2 KB agent files, openai.yaml, pypi-publish, and -W error CLI.

    Returns:
        None.
    """
    import subprocess
    import sys
    import pdf_table_diff

    repo_root = Path(__file__).resolve().parents[1]
    assert pdf_table_diff.__version__ == "0.1.2"
    action_yml = (repo_root / "action.yml").read_text(encoding="utf-8")
    desc_line = next(line for line in action_yml.splitlines() if line.startswith("description:"))
    assert len(desc_line.split(":", 1)[1].strip().strip('"')) < 125
    for fname in ("AGENTS.md", "CLAUDE.md"):
        fpath = repo_root / fname
        assert fpath.is_file()
        assert len(fpath.read_bytes()) < 2048

    skill_md = repo_root / ".agents" / "skills" / "pdf-table-diff" / "SKILL.md"
    openai_yaml = repo_root / ".agents" / "skills" / "pdf-table-diff" / "agents" / "openai.yaml"
    pypi_yml = repo_root / ".github" / "workflows" / "pypi-publish.yml"
    assert skill_md.is_file() and len(skill_md.read_text(encoding="utf-8").splitlines()) < 120
    assert openai_yaml.is_file() and "structmint-mcp.denkiz-aurora-web.workers.dev/mcp" in openai_yaml.read_text(encoding="utf-8")
    assert pypi_yml.is_file() and "pypa/gh-action-pypi-publish@release/v1" in pypi_yml.read_text(encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-W", "error", "-m", "pdf_table_diff.cli", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stderr == ""


def test_swapped_inputs_symmetry_preserves_counts_and_reverses_deltas(
    tmp_path: Path, capsys: Capture
) -> None:
    """Swapping before/after documents reverses cell deltas and page relocations symmetrically.

    Args:
        tmp_path: Isolated staging directory.
        capsys: Captured stdout/stderr streams.
    Returns:
        None.
    """
    rows_a = [
        ("001", "DUP-100", "Bracket assembly", "5", "3.25", "16.25"),
        ("002", "BOLT-10", "Stainless fastener", "10", "1.00", "10.00"),
        ("003", "SEAL-04", "Rubber gasket", "4", "2.50", "10.00"),
        ("004", "CABLE-9", "Power harness", "2", "5.00", "10.00"),
        ("005", "DUP-100", "Bracket assembly", "8", "3.25", "26.00"),
        ("006", "PLATE-2", "Mounting plate", "1", "12.00", "12.00"),
    ]
    rows_b = [
        ("001", "DUP-100", "Bracket assembly", "6", "3.25", "19.50"),
        ("002", "BOLT-10", "Stainless fastener", "10", "1.00", "10.00"),
        ("003", "SEAL-04", "Rubber gasket", "4", "2.50", "10.00"),
        ("004", "CABLE-9", "Power harness", "2", "5.00", "10.00"),
        ("005", "DUP-100", "Bracket assembly", "7", "3.25", "22.75"),
        ("006", "PLATE-2", "Mounting plate", "1", "12.00", "12.00"),
    ]
    pdf_a = _save(tmp_path, _invoice(rows_a, split=4), "edition_a.pdf")
    pdf_b = _save(tmp_path, _invoice(rows_b, split=3), "edition_b.pdf")

    assert main(["diff", pdf_a, pdf_b, "--key", "Line", "--format", "json"]) == 1
    fwd = json.loads(capsys.readouterr().out)
    assert main(["diff", pdf_b, pdf_a, "--key", "Line", "--format", "json"]) == 1
    rev = json.loads(capsys.readouterr().out)

    assert fwd["summary"] == rev["summary"]
    assert fwd["summary"]["changed"] == 2
    assert fwd["summary"]["changed_cells"] == 4
    assert fwd["summary"]["page_relocations"] == 1
    assert fwd["page_relocations"] == [{"key": ["004"], "before_page": 1, "after_page": 2}]
    assert rev["page_relocations"] == [{"key": ["004"], "before_page": 2, "after_page": 1}]
    fwd_deltas = {(d["line"], d["column"]): (d["before"], d["after"]) for d in fwd["cell_deltas"]}
    rev_deltas = {(d["line"], d["column"]): (d["before"], d["after"]) for d in rev["cell_deltas"]}
    assert fwd_deltas[("001", "Amount")] == ("16.25", "19.50")
    assert rev_deltas[("001", "Amount")] == ("19.50", "16.25")
    assert fwd_deltas[("005", "Amount")] == ("26.00", "22.75")
    assert rev_deltas[("005", "Amount")] == ("22.75", "26.00")


