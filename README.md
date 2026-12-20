# pdf-table-diff

**Same `$440.00` invoice total. Four changed cells.**

Deterministic multi-page PDF table extraction and line-item diff CLI + GitHub Action for borderless, striped-band invoices and schedules — without mistaking page banners for columns, corrupting leading-zero IDs, collapsing repeated SKUs, or breaking when a row shifts across pages.

```text
$ pdfplumber page.extract_tables() on examples/demo-invoice-v1.pdf
-> [0, 0] tables (borderless layout + top banner breaks default ruled heuristics)

$ pdf-table-diff diff examples/demo-invoice-v1.pdf examples/demo-invoice-v2.pdf --key Line --format markdown
```

```markdown
## PDF table diff

- before_items = 10
- after_items = 10
- unchanged = 8
- changed = 2
- changed_cells = 4
- added = 0
- removed = 0
- page_relocations = 1

| Line | Key | Column | Before | After | Page |
| --- | --- | --- | --- | --- | --- |
| 001 | Line=001 | Qty | 4 | 6 | 1 -> 1 |
| 001 | Line=001 | Amount | 20.00 | 30.00 | 1 -> 1 |
| 007 | Line=007 | Qty | 10 | 8 | 2 -> 2 |
| 007 | Line=007 | Amount | 50.00 | 40.00 | 2 -> 2 |

- Moved Line=005 (page 1 -> 2)
```

Notice what total-only reconciliation and SKU-keyed scripts miss on [`examples/demo-invoice-v1.pdf`](examples/demo-invoice-v1.pdf) -> [`v2.pdf`](examples/demo-invoice-v2.pdf):
1. **Identical invoice total (`$440.00`)**: `Line 001` increased by `+2` units (`+$10.00`) while `Line 007` decreased by `-2` units (`-$10.00`).
2. **Duplicate SKU across lines**: Both `001` and `007` carry `TAPE-12` — matching strictly by `--key Line` (or composite keys like `--key Line,SKU`) keeps both lines distinct and refuses to guess on duplicates.
3. **Repagination across page breaks**: Page split shifts from `5/5` to `4/6`; unchanged `Line 005` moves from page `1 -> 2` cleanly while both `Page subtotal` rows (`210.00/230.00` -> `166.00/274.00`) and `Invoice total` (`440.00`) are excluded from data rows.
4. **Wrapped multi-line descriptions & leading zeros**: Two-line descriptions fold back cleanly into their parent row (`"Reinforced kraft tape, 12mm Matte natural adhesive"`), while `"001"`..`"010"` stay exact strings.

---

## Quick Start (Zero Config)

Run directly with [`uvx`](https://docs.astral.sh/uv/guides/tools/) or `pip` (Python `>= 3.11`, no API keys, no network calls):

```bash
# Compare two multi-page PDFs cleanly (pinned release)
uvx --from git+https://github.com/stqnbapxao-source/pdf-table-diff@v0.1.0 \
  pdf-table-diff diff before.pdf after.pdf --key Line

# Extract a normalized table to CSV or JSON preserving leading zeros
uvx --from git+https://github.com/stqnbapxao-source/pdf-table-diff@v0.1.0 \
  pdf-table-diff extract examples/demo-invoice-v1.pdf --format csv
```

Or install locally:

```bash
pip install git+https://github.com/stqnbapxao-source/pdf-table-diff@v0.1.0
```

### Exit Codes & Integrity Guarantees

| Exit Code | Meaning |
| :--- | :--- |
| `0` | Extraction succeeded, or `diff` found `0` content changes (also `0` on unchanged page shifts unless `--fail-on-page-shift` is passed) |
| `1` | `diff` detected cell changes, added rows, or removed rows |
| `2` | Invalid arguments, unreadable PDF, scanned/low-text page (`UnsupportedLayoutError`), missing key column, or duplicate composite key (`KeyResolutionError`) |

- **No silent row deletion on broken PDFs**: Incomplete tables or incompatible column schemas fail loudly (`exit 2`) rather than reporting phantom removals.
- **Numeric wraps never fold into text**: An unkeyed continuation line carrying numeric quantities or amounts is flagged instead of silently corrupting descriptions.
- **Optional arithmetic diagnostics**: When `Qty`, `Unit price`, and `Amount` exist, arithmetic mismatches surface in `notes` without mutating extracted cell values.

---

## Use in GitHub Actions

Compare generated invoice/schedule PDFs inside CI and post a Markdown table directly into the Job Summary (no secrets or external services required):

```yaml
- name: Diff revised PDF schedule
  id: invoice_diff
  uses: stqnbapxao-source/pdf-table-diff@v0.1.0
  with:
    before: docs/schedule-v1.pdf
    after: docs/schedule-v2.pdf
    key: Line
    fail_on_change: "true" # Optional: fail build when table cells/rows change
```

Outputs available on `steps.invoice_diff.outputs`: `has_changes`, `changed_cells`, `added_rows`, `removed_rows`, `page_relocations`, `exit_code`.

---

## Supported Scope & Optional Cloud Workflows

`pdf-table-diff` focuses strictly on **local text-layer PDFs** where line items share explicit horizontal column headers across consecutive pages. Scanned/image-only PDFs, rotated multi-section engineering schedules, and ambiguous layouts are intentionally rejected (`UnsupportedLayoutError`, exit code `2`).

When your workflow requires unattended cloud infrastructure — such as recurring URL monitoring with saved baselines, local OCR for scanned PDFs, `$20` contract/RFP cross-reference auditing, or remote MCP integration (listed in [`Awesome-MCP`](https://github.com/Albertchamberlain/Awesome-MCP)) — see the transparent optional cloud guide in [`docs/CLOUD_APIFY.md`](docs/CLOUD_APIFY.md).

---

## Local Development & Verification

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

MIT Licensed — see [LICENSE](LICENSE).
