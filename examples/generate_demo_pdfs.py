"""Generate clean synthetic multi-page borderless demo PDFs for pdf-table-diff."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

_COLUMNS = (
    (46, "Line"),
    (92, "SKU"),
    (168, "Description"),
    (348, "Qty"),
    (402, "Unit price"),
    (505, "Amount"),
)


def _render_synthetic_invoice(
    target: Path,
    *,
    doc_id: str,
    rows: list[tuple[str, str, tuple[str, str], str, str, str]],
    first_page_count: int,
) -> None:
    """Render a borderless striped multi-page invoice PDF using ReportLab.

    Args:
        target: Destination PDF file path.
        doc_id: Synthetic invoice identifier printed in page banner.
        rows: Ordered tuples of `(Line, SKU, (desc1, desc2), Qty, UnitPrice, Amount)`.
        first_page_count: Number of items placed on page 1 before spilling to page 2.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = Canvas(str(target), pagesize=letter)
    grand_total = sum(Decimal(r[5]) for r in rows)
    slices = (rows[:first_page_count], rows[first_page_count:])

    for page_num, chunk in enumerate(slices, start=1):
        # Top banner resembling real borderless ERP invoices (breaks default pdfplumber).
        doc.setFillColor(colors.HexColor("#1e293b"))
        doc.rect(0, 742, 612, 50, stroke=0, fill=1)
        doc.setFillColor(colors.white)
        doc.setFont("Helvetica-Bold", 11)
        doc.drawString(42, 762, "SYNTHETIC MULTI-PAGE INVOICE DEMO")
        doc.setFont("Helvetica", 9)
        doc.drawRightString(570, 762, f"{doc_id} | USD")

        doc.setFillColor(colors.black)
        doc.setFont("Helvetica-Bold", 15)
        doc.drawString(42, 704, "Supply Schedule")
        doc.setFont("Helvetica", 9.5)
        suffix = "Continued from page 1" if page_num == 2 else "See page 2 for remaining lines"
        doc.drawString(42, 682, f"Page {page_num} of 2 / {suffix}")
        doc.drawRightString(570, 682, f"Issued 2026-12-20 | Prices in USD")
        doc.line(42, 668, 570, 668)

        # Shaded header band with NO vertical borders.
        doc.setFillColor(colors.HexColor("#e2e8f0"))
        doc.rect(42, 618, 528, 28, stroke=0, fill=1)
        doc.setFillColor(colors.black)
        doc.setFont("Helvetica-Bold", 9.5)
        for x, title in _COLUMNS:
            doc.drawString(x, 628, title)

        y = 590
        page_subtotal = Decimal("0.00")
        for idx, (line_no, sku, (d1, d2), qty, unit_price, amount) in enumerate(chunk):
            page_subtotal += Decimal(amount)
            if idx % 2 == 1:
                doc.setFillColor(colors.HexColor("#f8fafc"))
                doc.rect(42, y - 22, 528, 42, stroke=0, fill=1)
                doc.setFillColor(colors.black)
            doc.setFont("Helvetica", 9.5)
            doc.drawString(46, y, line_no)
            doc.drawString(92, y, sku)
            doc.drawString(168, y, d1)
            doc.drawRightString(372, y, qty)
            doc.drawRightString(452, y, unit_price)
            doc.drawRightString(552, y, amount)
            doc.setFont("Helvetica", 8.5)
            doc.drawString(168, y - 14, d2)
            y -= 52

        doc.line(42, y + 6, 570, y + 6)
        doc.setFont("Helvetica-Bold", 9.5)
        doc.drawString(46, y - 14, "Page subtotal")
        doc.drawRightString(552, y - 14, f"{page_subtotal:.2f}")
        if page_num == 2:
            doc.drawString(46, y - 34, "Invoice total")
            doc.drawRightString(552, y - 34, f"{grand_total:.2f}")
        else:
            doc.setFont("Helvetica-Oblique", 8.5)
            doc.drawString(46, y - 34, "Table continues on page 2.")

        doc.setFont("Helvetica", 8)
        doc.drawString(42, 34, f"Synthetic MIT demo fixture · {doc_id} · Page {page_num}/2")
        doc.showPage()
    doc.save()


def main() -> None:
    """Create `demo-invoice-v1.pdf` and `demo-invoice-v2.pdf` in `examples/`."""
    out_dir = Path(__file__).resolve().parent
    v1_rows = [
        ("001", "TAPE-12", ("Reinforced kraft tape, 12mm", "Matte natural adhesive"), "4", "5.00", "20.00"),
        ("002", "BOX-SM", ("Corrugated mailer box, small", "Ships flat, 25-pack"), "3", "18.00", "54.00"),
        ("003", "LBL-BL", ("Thermal shipping labels", "Direct thermal roll"), "6", "10.00", "60.00"),
        ("004", "SLV-PP", ("Protective document sleeves", "Weatherproof clear pouch"), "8", "4.00", "32.00"),
        ("005", "WRP-CR", ("Stretch wrap film, clear", "Hand-grade industrial roll"), "2", "22.00", "44.00"),
        ("006", "BAG-KR", ("Heavy gusseted mail sacks", "Recycled kraft fiber"), "5", "12.00", "60.00"),
        ("007", "TAPE-12", ("Reinforced kraft tape, 12mm", "Warehouse station B"), "10", "5.00", "50.00"),
        ("008", "HND-PL", ("Box carry handle inserts", "Snap-lock pair"), "12", "2.50", "30.00"),
        ("009", "PAD-FO", ("Foam corner protectors", "Density grade 22"), "5", "10.00", "50.00"),
        ("010", "DIV-CB", ("Chipboard carton dividers", "Rigid 12-cell grid"), "4", "10.00", "40.00"),
    ]
    # Identical $440.00 grand total! Line 005 shifts page 1 -> 2, while SKU TAPE-12 changes differently on 001 & 007.
    v2_rows = list(v1_rows)
    v2_rows[0] = ("001", "TAPE-12", ("Reinforced kraft tape, 12mm", "Matte natural adhesive"), "6", "5.00", "30.00")
    v2_rows[6] = ("007", "TAPE-12", ("Reinforced kraft tape, 12mm", "Warehouse station B"), "8", "5.00", "40.00")

    _render_synthetic_invoice(out_dir / "demo-invoice-v1.pdf", doc_id="DEMO-2026-V1", rows=v1_rows, first_page_count=5)
    _render_synthetic_invoice(out_dir / "demo-invoice-v2.pdf", doc_id="DEMO-2026-V2", rows=v2_rows, first_page_count=4)
    print("Generated demo-invoice-v1.pdf and demo-invoice-v2.pdf cleanly.")


if __name__ == "__main__":
    main()
